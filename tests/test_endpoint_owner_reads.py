"""Endpoint reads that resolve a stored id must filter by the requesting user.

Rule 23. Four reads did not, found by a sweep of every `select(Endpoint)` in
the app while fixing the first two: the Assistant self-check's parameter
explanation (summarizer scope), its judge probe and its summarizer probe, and
the verification tester route. Three of the four then send a call with that
endpoint's stored key. The settings routes have refused a foreign id since
0.49.0, so the case is an id stored before that; each test writes the foreign
id straight into the settings row, as that older data would be.
"""

from __future__ import annotations

import json

import pytest
from sqlalchemy import select

from app.models.user_settings import UserSettings
from app.services.assistant.executor import execute
from app.services.assistant.registry import TOOLS
from tests.conftest import TestSessionLocal
from tests.test_assistant_selfcheck import _ctx, _ok, _second_user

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
