"""The assistant's outbound call.

An assistant call gets what its endpoint allows on failure, like every other
call GitInTheVan makes: its Default Model, then the endpoint linked as its
failover. Nothing moves between endpoints unless the user linked them.

One deliberate difference from the proxy path: `tools`, `tool_choice` and
`stream` are written *after* `apply_to_body`, so no configured parameter
layer can turn tool calling off or turn streaming on.
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from typing import Any

import httpx
from sqlalchemy import select

from app.database import async_session
from app.models.endpoint import Endpoint
from app.models.user_settings import UserSettings
from app.services.llm_params import ParamDef, parse_params, resolve
from app.services.routing import FailoverEndpoint

logger = logging.getLogger(__name__)

DEFAULT_TIMEOUT_SECONDS = 180


@dataclass
class AssistantRoute:
    """Where the assistant's calls go.

    `chain` is the assistant's endpoint, then the ones linked to it as
    failovers. `named` is the model the user chose for the assistant, blank
    when they left it to each endpoint's Default Model.
    """

    chain: list[FailoverEndpoint]
    named: str
    user_layer: list[ParamDef] = field(default_factory=list)

    @property
    def first_model(self) -> str:
        """The model the first attempt is sent with."""
        return self.named or self.chain[0].model


async def resolve_assistant_route(user_id: str) -> AssistantRoute | None:
    """The endpoints, model and user parameter layer for this user's assistant.

    Returns None when no assistant endpoint is chosen, when the chosen endpoint
    has been deleted, when it belongs to somebody else, or when it is disabled.
    The candidates are built inside the session because reading an `Endpoint`'s
    parameter columns needs the row attached.
    """
    from app.services.routing import _endpoint_to_candidate, with_failover_links

    async with async_session() as db:
        result = await db.execute(
            select(UserSettings).where(UserSettings.user_id == user_id)
        )
        user_settings = result.scalar_one_or_none()
        if user_settings is None or not user_settings.assistant_endpoint_id:
            return None

        ep_result = await db.execute(
            select(Endpoint).where(
                Endpoint.id == user_settings.assistant_endpoint_id,
                Endpoint.user_id == user_id,
                Endpoint.enabled.is_(True),
            )
        )
        endpoint = ep_result.scalar_one_or_none()
        if endpoint is None:
            return None

        user_layer = parse_params(
            user_settings.assistant_parameters_json, scope="user settings (assistant)"
        )
        linked = await with_failover_links(db, [endpoint], user_id)
        chain = [_endpoint_to_candidate(ep) for ep in linked]
        named = user_settings.assistant_model or ""

    return AssistantRoute(chain=chain, named=named, user_layer=user_layer)


async def call_chat(
    chain: list[FailoverEndpoint],
    named: str,
    messages: list[dict[str, Any]],
    *,
    tools: list[dict[str, Any]] | None = None,
    user_layer: list[ParamDef] | None = None,
    timeout: int = DEFAULT_TIMEOUT_SECONDS,
    trace_body: dict[str, Any] | None = None,
    section: str = "the assistant call",
) -> tuple[dict[str, Any], int, float, str]:
    """One chat completion, with the endpoint's On failure attempts.

    Returns (data, status_code, latency_ms, fallback). `data` is the 200 body
    of the attempt that answered, or an error body naming every attempt that
    failed, with the last one's status. `fallback` says that an earlier
    attempt failed and a later one answered; it is blank otherwise. The
    latency covers every attempt. `section` names the call in that note.
    """
    from app.services.debug_metrics import PURPOSE_ASSISTANT
    from app.services.upstream import _what_failed, side_call

    def build(candidate: FailoverEndpoint, model: str) -> dict[str, Any]:
        return {"model": model, "messages": messages}

    def params(candidate: FailoverEndpoint, model: str) -> dict[str, Any]:
        resolved = resolve([
            ("user settings (assistant)", list(user_layer or [])),
            (f"endpoint '{candidate.endpoint_name}'", list(candidate.parameters or [])),
            (f"model '{model}'", list(candidate.params_for_model(model))),
        ])
        return dict(resolved.values)

    def stamp(body: dict[str, Any]) -> None:
        # After apply_to_body, deliberately: these two are the pipeline's, not
        # the user's, and a configured layer must not be able to move them.
        if tools:
            body["tools"] = tools
            body["tool_choice"] = "auto"

    started = time.monotonic()
    outcome = await side_call(
        trace_body, chain, named, build, params,
        purpose=PURPOSE_ASSISTANT, timeout=httpx.Timeout(timeout, connect=15.0),
        section=section, stamp=stamp,
    )
    latency_ms = (time.monotonic() - started) * 1000.0

    if outcome.data is not None:
        return outcome.data, 200, latency_ms, outcome.fallback
    return (
        {
            "error": {
                "message": _what_failed(outcome.failed),
                "type": "assistant_error",
            },
        },
        outcome.last_status,
        latency_ms,
        "",
    )
