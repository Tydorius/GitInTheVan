import logging
from typing import Any

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import async_session
from app.models.scenario_rule import ScenarioRule
from app.services.budget import estimate_tokens
from app.services.llm_params import ParamDef, parse_params, resolve
from app.services.routing import FailoverEndpoint

logger = logging.getLogger(__name__)

DEFAULT_PROMPT = (
    "Summarize the following character definition and scenario information while preserving all essential details. Keep:\n"
    "- Character name, personality, appearance, and core traits\n"
    "- Key relationships and power dynamics\n"
    "- Setting/world details relevant to the scene\n"
    "- Important rules, restrictions, or behavioral guidelines\n"
    "- Any specific instructions about writing style or format\n\n"
    "Compress redundant descriptions and merge overlapping information. Be concise but complete.\n"
    "Output only the summarized text, no commentary."
)


def _find_first_system_index(messages: list[dict]) -> int | None:
    for i, msg in enumerate(messages):
        if msg.get("role") == "system":
            return i
    return None


async def _load_active_rules(user_id: str, position: str) -> list[ScenarioRule]:
    async with async_session() as db:
        result = await db.execute(
            select(ScenarioRule)
            .where(
                ScenarioRule.user_id == user_id,
                ScenarioRule.is_active.is_(True),
                ScenarioRule.fire_position == position,
            )
            .order_by(ScenarioRule.token_threshold.desc())
        )
        return list(result.scalars().all())


async def maybe_summarize_scenario(
    body_json: dict[str, Any],
    user_id: str,
    position: str,
) -> dict[str, Any]:
    """Check if the system message should be summarized at the given position.

    Position 'pre' runs after memory injection, before lorebooks/cantrips.
    Position 'post' runs after cantrips/skills, before writing samples.
    """
    messages = body_json.get("messages", [])
    system_idx = _find_first_system_index(messages)

    if system_idx is None:
        return body_json

    system_content = messages[system_idx].get("content", "")
    if not isinstance(system_content, str) or not system_content.strip():
        return body_json

    system_tokens = estimate_tokens(system_content)

    rules = await _load_active_rules(user_id, position)
    if not rules:
        return body_json

    triggered_rule: ScenarioRule | None = None
    for rule in rules:
        if system_tokens >= rule.token_threshold:
            triggered_rule = rule
            break

    if triggered_rule is None:
        return body_json

    prompt = triggered_rule.prompt.strip() if triggered_rule.prompt.strip() else DEFAULT_PROMPT

    logger.info(
        "Scenario summarization triggered (%s): %d tokens >= %d threshold (rule: %s)",
        position, system_tokens, triggered_rule.token_threshold, triggered_rule.name,
    )

    summary = await _call_summarization_llm(
        system_content, prompt, triggered_rule, user_id, body_json
    )

    if summary and estimate_tokens(summary) < system_tokens:
        messages[system_idx]["content"] = summary
        logger.info(
            "Scenario summarized (%s): %d → %d tokens (rule: %s)",
            position, system_tokens, estimate_tokens(summary), triggered_rule.name,
        )
    else:
        logger.warning(
            "Scenario summarization (%s) did not reduce size, keeping original (%d tokens)",
            position, system_tokens,
        )

    return body_json


async def _call_summarization_llm(
    content: str,
    prompt: str,
    rule: ScenarioRule,
    user_id: str,
    body_json: dict[str, Any] | None = None,
) -> str | None:
    """Call a navigator LLM to summarize the scenario content.

    The call gets what its endpoint allows on failure -- its Default Model,
    then the endpoint linked as its failover -- and returns None when none of
    them answered: the scenario then goes out as it was, and `body_json` takes
    the note that tells the player.
    """
    from app.services.debug_metrics import PURPOSE_SUMMARIZER
    from app.services.upstream import extract_response_text, side_call

    async with async_session() as db:
        routing = await resolve_routing_by_rule(rule, user_id, db)

    if routing is None:
        logger.warning("Scenario summarization: no endpoint or model configured for rule %s", rule.name)
        from app.services.upstream import _note_did_not_run

        # Nothing was attempted, so there is no attempt to name; the player is
        # told all the same, as for a call that failed on every attempt.
        _note_did_not_run(
            body_json, f"The '{rule.name}' scenario summary", "no endpoint is set for it",
            "The scenario was sent as it was.",
        )
        return None
    chain, named, user_layer = routing

    messages = [
        {"role": "system", "content": prompt},
        {"role": "user", "content": content[:32000]},
    ]
    rule_layer = parse_params(rule.parameters_json, f"scenario rule '{rule.name}'")

    def build(candidate: Any, model: str) -> dict[str, Any]:
        # These two were hard-coded literals until Phase 23. They remain the
        # defaults; a configured parameter at any layer now overrides them.
        return {
            "model": model, "messages": messages,
            "max_tokens": 4096, "temperature": 0.3, "stream": False,
        }

    def params(candidate: Any, model: str) -> dict[str, Any]:
        return dict(resolve([
            ("user settings (summarization)", list(user_layer)),
            (f"endpoint '{candidate.endpoint_name}'", list(candidate.parameters)),
            (f"model '{model}'", list(candidate.params_for_model(model))),
            (f"scenario rule '{rule.name}'", rule_layer),
        ]).values)

    def unusable(data: dict[str, Any]) -> str | None:
        return None if extract_response_text(data).strip() else "empty content"

    outcome = await side_call(
        body_json, chain, named, build, params,
        purpose=PURPOSE_SUMMARIZER, timeout=httpx.Timeout(60.0, connect=15.0),
        section=f"the '{rule.name}' scenario summary",
        consequence="The scenario was sent as it was.",
        accept=unusable,
    )
    if outcome.data is None:
        logger.warning(
            "Scenario summarization did not run for rule %s: %s", rule.name, outcome.last_error
        )
        return None
    return extract_response_text(outcome.data).strip()


async def resolve_routing_by_rule(
    rule: ScenarioRule, user_id: str, db: AsyncSession
) -> tuple[list[FailoverEndpoint], str, list[ParamDef]] | None:
    """Resolve a scenario rule's endpoints and the model it names.

    Returns (chain, model, user layer) or None. The chain is the endpoint the
    rule names, else the default endpoint -- found the way the main reply
    finds it -- then the ones linked to it as failovers; `model` is the
    rule's own, blank when it names none, and the endpoint's Default Model is
    then the call's to use. The endpoint's and the model's parameters are
    resolved by the call for each attempt, because a failover endpoint carries
    its own; the user's layer is read here, while the session is open.
    """
    from app.models.endpoint import Endpoint
    from app.models.user_settings import UserSettings
    from app.services.routing import (
        _endpoint_to_candidate,
        _resolve_user_default_endpoint,
        with_failover_links,
    )

    endpoint = None
    if rule.endpoint_id:
        ep_result = await db.execute(
            select(Endpoint).where(
                Endpoint.id == rule.endpoint_id,
                Endpoint.user_id == user_id,
                Endpoint.enabled.is_(True),
            )
        )
        endpoint = ep_result.scalar_one_or_none()

    if endpoint is None:
        endpoint = await _resolve_user_default_endpoint(db, user_id)

    if endpoint is None:
        return None

    if not (rule.model or endpoint.default_model):
        return None

    settings_result = await db.execute(
        select(UserSettings).where(UserSettings.user_id == user_id)
    )
    us = settings_result.scalar_one_or_none()
    user_layer = (
        parse_params(us.summarization_parameters_json, "user settings (summarization)")
        if us else []
    )
    linked = await with_failover_links(db, [endpoint], user_id)
    return [_endpoint_to_candidate(ep) for ep in linked], rule.model or "", user_layer
