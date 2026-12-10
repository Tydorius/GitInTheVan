"""Endpoint reads that resolve a stored id must filter by the requesting user.

Rule 23. Five reads did not. Four were found by a sweep of every
`select(Endpoint)` in the app while fixing the first two: the Assistant
self-check's parameter explanation (summarizer scope), its judge probe and
its summarizer probe, and the verification tester route. Three of those four
then send a call with that endpoint's stored key. The fifth was found by the
kept sweep below once it also looked at relationship loaders: the Assistant's
routing report named the endpoint an API key is pinned to, whoever owns it.
The write paths have refused a foreign id since 0.49.0 and 0.49.1, so the
case is an id stored before those; each test writes the foreign id straight
into its row, as that older data would be.

The sweep is kept as the last class: a statement that reaches an `Endpoint`
row without an owner filter fails the suite unless a comment on it says why.
"""

from __future__ import annotations

import ast
import json
from pathlib import Path

import pytest
from sqlalchemy import select

import app
from app.models.user_settings import UserSettings
from app.services.assistant.executor import execute
from app.services.assistant.registry import TOOLS
from tests.conftest import TestSessionLocal
from tests.test_assistant_selfcheck import _ctx, _find, _ok, _second_user

THEIRS_URL = "https://theirs-llm.invalid"
JUDGE_REPLY = {
    "choices": [
        {"message": {"role": "assistant", "content": json.dumps(
            {"violation": False, "reason": "", "severity": "none"})}}
    ]
}
SUMMARY_REPLY = {"choices": [{"message": {"role": "assistant", "content": "Their summary."}}]}


async def _foreign_endpoint(client) -> str:
    """A second user's endpoint, carrying a parameter the caller does not have."""
    other_token, _ = await _second_user(client)
    made = await client.post(
        "/api/endpoints",
        json={
            "name": "TheirsLLM",
            "base_url": THEIRS_URL,
            "api_key": "sk-theirs",
            "default_model": "theirs-model",
        },
        headers={"Authorization": f"Bearer {other_token}"},
    )
    assert made.status_code == 201, made.text
    tuned = await client.put(
        f"/api/endpoints/{made.json()['id']}",
        json={"parameters": [{"name": "temperature", "type": "number", "value": 0.25}]},
        headers={"Authorization": f"Bearer {other_token}"},
    )
    assert tuned.status_code == 200, tuned.text
    return made.json()["id"]


async def _admin_id(client) -> str:
    me = await client.get("/api/auth/me")
    assert me.status_code == 200
    return me.json()["id"]


async def _store(user_id: str, **columns) -> None:
    """Write settings columns directly, as data saved before the checks would be."""
    async with TestSessionLocal() as db:
        row = (await db.execute(select(UserSettings).where(UserSettings.user_id == user_id))).scalar_one()
        for name, value in columns.items():
            setattr(row, name, value)
        await db.commit()


def _their_calls(httpx_mock) -> list[str]:
    return [str(r.url) for r in httpx_mock.get_requests() if str(r.url).startswith(THEIRS_URL)]


class TestSelfCheckReads:
    @pytest.mark.asyncio
    async def test_parameter_explanation_does_not_show_another_users_endpoint(self, admin_client):
        client, token, _ = admin_client
        foreign_id = await _foreign_endpoint(client)
        admin_id = await _admin_id(client)
        made = await client.put("/api/summarization/settings", json={"summarization_enabled": True})
        assert made.status_code == 200, made.text
        await _store(admin_id, summarization_endpoint_id=foreign_id)

        ctx = await _ctx(client, token)
        outcome = _ok(await execute(ctx, TOOLS["explain_parameters"], {"scope": "summarizer"}))

        assert len(outcome) == 1
        assert "TheirsLLM" not in outcome[0]["detail"]
        assert "temperature" not in json.loads(outcome[0]["detail"])["values"]

    @pytest.mark.httpx_mock(assert_all_responses_were_requested=False)
    @pytest.mark.asyncio
    async def test_judge_probe_makes_no_call_on_another_users_endpoint(self, admin_client, httpx_mock):
        client, token, _ = admin_client
        foreign_id = await _foreign_endpoint(client)
        admin_id = await _admin_id(client)
        made = await client.put("/api/verification/settings", json={"verification_enabled": True})
        assert made.status_code == 200, made.text
        await _store(admin_id, verification_endpoint_id=foreign_id)

        # Registered so that a regression shows as a request to their URL.
        httpx_mock.add_response(url=f"{THEIRS_URL}/v1/chat/completions", json=JUDGE_REPLY, status_code=200)

        ctx = await _ctx(client, token)
        outcome = _ok(await execute(ctx, TOOLS["probe_judge"], {}))

        assert len(outcome) == 1
        assert outcome[0]["passed"] is False
        assert "not found or is disabled" in outcome[0]["message"]
        assert _their_calls(httpx_mock) == []

    @pytest.mark.httpx_mock(assert_all_responses_were_requested=False)
    @pytest.mark.asyncio
    async def test_summarizer_probe_makes_no_call_on_another_users_endpoint(self, admin_client, httpx_mock):
        client, token, _ = admin_client
        foreign_id = await _foreign_endpoint(client)
        admin_id = await _admin_id(client)
        made = await client.put("/api/summarization/settings", json={"summarization_enabled": True})
        assert made.status_code == 200, made.text
        await _store(admin_id, summarization_endpoint_id=foreign_id)

        httpx_mock.add_response(url=f"{THEIRS_URL}/v1/chat/completions", json=SUMMARY_REPLY, status_code=200)

        ctx = await _ctx(client, token)
        outcome = _ok(await execute(ctx, TOOLS["probe_summarizer"], {}))

        assert len(outcome) == 1
        assert outcome[0]["passed"] is False
        assert "not found or is disabled" in outcome[0]["message"]
        assert _their_calls(httpx_mock) == []


class TestVerificationTester:
    @pytest.mark.httpx_mock(assert_all_responses_were_requested=False)
    @pytest.mark.asyncio
    async def test_a_supplied_foreign_endpoint_id_is_a_404(self, admin_client, httpx_mock):
        client, _, _ = admin_client
        foreign_id = await _foreign_endpoint(client)
        httpx_mock.add_response(url=f"{THEIRS_URL}/v1/chat/completions", json=JUDGE_REPLY, status_code=200)

        resp = await client.post(
            "/api/verification/test",
            json={"content": "A reply to check.", "prompt": "Check it.", "endpoint_id": foreign_id},
        )

        assert resp.status_code == 404, resp.text
        assert resp.json()["detail"] == "Endpoint not found"
        assert _their_calls(httpx_mock) == []

    @pytest.mark.httpx_mock(assert_all_responses_were_requested=False)
    @pytest.mark.asyncio
    async def test_a_stored_foreign_endpoint_id_does_not_resolve(self, admin_client, httpx_mock):
        client, _, _ = admin_client
        foreign_id = await _foreign_endpoint(client)
        admin_id = await _admin_id(client)
        made = await client.put("/api/verification/settings", json={"verification_enabled": True})
        assert made.status_code == 200, made.text
        await _store(admin_id, verification_endpoint_id=foreign_id)

        httpx_mock.add_response(url=f"{THEIRS_URL}/v1/chat/completions", json=JUDGE_REPLY, status_code=200)

        resp = await client.post(
            "/api/verification/test", json={"content": "A reply to check.", "prompt": "Check it."}
        )

        assert resp.status_code == 404, resp.text
        assert resp.json()["detail"] == "Verification endpoint not found or disabled"
        assert _their_calls(httpx_mock) == []


class TestTheAssistantsRoutingReport:
    @pytest.mark.asyncio
    async def test_it_does_not_name_another_users_endpoint(self, admin_client):
        """An API key's pin, stored before pins were owner-checked, reached
        its endpoint through a relationship: named here, whoever owns it. It
        is read the way routing reads it now, so the key falls back."""
        from app.models.api_key import ApiKey

        client, token, _ = admin_client
        foreign_id = await _foreign_endpoint(client)
        own = await client.post("/api/endpoints", json={"name": "Mine", "base_url": "http://mine.test"})
        assert own.status_code == 201, own.text
        put = await client.put("/api/settings", json={"default_endpoint_id": own.json()["id"]})
        assert put.status_code == 200, put.text
        made = await client.post("/api/api-keys", json={"label": "pinned", "endpoint_id": own.json()["id"]})
        assert made.status_code == 201, made.text
        async with TestSessionLocal() as db:
            row = (await db.execute(
                select(ApiKey).where(ApiKey.id == made.json()["id"])
            )).scalar_one()
            row.endpoint_id = foreign_id
            await db.commit()

        ctx = await _ctx(client, token)
        outcome = _ok(await execute(ctx, TOOLS["report_routing"], {}))

        assert "TheirsLLM" not in json.dumps(outcome)
        (pinned,) = _find(outcome, "api key: pinned")
        assert pinned["message"] == "Routes to 'Mine'"


# ---------------------------------------------------------------------------
# The sweep, kept
# ---------------------------------------------------------------------------

MARKER = "owner-scope:"
LOADERS = ("selectinload", "joinedload", "subqueryload", "contains_eager")
# The relationships in app/models that lead to an `Endpoint` row. A loader
# that names one reads the row by key, with no filter of its own.
REACHES_AN_ENDPOINT = {
    "endpoint", "endpoints", "default_endpoint", "verification_endpoint",
    "summarization_endpoint", "lexicon_endpoint", "assistant_endpoint",
}


def _called_name(call: ast.Call) -> str:
    func = call.func
    if isinstance(func, ast.Name):
        return func.id
    if isinstance(func, ast.Attribute):
        return func.attr
    return ""


def _selects_endpoint(call: ast.Call) -> bool:
    """`select(Endpoint…)`: the model, or one of its columns."""
    if _called_name(call) != "select" or not call.args:
        return False
    first = call.args[0]
    if isinstance(first, ast.Attribute) and isinstance(first.value, ast.Name):
        first = first.value
    return isinstance(first, ast.Name) and first.id == "Endpoint"


def _loads_an_endpoint(call: ast.Call) -> bool:
    """A loader option naming a relationship that leads to an `Endpoint`."""
    if _called_name(call) not in LOADERS or not call.args:
        return False
    first = call.args[0]
    return isinstance(first, ast.Attribute) and first.attr in REACHES_AN_ENDPOINT


def endpoint_reads_without_owner(root: Path) -> list[str]:
    """`file:line` of every statement that reads an `Endpoint` row and neither
    filters by `Endpoint.user_id` nor carries an `owner-scope:` reason.

    A statement reads one by selecting the model or one of its columns, or
    by loading a relationship that leads to it. The reason is a comment on
    the statement's own lines or on the line just above it.
    """
    found: list[str] = []
    for path in sorted(root.rglob("*.py")):
        source = path.read_text(encoding="utf-8")
        lines = source.splitlines()
        tree = ast.parse(source)
        parents = {child: node for node in ast.walk(tree) for child in ast.iter_child_nodes(node)}
        for node in ast.walk(tree):
            if not (isinstance(node, ast.Call) and (_selects_endpoint(node) or _loads_an_endpoint(node))):
                continue
            statement = node
            while statement is not None and not isinstance(statement, ast.stmt):
                statement = parents.get(statement)
            if statement is None:
                found.append(f"{path.as_posix()}:{node.lineno}")
                continue
            text = "\n".join(lines[statement.lineno - 1: statement.end_lineno])
            above = lines[statement.lineno - 2] if statement.lineno >= 2 else ""
            if "Endpoint.user_id" in text or MARKER in text or MARKER in above:
                continue
            found.append(f"{path.as_posix()}:{statement.lineno}")
    return found


class TestEveryReadOfAnEndpointFiltersByOwner:
    def test_the_sweep_notices_an_unowned_read_and_accepts_the_two_ways_of_owning_it(self, tmp_path):
        def sweep(text: str) -> list[str]:
            (tmp_path / "sample.py").write_text(text, encoding="utf-8")
            return endpoint_reads_without_owner(tmp_path)

        assert sweep("x = select(Endpoint).where(Endpoint.id == i)\n") != []
        assert sweep("x = await db.execute(\n    select(Endpoint).where(Endpoint.id == i),\n)\n") != []
        assert sweep("x = select(Endpoint).where(Endpoint.id == i, Endpoint.user_id == u)\n") == []
        assert sweep("x = select(Endpoint.id).where(Endpoint.id == i, Endpoint.user_id == u)\n") == []
        assert sweep("# owner-scope: the row this route has just created\nx = select(Endpoint).where(Endpoint.id == i)\n") == []
        assert sweep("x = select(EndpointModel).where(EndpointModel.id == i)\n") == []
        assert sweep("x = select(ApiKey).options(selectinload(ApiKey.endpoint))\n") != []
        assert sweep("x = select(Map).options(joinedload(Map.default_endpoint))\n") != []
        assert sweep("x = select(ApiKey).options(selectinload(ApiKey.user))\n") == []
        assert sweep("x = select(EndpointModel).options(selectinload(EndpointModel.endpoint))\n") != []
        assert sweep("x = select(Map).options(selectinload(Map.stages).selectinload(MapStage.resources))\n") == []
        assert sweep("# owner-scope: why\nx = select(ApiKey).options(joinedload(ApiKey.endpoint))\n") == []

    def test_no_statement_reads_an_endpoint_without_its_owner(self):
        """The sweep that found the reads above, run on every commit. A new
        query or loader that reaches an `Endpoint` without an owner filter
        fails here unless a comment on it says why it needs none."""
        assert endpoint_reads_without_owner(Path(app.__file__).parent) == []
