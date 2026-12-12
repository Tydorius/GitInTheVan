"""An endpoint's Default Model is a fallback.

The dialog, the guide and the README always said so: the Default Model is
used when the client does not name a model. The forward path did the
opposite -- an endpoint with a Default Model sent it on every request and
what the client picked was dropped (maintainer's decision, 2026-12-09: a
Default Model is for when no model is specified).
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest

from app.models.endpoint import Endpoint
from app.services.llm_params import ParamDef
from app.services.map_pipeline import stage_sent_model
from app.services.proxy import _forward_request_impl
from app.services.routing import FailoverEndpoint, requested_model
from app.services.upstream import forward_llm_chain
from tests.test_context_window import _request, _set_settings

PICKED = "gamma"
URL_A = "http://127.0.0.1:9101"
URL_B = "http://127.0.0.1:9102"
OK = {"id": "chatcmpl-dm", "choices": [{"index": 0, "message": {"role": "assistant", "content": "ok"}}]}


def _candidate(name: str, default_model: str, **extra: Any) -> FailoverEndpoint:
    """A chain entry as routing builds it: no model is chosen for the call,
    so `model` is the endpoint's Default Model. The Default Model retry is
    off so that only the model-sending rule is under test here; the retry
    has its own tests (tests/test_failover.py)."""
    return FailoverEndpoint(
        endpoint_id=f"ep-{name}",
        endpoint_name=name,
        base_url=f"https://{name.lower()}.test",
        model=default_model,
        default_model=default_model,
        retry_with_default_model=False,
        **extra,
    )


class _Upstream:
    """Stands in for the upstream: records every attempt and fails the
    endpoints named in `failing`, by base URL."""

    def __init__(self, *failing: str):
        self.failing = set(failing)
        self.bodies: list[dict[str, Any]] = []

    async def __call__(
        self, method, url, headers, body, timeout, provider="", base_url="", api_key="", configured=None
    ):
        self.bodies.append(json.loads(body))
        if base_url in self.failing:
            return {"error": {"message": "upstream fail"}}, 502
        return OK, 200


@pytest.mark.asyncio
class TestOnTheWire:
    """The chain function with hand-built candidates; only the transport is replaced."""

    async def _run(self, monkeypatch, body: dict[str, Any], *chain: FailoverEndpoint) -> list[dict[str, Any]]:
        upstream = _Upstream("https://alpha.test")
        monkeypatch.setattr("app.services.proxy._do_forward", upstream)
        body_json = {**body, "messages": [{"role": "user", "content": "hi"}]}
        body_bytes = json.dumps({k: v for k, v in body_json.items() if not k.startswith("_gitv")}).encode()
        await forward_llm_chain(body_json, list(chain) or [_candidate("Alpha", "alpha"), _candidate("Beta", "beta")],
                                body_bytes=body_bytes)
        return upstream.bodies

    async def test_a_request_that_names_a_model_is_sent_to_that_model_on_every_endpoint(self, monkeypatch):
        """Alpha fails and Beta takes over. Both are sent the model the request
        named, and each attempt is recorded against that model."""
        recorded: list[dict[str, Any]] = []
        with patch("app.services.debug_metrics.record_llm_call", side_effect=lambda *a, **kw: recorded.append(kw)):
            bodies = await self._run(monkeypatch, {"model": PICKED, "_gitv_client_model": PICKED})

        assert [body["model"] for body in bodies] == [PICKED, PICKED]
        assert [call["model_requested"] for call in recorded] == [PICKED, PICKED]

    async def test_a_request_that_names_no_model_gets_each_endpoint_s_default_model(self, monkeypatch):
        bodies = await self._run(monkeypatch, {"model": "", "_gitv_client_model": ""})

        assert [body["model"] for body in bodies] == ["alpha", "beta"]

    async def test_a_body_that_never_recorded_what_it_named_is_read_as_naming_its_model(self, monkeypatch):
        bodies = await self._run(monkeypatch, {"model": PICKED})

        assert [body["model"] for body in bodies] == [PICKED, PICKED]

    async def test_an_endpoint_without_a_default_leaves_a_nameless_request_nameless(self, monkeypatch):
        upstream = _Upstream()
        monkeypatch.setattr("app.services.proxy._do_forward", upstream)

        await forward_llm_chain({"messages": [{"role": "user", "content": "hi"}]}, [_candidate("Alpha", "")],
                                body_bytes=b'{"messages": [{"role": "user", "content": "hi"}]}')

        assert "model" not in upstream.bodies[0]

    async def test_the_model_s_own_parameters_follow_the_model_sent(self, monkeypatch):
        """The curated entry that applies is the sent model's, not the Default Model's."""
        beta = _candidate(
            "Beta", "beta",
            model_parameters={
                "beta": [ParamDef(name="max_tokens", type="integer", value=99)],
                PICKED: [ParamDef(name="temperature", type="float", value=0.5)],
            },
        )

        named = await self._run(monkeypatch, {"model": PICKED, "_gitv_client_model": PICKED}, _candidate("Alpha", "alpha"), beta)
        nameless = await self._run(monkeypatch, {"model": "", "_gitv_client_model": ""}, _candidate("Alpha", "alpha"), beta)

        assert (named[1]["temperature"], "max_tokens" in named[1]) == (0.5, False)
        assert (nameless[1]["max_tokens"], "temperature" in nameless[1]) == (99, False)


class TestTheReader:
    """`requested_model` is the one place that says what a request named."""

    def test_the_key_the_proxy_sets_decides(self):
        assert requested_model({"model": "alpha", "_gitv_client_model": "gamma"}) == "gamma"
        assert requested_model({"model": "alpha", "_gitv_client_model": ""}) == ""

    def test_a_body_without_the_key_is_read_as_naming_its_own_model(self):
        assert requested_model({"model": "gamma"}) == "gamma"
        assert requested_model({}) == ""


class TestAMapStageSCuratedEntry:
    """Which model's own parameters a map stage applies. The stage always sent
    the request's model; its parameters were looked up by the Default Model's
    entry instead whenever the stage named none."""

    @staticmethod
    def _endpoint(default_model: str) -> Endpoint:
        return Endpoint(name="ep", base_url="http://ep.test", default_model=default_model)

    NAMED = {"model": PICKED, "_gitv_client_model": PICKED}
    NAMELESS = {"model": "", "_gitv_client_model": ""}

    def test_the_stage_s_own_model_wins(self):
        assert stage_sent_model("beta", self.NAMED, [self._endpoint("alpha")]) == "beta"

    def test_the_request_s_model_outranks_the_endpoint_s_default(self):
        assert stage_sent_model("", self.NAMED, [self._endpoint("alpha")]) == PICKED

    def test_a_request_that_names_none_gets_the_endpoint_s_default(self):
        assert stage_sent_model("", self.NAMELESS, [self._endpoint("alpha")]) == "alpha"

    def test_nothing_named_and_no_default_names_nothing(self):
        assert stage_sent_model("", self.NAMELESS, [self._endpoint("")]) == ""
        assert stage_sent_model("", self.NAMELESS, []) == ""


@pytest.mark.asyncio
class TestOnTheProxyPath:
    """Real endpoint rows, real routing, the real transport against a mocked
    wire: endpoint Alpha (Default Model alpha) fails and Beta (beta) takes
    over, because Alpha links to it. Both have the Default Model retry off,
    so the only model each is sent is the one this file is about."""

    async def _alpha_linked_to_beta(self, client) -> list[str]:
        ids = []
        for name, url, priority in (("Alpha", URL_A, 1), ("Beta", URL_B, 2)):
            resp = await client.post("/api/endpoints", json={
                "name": name, "base_url": url, "api_key": "sk-local", "priority": priority,
                "default_model": name.lower(), "retry_with_default_model": False,
            })
            assert resp.status_code == 201, resp.text
            ids.append(resp.json()["id"])
        # Since 0.55.0 an endpoint hands over only to the endpoint its user linked.
        linked = await client.put(f"/api/endpoints/{ids[0]}", json={"failover_endpoint_id": ids[1]})
        assert linked.status_code == 200, linked.text
        return ids

    async def _models_sent(
        self, admin_client, monkeypatch, httpx_mock, body: dict[str, Any], *, user_key: bool = False
    ) -> tuple[list[str], list[str]]:
        """(the model on the wire, the model each attempt was recorded against).

        By default the request comes in on an API key bound to Alpha. With
        `user_key` it comes in on the user's own GitV key with Alpha as the
        default endpoint: the key setup hands out, and the one route where
        routing fills a nameless request's model in before the chain is walked.
        """
        client, _, own_key = admin_client
        user_id = (await client.get("/api/auth/me")).json()["id"]
        await _set_settings(user_id, debug_mode=False)
        ids = await self._alpha_linked_to_beta(client)
        if user_key:
            await _set_settings(user_id, default_endpoint_id=ids[0])
            key = own_key
        else:
            bound = await client.post("/api/api-keys", json={"label": "test", "endpoint_id": ids[0]})
            assert bound.status_code == 201, bound.text
            key = bound.json()["api_key"]
        httpx_mock.add_response(url=f"{URL_A}/v1/chat/completions", status_code=502, json={"error": {"message": "down"}})
        httpx_mock.add_response(url=f"{URL_B}/v1/chat/completions", json=OK)

        async def fake_finalize(response_data, status_code, body_json, *args, **kwargs):
            return response_data

        monkeypatch.setattr("app.services.proxy.finalize_response", fake_finalize)
        recorded: list[dict[str, Any]] = []
        with patch("app.services.debug_metrics.record_llm_call", side_effect=lambda *a, **kw: recorded.append(kw)):
            response = await _forward_request_impl(
                _request({**body, "messages": [{"role": "user", "content": "hi"}], "stream": False}, key)
            )

        assert response.status_code == 200
        wire = [json.loads(request.content)["model"] for request in httpx_mock.get_requests()]
        return wire, [call["model_requested"] for call in recorded]

    async def test_the_model_the_request_named_reaches_the_backup_endpoint_too(self, admin_client, monkeypatch, httpx_mock):
        wire, recorded = await self._models_sent(admin_client, monkeypatch, httpx_mock, {"model": PICKED})

        assert wire == [PICKED, PICKED]
        assert recorded == [PICKED, PICKED]

    async def test_a_request_that_names_no_model_gets_each_endpoint_s_default(self, admin_client, monkeypatch, httpx_mock):
        wire, recorded = await self._models_sent(admin_client, monkeypatch, httpx_mock, {})

        assert wire == ["alpha", "beta"]
        assert recorded == ["alpha", "beta"]

    async def test_on_the_user_s_own_key_a_nameless_request_gets_each_endpoint_s_default(
        self, admin_client, monkeypatch, httpx_mock
    ):
        """On this key routing writes Alpha's Default Model into the body. The
        backup must still get its own, not Alpha's: the API-key case above
        passes whether or not the proxy records what the client named."""
        wire, recorded = await self._models_sent(admin_client, monkeypatch, httpx_mock, {}, user_key=True)

        assert wire == ["alpha", "beta"]
        assert recorded == ["alpha", "beta"]


def test_the_dialog_and_the_guide_say_what_the_code_now_does():
    """The texts that described a fallback are the reason the code changed;
    they must not drift into describing anything else."""
    root = Path(__file__).resolve().parent.parent
    dialog = (root / "frontend/src/pages/Endpoints.svelte").read_text(encoding="utf-8")
    guide = (root / "docs/user-guide.md").read_text(encoding="utf-8")

    assert "used for diagnostics and as fallback" in dialog
    assert "as a fallback when the client does not name a model" in guide
