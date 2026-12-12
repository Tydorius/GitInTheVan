"""Tests for 0.55.1: "Fetch models" on an OpenAI-compatible endpoint, and the
findings of the adversarial review of 2026-12-11.

0.45.2 sent every endpoint with a provider to LiteLLM's get_valid_models.
LiteLLM does not know GitInTheVan's own `openai_compatible` name, so the list
came back empty whatever URL was entered. Those providers now probe the
server's own /v1/models, and any provider LiteLLM returns nothing for falls
back to the same probe.
"""

import json
import re
from typing import Any

import httpx
import pytest

from app.services.request_strip import strip_forward_messages
from app.services.routing import NO_MODEL_REASON, FailoverEndpoint, attempts_for
from tests.test_endpoint_failure import PATH, _endpoint, proxy_settings  # noqa: F401 -- fixture
from tests.test_failover import _sse_text, _Upstream


class _FakeResponse:
    status_code = 200

    def json(self):
        return {"object": "list", "data": [{"id": "qwen3-32b"}, {"id": "llama-4-scout"}]}


class _Calls(list):
    """The upstream URLs asked, in order; `auth` holds each request's
    Authorization header, "" when it had none."""

    def __init__(self):
        super().__init__()
        self.auth: list[str] = []


@pytest.fixture
def fake_models_server(monkeypatch):
    calls = _Calls()
    real_get = httpx.AsyncClient.get

    # The test client is an httpx.AsyncClient too: only the upstream is faked.
    async def fake_get(self, url, **kwargs):
        if not str(url).startswith("http://10.0.0.139:8080"):
            return await real_get(self, url, **kwargs)
        calls.append(str(url))
        headers = kwargs.get("headers") or {}
        # As httpx does: a credential-less bearer is an illegal header value.
        if any(str(v).strip() == "Bearer" for v in headers.values()):
            raise httpx.LocalProtocolError("Illegal header value b'Bearer '")
        calls.auth.append(headers.get("Authorization", ""))
        return _FakeResponse()

    monkeypatch.setattr(httpx.AsyncClient, "get", fake_get)
    return calls


async def _create_endpoint(client, provider: str, api_key: str = "sk-local") -> str:
    ep = await client.post(
        "/api/endpoints",
        json={
            "name": f"Local {provider}",
            "base_url": "http://10.0.0.139:8080",
            "api_key": api_key,
            "provider": provider,
        },
    )
    assert ep.status_code in (200, 201), ep.text
    return ep.json()["id"]


class TestOpenAICompatibleModelList:
    @pytest.mark.asyncio
    @pytest.mark.parametrize("provider", ["openai_compatible", "custom_openai"])
    async def test_probes_server_directly_without_litellm(
        self, admin_client, monkeypatch, fake_models_server, provider
    ):
        import litellm

        def must_not_be_called(**kwargs):
            raise AssertionError("LiteLLM was asked for an OpenAI-compatible endpoint")

        monkeypatch.setattr(litellm, "get_valid_models", must_not_be_called)
        client, _, _ = admin_client
        ep_id = await _create_endpoint(client, provider)

        resp = await client.get(f"/api/endpoints/{ep_id}/models")
        assert resp.status_code == 200, resp.text
        assert resp.json()["models"] == ["llama-4-scout", "qwen3-32b"]
        assert fake_models_server == ["http://10.0.0.139:8080/v1/models"]
        # A server protected by a static key (llama-swap behind a proxy) gets it.
        assert fake_models_server.auth == ["Bearer sk-local"]

    @pytest.mark.asyncio
    async def test_a_keyless_endpoint_is_probed_without_an_authorization_header(
        self, admin_client, fake_models_server
    ):
        """llama-swap takes no key. The probe sent `Bearer ` with nothing after
        it, httpx refused the header, and the list came back empty."""
        client, _, _ = admin_client
        ep_id = await _create_endpoint(client, "openai_compatible", api_key="")

        resp = await client.get(f"/api/endpoints/{ep_id}/models")
        assert resp.status_code == 200, resp.text
        assert resp.json()["models"] == ["llama-4-scout", "qwen3-32b"]
        assert fake_models_server.auth == [""]

    @pytest.mark.asyncio
    async def test_provider_litellm_cannot_list_falls_back_to_probe(
        self, admin_client, monkeypatch, fake_models_server
    ):
        import litellm

        def not_a_provider(**kwargs):
            raise ValueError("'made_up' is not a valid LlmProviders")

        monkeypatch.setattr(litellm, "get_valid_models", not_a_provider)
        monkeypatch.setattr(litellm, "models_by_provider", {})
        client, _, _ = admin_client
        ep_id = await _create_endpoint(client, "made_up")

        resp = await client.get(f"/api/endpoints/{ep_id}/models")
        assert resp.status_code == 200, resp.text
        assert resp.json()["models"] == ["llama-4-scout", "qwen3-32b"]
        assert fake_models_server == ["http://10.0.0.139:8080/v1/models"]


# ============================================================================
# The adversarial review of 2026-12-11
# ============================================================================

def _candidate(name: str, default_model: str = "", **extra: Any) -> FailoverEndpoint:
    return FailoverEndpoint(
        endpoint_id=f"ep-{name}", endpoint_name=name, base_url=f"https://{name.lower()}.test",
        model=default_model, default_model=default_model, **extra,
    )


class _Recorder:
    def __init__(self) -> None:
        self.models: list[str] = []

    async def __call__(self, method, url, headers, body, timeout, provider="", base_url="", api_key="", configured=None):
        self.models.append(json.loads(body)["model"])
        return {"choices": [{"message": {"role": "assistant", "content": "ok"}}]}, 200


@pytest.mark.asyncio
class TestNoModelIsNotGpt4:
    """An attempt with no model was sent as `gpt-4`, a model nobody chose."""

    async def _side_call(self, monkeypatch, chain):
        from app.services.upstream import side_call

        transport = _Recorder()
        monkeypatch.setattr("app.services.proxy._do_forward", transport)
        body_json: dict[str, Any] = {}
        result = await side_call(
            body_json, chain, "",
            build=lambda c, m: {"model": m, "messages": [{"role": "user", "content": "x"}]},
            params=lambda c, m: {},
            purpose="lexicon", timeout=httpx.Timeout(5.0), section="a lexicon compile",
            consequence="Nothing was written.",
        )
        return transport.models, result, body_json.get("_gitv_pending_notices", [])

    async def test_nothing_is_sent_and_the_player_is_told_why(self, monkeypatch):
        sent, result, notes = await self._side_call(monkeypatch, [_candidate("z.ai")])

        assert sent == []
        assert result.data is None
        assert notes == [
            f"[OOC: GitV: A lexicon compile failed: endpoint 'z.ai' failed ({NO_MODEL_REASON}). "
            "Nothing was written.]"
        ]

    async def test_a_linked_endpoint_with_a_model_still_answers(self, monkeypatch):
        chain = [_candidate("z.ai", failover_endpoint_id="ep-Backup"), _candidate("Backup", "glm-5")]

        sent, result, _ = await self._side_call(monkeypatch, chain)

        assert sent == ["glm-5"]
        assert result.data is not None


class TestALinkHandsOverOnlyAlongItself:
    def test_a_dangling_link_s_model_does_not_reach_the_next_start(self):
        """T1 links to a disabled D, so the chain built from two tagged starts
        is [T1, T2]; T2 is not D and must not be sent D's model."""
        t1 = _candidate("T1", "m1", failover_endpoint_id="ep-D", failover_model="dmodel")
        t2 = _candidate("T2", "m2")

        plan = [(a.candidate.endpoint_name, a.model) for a in attempts_for([t1, t2], "")]

        assert plan == [("T1", "m1"), ("T2", "m2")]

    def test_a_real_link_still_hands_its_model_over(self):
        t1 = _candidate("T1", "m1", failover_endpoint_id="ep-T2", failover_model="dmodel")
        t2 = _candidate("T2", "m2")

        plan = [(a.candidate.endpoint_name, a.model) for a in attempts_for([t1, t2], "")]

        assert plan == [("T1", "m1"), ("T2", "dmodel"), ("T2", "m2")]


class TestForwardStripLeavesUnmatchedMessagesAlone:
    def test_only_the_matched_message_changes(self):
        msgs = [
            {"role": "system", "content": "Card\n\n\n\nScene:  "},
            {"role": "user", "content": "hi JUNK"},
            {"role": "assistant", "content": "Sure, "},
        ]

        new_msgs, changed = strip_forward_messages(msgs, [re.compile(r"JUNK")])

        assert changed == [1]
        assert [m["content"] for m in new_msgs] == ["Card\n\n\n\nScene:  ", "hi", "Sure, "]

    def test_an_unmatched_text_part_keeps_its_whitespace(self):
        msgs = [{"role": "user", "content": [{"type": "text", "text": "  spaced  "}]}]

        new_msgs, changed = strip_forward_messages(msgs, [re.compile(r"JUNK")])

        assert changed == []
        assert new_msgs[0]["content"][0]["text"] == "  spaced  "


@pytest.mark.asyncio
class TestACrashedStageSaysSo:
    async def test_a_verification_loop_that_raises_leaves_a_note(self, monkeypatch):
        import app.services.proxy  # noqa: F401 -- the override seam lives there
        from app.services.response_pipeline import finalize_response

        async def boom(*args, **kwargs):
            raise RuntimeError("db gone")

        monkeypatch.setattr("app.services.proxy.run_verification_loop", boom, raising=False)
        body_json: dict[str, Any] = {"messages": []}
        reply = {"choices": [{"message": {"role": "assistant", "content": "ok"}}]}

        out = await finalize_response(
            reply, 200, body_json, "user-1", {},
            run_post_driver=False, run_response_capture=False, run_post_navigator=False,
            run_memories=False, run_bypass_decode=False, save_debug=False, flush_metrics=False,
        )

        assert out["choices"][0]["message"]["content"] == (
            "ok\n\n[OOC: GitV: Verification could not finish (RuntimeError: db gone). "
            "The reply was not checked.]"
        )

    async def test_a_post_navigator_pass_that_raises_leaves_a_note(self, monkeypatch):
        from app.services.response_pipeline import _apply_post_navigator_processing

        async def boom(*args, **kwargs):
            raise ValueError("bad script")

        monkeypatch.setattr("app.services.cantrip.process_cantrips_post_driver", boom)
        body_json: dict[str, Any] = {}
        reply = {"choices": [{"message": {"role": "assistant", "content": "ok"}}]}

        out = await _apply_post_navigator_processing(reply, body_json, "user-1", {})

        assert out["choices"][0]["message"]["content"] == "ok"
        assert body_json["_gitv_pending_notices"] == [
            "[OOC: GitV: The post-navigator cantrips could not finish (ValueError: bad script). "
            "The reply was sent without them.]"
        ]


@pytest.mark.asyncio
class TestAStreamedVerificationLookupThatFails:
    async def test_the_streamed_reply_says_it_was_not_checked(
        self, admin_client, httpx_mock, monkeypatch, proxy_settings  # noqa: F811
    ):
        client, _, api_key = admin_client
        driver = await _endpoint(client, "Main", "driver")
        put = await client.put("/api/settings", json={"default_endpoint_id": driver["id"]})
        assert put.status_code == 200, put.text
        _Upstream(httpx_mock, "driver")

        async def boom(*args, **kwargs):
            raise RuntimeError("db gone")

        monkeypatch.setattr("app.services.verification.is_verification_enabled", boom)
        resp = await client.post(PATH, json={"model": "test", "stream": True, "messages": [
            {"role": "user", "content": "Hi"},
        ]}, headers={"Authorization": f"Bearer {api_key}"})

        assert resp.status_code == 200, resp.text
        assert _sse_text(resp) == (
            "ok\n\n[OOC: GitV: Verification could not run: its settings could not be read "
            "(RuntimeError: db gone). The reply was not checked.]"
        )


@pytest.mark.asyncio
class TestTheLorebookDryRunUsesTheRealWindow:
    async def test_it_budgets_on_the_default_endpoint_s_window(self, admin_client):
        from app.services.assistant.executor import execute
        from app.services.assistant.registry import TOOLS
        from tests.test_assistant_selfcheck import _ctx, _find, _ok

        client, token, _ = admin_client
        ep = await _endpoint(client, "Big", "big", context_window=200000)
        put = await client.put("/api/settings", json={"default_endpoint_id": ep["id"]})
        assert put.status_code == 200, put.text
        lb = await client.post("/api/lorebooks", json={"name": "Bestiary"})
        await client.post(
            f"/api/lorebooks/{lb.json()['id']}/entries",
            json={"name": "Dragon", "keys": ["dragon"], "content": "A dragon guards the pass."},
        )

        outcome = _ok(await execute(
            await _ctx(client, token), TOOLS["dry_run_lorebook"],
            {"text": "a dragon", "lorebook_id": lb.json()["id"]},
        ))

        budget = _find(outcome, "budget")
        assert budget, outcome
        assert "200000-token window (endpoint, endpoint 'Big')" in budget[0]["message"]
