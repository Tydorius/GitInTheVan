"""Tests for 0.55.1, second batch: the bug report of 2026-12-11 from the
production instance, and the import check it led to.

An OpenAI-compatible endpoint's chat and Passenger calls went through
LiteLLM's `openai/` client with the bare base URL as `api_base`, so a blank
API Base Path posted to `<base>/chat/completions` (404 on llama-swap) while
the model list asked `<base>/v1/models`. No base URL worked for both. Every
path now hangs off one root: base URL plus API Base Path, or `/v1`.

The KoK kit's Chronicle cantrip asked for Role Tag 'validation', which the
user had no endpoint for; nothing said so until a call failed mid-chat.
Importing or creating a cantrip, importing a map, and installing either from
a pack now say which Role Tags none of the user's enabled endpoints carries.
"""

from __future__ import annotations

from typing import Any

import pytest

from app.services.endpoint_needs import cantrip_needs, map_needs
from app.services.upstream import _build_upstream_url, upstream_root
from tests.test_endpoint_failure import PATH, proxy_settings  # noqa: F401 -- fixture
from tests.test_failover import _sse_text
from tests.test_phase17 import _handler, _me, _traced_body

BASE = "http://10.0.0.139:8080"

CHRONICLE = """
const TAG = "validation";
const MODEL = "gemma4:12b"; // the local model as Ollama names it
async function check(context, instructions, ctxText) {
  let out = null;
  try { out = await context.passenger.call({ tag: TAG, instructions: instructions, context: ctxText, model: MODEL }); } catch (e) {}
  return out;
}
"""


def _ok(content: str = "ok") -> dict[str, Any]:
    return {
        "id": "chatcmpl-test", "object": "chat.completion", "created": 1, "model": "m",
        "choices": [{"index": 0, "message": {"role": "assistant", "content": content},
                     "finish_reason": "stop"}],
        "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
    }


@pytest.fixture
def litellm_calls(monkeypatch):
    """Every `litellm.acompletion` call's kwargs; answers "ok", streamed or not."""
    import litellm

    calls: list[dict[str, Any]] = []

    async def fake_acompletion(**kwargs):
        calls.append(kwargs)
        if kwargs.get("stream"):
            async def chunks():
                yield {"id": "c1", "model": "m", "choices": [{"index": 0, "delta": {"content": "ok"}}]}
                yield {"id": "c1", "model": "m", "choices": [
                    {"index": 0, "delta": {}, "finish_reason": "stop"}]}
            return chunks()

        class _Resp:
            def model_dump(self):
                return _ok()

        return _Resp()

    monkeypatch.setattr(litellm, "acompletion", fake_acompletion)
    return calls


async def _compatible_endpoint(client, api_base_path: str = "", **fields) -> dict:
    resp = await client.post("/api/endpoints", json={
        "name": "OpenWebUI", "base_url": BASE, "api_key": "", "provider": "openai_compatible",
        "api_base_path": api_base_path, "default_model": "qwen4-35b-a3b", **fields,
    })
    assert resp.status_code == 201, resp.text
    return resp.json()


class TestOneRootPerEndpoint:
    @pytest.mark.parametrize(("api_base_path", "root"), [
        ("", f"{BASE}/v1"),
        ("/api", f"{BASE}/api"),
        ("/api/coding/paas/v4", f"{BASE}/api/coding/paas/v4"),
        ("/api/chat/completions", f"{BASE}/api"),
    ])
    def test_the_root_and_every_path_under_it_agree(self, api_base_path, root):
        assert upstream_root(BASE, api_base_path) == root
        assert _build_upstream_url(BASE, "/v1/chat/completions", api_base_path) == f"{root}/chat/completions"
        assert _build_upstream_url(BASE, "/v1/models", api_base_path) == f"{root}/models"


@pytest.mark.asyncio
class TestTheChatPathPostsUnderTheRoot:
    @pytest.mark.parametrize(("api_base_path", "root"), [("", f"{BASE}/v1"), ("/api", f"{BASE}/api")])
    @pytest.mark.parametrize("stream", [False, True])
    async def test_litellm_gets_the_root_as_api_base(
        self, admin_client, litellm_calls, proxy_settings, api_base_path, root, stream  # noqa: F811
    ):
        client, _, api_key = admin_client
        ep = await _compatible_endpoint(client, api_base_path)
        put = await client.put("/api/settings", json={"default_endpoint_id": ep["id"]})
        assert put.status_code == 200, put.text

        resp = await client.post(PATH, json={
            "model": "qwen4-35b-a3b", "stream": stream,
            "messages": [{"role": "user", "content": "Hi"}],
        }, headers={"Authorization": f"Bearer {api_key}"})

        assert resp.status_code == 200, resp.text
        assert (_sse_text(resp) if stream else resp.json()["choices"][0]["message"]["content"]) == "ok"
        assert [c["api_base"] for c in litellm_calls] == [root]
        assert litellm_calls[0]["model"] == "openai/qwen4-35b-a3b"
        # Keyless: the OpenAI client sends nothing without a key, so it gets
        # a stand-in (live, llama-swap answered once it did).
        assert litellm_calls[0]["api_key"] == "no-key"

    async def test_a_key_that_is_set_is_the_one_sent(self, monkeypatch, litellm_calls):
        from app.services.upstream import _do_forward

        url = _build_upstream_url(BASE, "/v1/chat/completions", "")
        await _do_forward(
            "POST", url, {}, b'{"model": "m", "messages": []}', __import__("httpx").Timeout(5.0),
            provider="openai_compatible", base_url=BASE, api_key="sk-real",
        )

        assert litellm_calls[0]["api_key"] == "sk-real"

    async def test_a_404_names_the_url_it_posted_to(self, monkeypatch):
        import litellm

        from app.services.upstream import _do_forward

        async def not_found(**kwargs):
            raise litellm.exceptions.NotFoundError(
                message="Error code: 404", model="m", llm_provider="openai",
            )

        monkeypatch.setattr(litellm, "acompletion", not_found)
        url = _build_upstream_url(BASE, "/v1/chat/completions", "")

        data, status = await _do_forward(
            "POST", url, {}, b'{"model": "m", "messages": []}', __import__("httpx").Timeout(5.0),
            provider="openai_compatible", base_url=BASE, api_key="",
        )

        assert status == 404
        assert data["error"]["message"].startswith(f"POST {BASE}/v1/chat/completions: ")


@pytest.mark.asyncio
class TestAPassengerCallPostsUnderTheRoot:
    @pytest.mark.parametrize(("api_base_path", "root"), [("", f"{BASE}/v1"), ("/api", f"{BASE}/api")])
    async def test_litellm_gets_the_root_as_api_base(
        self, admin_client, litellm_calls, api_base_path, root
    ):
        client, _, _ = admin_client
        uid = await _me(client)
        await _compatible_endpoint(client, api_base_path, role_tag="tool_use")
        body = _traced_body(uid)

        text, _ = await (await _handler(body, uid)).call(
            tag="tool_use", instructions="i", context="c", model="qwen4-35b-a3b",
        )

        assert text == "ok"
        assert [c["api_base"] for c in litellm_calls] == [root]


@pytest.mark.asyncio
class TestTheModelListAsksUnderTheRoot:
    async def test_a_filled_api_base_path_replaces_v1(self, admin_client, monkeypatch):
        import httpx

        asked: list[str] = []
        real_get = httpx.AsyncClient.get

        class _Resp:
            status_code = 200

            def json(self):
                return {"data": [{"id": "qwen4-35b-a3b"}]}

        async def fake_get(self, url, **kwargs):
            if not str(url).startswith(BASE):
                return await real_get(self, url, **kwargs)
            asked.append(str(url))
            return _Resp()

        monkeypatch.setattr(httpx.AsyncClient, "get", fake_get)
        client, _, _ = admin_client
        ep = await _compatible_endpoint(client, "/api")

        resp = await client.get(f"/api/endpoints/{ep['id']}/models")

        assert resp.status_code == 200, resp.text
        assert asked == [f"{BASE}/api/models"]


@pytest.mark.asyncio
class TestAnUnmatchedPassengerTagSaysSoWhenItFails:
    async def test_the_note_says_the_tag_matched_nothing(self, admin_client, httpx_mock):
        from tests.test_failover import _Upstream
        from tests.test_phase17 import _make_endpoint

        client, _, _ = admin_client
        uid = await _me(client)
        chosen = await _make_endpoint(client, "Main", "a.test", default_model="a-default")
        put = await client.put("/api/settings", json={"default_endpoint_id": chosen})
        assert put.status_code == 200, put.text
        _Upstream(httpx_mock, "a", failing={("a", "gemma4:12b"): 404, ("a", "a-default"): 404})
        body = _traced_body(uid)

        text, _ = await (await _handler(body, uid)).call(
            tag="validation", instructions="i", context="c", model="gemma4:12b",
        )

        assert text is None
        assert body["_gitv_pending_notices"] == [
            "[OOC: GitV: A Passenger call (tag 'validation') failed: model 'gemma4:12b' failed on "
            "endpoint 'Main' (HTTP 404: down (404)); model 'a-default' failed on endpoint 'Main' "
            "(HTTP 404: down (404)). No enabled endpoint has Role Tag 'validation', so it went to "
            "your default endpoint instead. The script that asked for it got nothing.]"
        ]

    async def test_a_matched_tag_s_note_does_not_say_it(self, admin_client, httpx_mock):
        from tests.test_failover import _Upstream
        from tests.test_phase17 import _make_endpoint

        client, _, _ = admin_client
        uid = await _me(client)
        await _make_endpoint(client, "Judge", "a.test", role_tag="tool_use", default_model="a-default")
        _Upstream(httpx_mock, "a", failing={("a", "a-default"): 500})
        body = _traced_body(uid)

        text, _ = await (await _handler(body, uid)).call(
            tag="tool_use", instructions="i", context="c", model="",
        )

        assert text is None
        assert "Role Tag" not in body["_gitv_pending_notices"][0]


class TestReadingWhatAScriptNeeds:
    def test_a_tag_bound_to_a_const_is_found_with_its_model(self):
        needs = cantrip_needs("KoK Chronicle", CHRONICLE)

        assert [(n.tag, n.model) for n in needs] == [("validation", "gemma4:12b")]

    def test_a_literal_tag_is_found(self):
        code = "await context.passenger.call({ instructions: 'x', tag: 'npc', model: `m-1` })"

        assert [(n.tag, n.model) for n in cantrip_needs("c", code)] == [("npc", "m-1")]

    def test_a_tag_built_at_run_time_is_not_guessed(self):
        code = "const t = pick(); await context.passenger.call({ tag: t + 'x', instructions: 'i' })"

        assert cantrip_needs("c", code) == []

    def test_a_call_with_no_tag_needs_nothing(self):
        assert cantrip_needs("c", "await context.passenger.call({ instructions: 'i' })") == []

    def test_a_map_s_stage_tag_and_embedded_cantrip_are_both_read(self):
        class _Res:
            resource_type = "cantrip"
            name = "Chronicle"
            content = {"name": "Chronicle", "code": CHRONICLE}

        needs = map_needs({"stages": [{"name": "Judge", "endpoint_tag": "judge"}]}, [_Res()])

        assert [(n.where, n.tag, n.kind) for n in needs] == [
            ("Map stage 'Judge'", "judge", "stage"),
            ("Cantrip 'Chronicle'", "validation", "passenger"),
        ]


WARNING = (
    "Cantrip 'KoK Chronicle' uses Role Tag 'validation' and asks for model 'gemma4:12b', "
    "but none of your enabled endpoints has that tag. Create an endpoint with Role Tag "
    "'validation' (a Custom tag works) that serves that model, or change the tag in the "
    "cantrip's script after import. Until then those calls go to your default endpoint."
)


@pytest.mark.asyncio
class TestAnImportSaysWhichEndpointIsMissing:
    async def test_importing_the_chronicle_script_warns(self, admin_client):
        client, _, _ = admin_client

        resp = await client.post("/api/cantrips/import", json={
            "raw": CHRONICLE, "filename": "KoK_Chronicle.js", "name": "KoK Chronicle",
        })

        assert resp.status_code == 201, resp.text
        assert resp.json()["import_warnings"] == [WARNING]

    async def test_creating_it_from_pasted_code_warns_too(self, admin_client):
        client, _, _ = admin_client

        resp = await client.post("/api/cantrips", json={"name": "KoK Chronicle", "code": CHRONICLE})

        assert resp.status_code == 201, resp.text
        assert resp.json()["import_warnings"] == [WARNING]

    @pytest.mark.parametrize("tag_fields", [
        {"role_tag": "validation"},
        {"role_tag": "custom", "custom_tag": "validation"},
    ])
    async def test_no_warning_once_an_endpoint_has_the_tag(self, admin_client, tag_fields):
        client, _, _ = admin_client
        await _compatible_endpoint(client, **tag_fields)

        resp = await client.post("/api/cantrips/import", json={
            "raw": CHRONICLE, "filename": "KoK_Chronicle.js",
        })

        assert resp.status_code == 201, resp.text
        assert resp.json()["import_warnings"] == []

    async def test_a_disabled_endpoint_with_the_tag_does_not_count(self, admin_client):
        client, _, _ = admin_client
        await _compatible_endpoint(client, role_tag="validation", enabled=False)

        resp = await client.post("/api/cantrips/import", json={
            "raw": CHRONICLE, "filename": "KoK_Chronicle.js", "name": "KoK Chronicle",
        })

        assert resp.json()["import_warnings"] == [WARNING]

    async def test_importing_a_map_warns_about_a_stage_s_tag(self, admin_client):
        client, _, _ = admin_client

        resp = await client.post("/api/maps/import", json={"data": {
            "name": "Judged", "stages": [{"name": "Judge", "stage_order": 1, "endpoint_tag": "judge"}],
        }})

        assert resp.status_code == 201, resp.text
        assert resp.json()["import_warnings"] == [
            "Map stage 'Judge' runs on Role Tag 'judge', but none of your enabled endpoints has "
            "that tag. Create an endpoint with Role Tag 'judge' (a Custom tag works), or change "
            "the stage's Endpoint Tag after import. Until then those calls go to your default "
            "endpoint."
        ]

class TestABaseUrlEndingInV1KeepsItsAddress:
    """Chat worked on an OpenAI-compatible endpoint only with `/v1` in the
    base URL. The upgrade moves it into the blank API Base Path, so the root
    every call now uses is the address chat already went to."""

    def _run(self, rows: list[tuple[str, str, str]]) -> list[tuple[str, str, str]]:
        import sqlite3

        from app.services.migrations import MIGRATIONS, _resolve_sql

        sql = _resolve_sql(dict(MIGRATIONS)["078_openai_compatible_v1_into_api_base_path"], "sqlite")
        db = sqlite3.connect(":memory:")
        db.execute("CREATE TABLE endpoints (provider TEXT, base_url TEXT, api_base_path TEXT)")
        db.executemany("INSERT INTO endpoints VALUES (?, ?, ?)", rows)
        for statement in (s.strip() for s in sql.split(";")):
            if statement:
                db.execute(statement)
        return db.execute("SELECT provider, base_url, api_base_path FROM endpoints").fetchall()

    def test_the_v1_moves_and_the_root_is_unchanged(self):
        before = [
            ("openai_compatible", f"{BASE}/v1", ""),
            ("custom_openai", f"{BASE}/v1/", ""),
        ]

        after = self._run(before)

        assert after == [
            ("openai_compatible", BASE, "/v1"),
            ("custom_openai", BASE, "/v1"),
        ]
        assert [upstream_root(b, p) for _, b, p in after] == [f"{BASE}/v1", f"{BASE}/v1"]

    def test_everything_else_is_left_alone(self):
        rows = [
            ("openai_compatible", BASE, ""),  # already right
            ("openai_compatible", f"{BASE}/v1", "/api"),  # a path was chosen
            ("", f"{BASE}/v1", ""),  # raw passthrough: not this provider
            ("gemini", "https://generativelanguage.googleapis.com/v1", ""),
            ("openai_compatible", f"{BASE}/api/v1beta", ""),  # not a trailing /v1
        ]

        assert self._run(rows) == rows
