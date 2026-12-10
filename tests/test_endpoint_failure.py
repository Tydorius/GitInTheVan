"""An endpoint's "on failure" setting follows the endpoint through the calls
that produce the chat's reply.

tests/test_failover.py covers the main reply. This file covers the other
calls that make it -- the verification judge, a map stage, a Passenger call,
a tool round -- what each does when every attempt has failed, the attempt
order itself, the Debug timeline (rule 16), the reply's place in its
conversation, and the upgrade path (rule 10).

Not covered, and as before: the summarizers, the lexicon compile and the
Assistant make one attempt on the endpoint each is set to use.

What remains of a failure, by call:

- the judge: the judgment is marked errored and the reply passes through
  unchecked, as it always has;
- a map stage: the failure becomes the reply, naming the stage;
- a Passenger call: resolves to null and the request is forwarded untouched,
  as it always has.
"""
import json
import re
from typing import Any

import httpx
import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import OperationalError
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.models.cantrip import Cantrip
from app.models.endpoint import Endpoint
from app.services.routing import Attempt, FailoverEndpoint, attempts_for
from tests.conftest import TestSessionLocal
from tests.test_failover import _anchors, _Upstream
from tests.test_phase17 import _handler, _make_endpoint, _me, _stage_names, _traced_body

APPROVE = json.dumps({"violation": False, "reason": "", "severity": "none"})
PATH = "/v1/chat/completions"


@pytest.fixture
def proxy_settings(monkeypatch):
    from app.config import Settings

    monkeypatch.setattr("app.services.proxy.settings", Settings(
        default_endpoint_url="http://primary.test",
        default_endpoint_api_key="sk-primary",
    ))


async def _endpoint(client, name: str, host: str, **fields) -> dict:
    resp = await client.post("/api/endpoints", json={
        "name": name, "base_url": f"http://{host}.test", "api_key": "sk-test", **fields,
    })
    assert resp.status_code == 201, resp.text
    return resp.json()


async def _chain(db, row: Endpoint, user_id: str):
    """The chain routing would build for this endpoint, read while the
    session is open."""
    from app.services.routing import _build_failover_chain

    return await _build_failover_chain(db, row, user_id)


async def _reply(client, api_key, model: str | None = "test") -> tuple[int, str]:
    body = {"messages": [{"role": "user", "content": "Hi"}]}
    if model is not None:
        body["model"] = model
    resp = await client.post(
        PATH, json=body, headers={"Authorization": f"Bearer {api_key}"}
    )
    assert resp.status_code in (200, 503), resp.text
    return resp.status_code, resp.json()["choices"][0]["message"]["content"]


# ============================================================================
# Unit: the attempt order
# ============================================================================


def _candidate(name: str, default_model: str = "", **extra: Any) -> FailoverEndpoint:
    """As routing builds it: `model` and `default_model` are both the
    endpoint's Default Model when no caller passes a model of its own."""
    return FailoverEndpoint(
        endpoint_id=f"ep-{name}", endpoint_name=name,
        base_url=f"https://{name.lower()}.test",
        model=default_model, default_model=default_model, **extra,
    )


def _plan(*chain: FailoverEndpoint, named: str = "") -> list[tuple[str, str, bool]]:
    """(endpoint, model, is the Default Model standing in) for each attempt."""
    return [(a.candidate.endpoint_name, a.model, a.default_retry) for a in attempts_for(list(chain), named)]


class TestAttemptsFor:
    """One list every caller of an endpoint walks. `chain` is in link order."""

    def test_the_request_s_model_then_the_endpoint_s_default_model(self):
        assert _plan(_candidate("A", "d"), named="x") == [("A", "x", False), ("A", "d", True)]

    def test_the_default_model_once_when_the_request_named_it(self):
        assert _plan(_candidate("A", "d"), named="d") == [("A", "d", False)]

    def test_an_endpoint_without_a_default_model_makes_no_retry(self):
        assert _plan(_candidate("A"), named="x") == [("A", "x", False)]

    def test_the_endpoint_can_be_set_to_stop(self):
        a = _candidate("A", "d", retry_with_default_model=False)
        assert _plan(a, named="x") == [("A", "x", False)]

    def test_a_request_that_names_no_model_starts_on_the_default_model(self):
        assert _plan(_candidate("A", "d")) == [("A", "d", False)]
        assert _plan(_candidate("A")) == [("A", "", False)]

    def test_the_model_given_for_a_link_outranks_the_request_s_on_the_failover_endpoint(self):
        a = _candidate("A", "d", failover_endpoint_id="ep-B", failover_model="m")
        b = _candidate("B", "d2")
        assert _plan(a, b, named="x") == [
            ("A", "x", False), ("A", "d", True), ("B", "m", False), ("B", "d2", True),
        ]

    def test_a_blank_model_for_the_link_leaves_the_request_s_model_in_place(self):
        a = _candidate("A", "d", failover_endpoint_id="ep-B")
        b = _candidate("B", "d2")
        assert _plan(a, b, named="x") == [
            ("A", "x", False), ("A", "d", True), ("B", "x", False), ("B", "d2", True),
        ]

    def test_each_endpoint_decides_its_own_retry(self):
        a = _candidate("A", "d", failover_endpoint_id="ep-B", failover_model="m")
        b = _candidate("B", "m", retry_with_default_model=False)
        assert _plan(a, b, named="x") == [("A", "x", False), ("A", "d", True), ("B", "m", False)]

    def test_nothing_named_and_no_default_model_is_sent_without_a_model(self):
        assert _plan(_candidate("A")) == [("A", "", False)]
        assert Attempt(_candidate("A"), "").default_retry is False

    def test_an_empty_chain_makes_no_attempts(self):
        assert attempts_for([], "x") == []


# ============================================================================
# The verification judge
# ============================================================================


class TestTheJudge:
    """A judgement endpoint is the reason the setting lives on the endpoint:
    its user decides whether it stops or shifts to the default or another
    endpoint."""

    async def _verification_on(self, client, **judge_fields: Any) -> dict:
        driver = await _endpoint(client, "Main", "driver")
        put = await client.put("/api/settings", json={"default_endpoint_id": driver["id"]})
        assert put.status_code == 200, put.text
        judge = await _endpoint(client, "Verifier", "verifier", default_model="judge-model", **judge_fields)
        rule = await client.post("/api/verification/rules", json={
            "name": "Char Check", "prompt": "Response must stay in character.", "max_retries": 1,
        })
        assert rule.status_code in (200, 201), rule.text
        settings = await client.put("/api/verification/settings", json={
            "verification_enabled": True,
            "verification_endpoint_id": judge["id"],
            "verification_model": "fast-judge",
        })
        assert settings.status_code == 200, settings.text
        return judge

    async def test_the_judge_tries_its_endpoint_s_default_model_and_the_reply_says_so(
        self, admin_client, httpx_mock, proxy_settings
    ):
        client, _, api_key = admin_client
        await self._verification_on(client)
        upstream = _Upstream(
            httpx_mock, "driver", "verifier",
            failing={("verifier", "fast-judge"): 500}, ok_content={"verifier": APPROVE},
        )

        status, reply = await _reply(client, api_key)

        assert upstream.sent == [
            ("driver", "test"), ("verifier", "fast-judge"), ("verifier", "judge-model"),
        ]
        assert status == 200
        assert reply == (
            "ok\n\n[OOC: GitV: model 'fast-judge' failed on endpoint 'Verifier' (HTTP 500: down (500)); "
            "fell back to default model 'judge-model' for the 'Char Check' check]"
        )

    async def test_a_judge_endpoint_set_to_stop_leaves_the_reply_unchecked_and_says_nothing(
        self, admin_client, httpx_mock, proxy_settings
    ):
        client, _, api_key = admin_client
        await self._verification_on(client, retry_with_default_model=False)
        upstream = _Upstream(httpx_mock, "driver", "verifier", failing={("verifier", "fast-judge"): 500})

        status, reply = await _reply(client, api_key)

        assert upstream.sent == [("driver", "test"), ("verifier", "fast-judge")]
        assert (status, reply) == (200, "ok")

    async def test_the_judge_follows_its_endpoint_s_failover_link(
        self, admin_client, httpx_mock, proxy_settings
    ):
        client, _, api_key = admin_client
        judge = await self._verification_on(client, retry_with_default_model=False)
        backup = await _endpoint(client, "Backup", "backup")
        linked = await client.put(f"/api/endpoints/{judge['id']}", json={"failover_endpoint_id": backup["id"]})
        assert linked.status_code == 200, linked.text
        upstream = _Upstream(
            httpx_mock, "driver", "verifier", "backup",
            failing={("verifier", "fast-judge"): 500}, ok_content={"verifier": APPROVE, "backup": APPROVE},
        )

        status, reply = await _reply(client, api_key)

        assert upstream.sent == [
            ("driver", "test"), ("verifier", "fast-judge"), ("backup", "fast-judge"),
        ]
        assert (status, reply) == (
            200,
            "ok\n\n[OOC: GitV: model 'fast-judge' failed on endpoint 'Verifier' (HTTP 500: down (500)); "
            "fell back to endpoint 'Backup' for the 'Char Check' check]",
        )

    async def test_a_judge_that_answers_first_time_adds_nothing(self, admin_client, httpx_mock, proxy_settings):
        client, _, api_key = admin_client
        await self._verification_on(client)
        _Upstream(httpx_mock, "driver", "verifier", ok_content={"verifier": APPROVE})

        status, reply = await _reply(client, api_key)

        assert (status, reply) == (200, "ok")


# ============================================================================
# A map stage
# ============================================================================


def _stage(order: int, name: str, tag: str, **fields: Any) -> dict:
    return {
        "stage_order": order,
        "name": name,
        "system_instructions": f"Instructions for {name}.",
        "endpoint_tag": tag,
        "model_override": "",
        "driver_callable_turns": 0,
        "verification_enabled": False,
        "output_mode": "persist",
        "base_prompt_mode": "full",
        "condition_json": "",
        "resources": [],
        **fields,
    }


class TestAMapStage:
    async def _map_on(self, client, stage_tag: str = "planner", **stage_fields: Any) -> None:
        driver = await _endpoint(client, "Default", "default")
        put = await client.put("/api/settings", json={"default_endpoint_id": driver["id"]})
        assert put.status_code == 200, put.text
        created = await client.post("/api/maps", json={
            "name": "Routed", "tag": "", "stages": [_stage(1, "Plan", stage_tag, **stage_fields)],
        })
        assert created.status_code == 201, created.text
        put = await client.put("/api/settings", json={"default_map_id": created.json()["id"]})
        assert put.status_code == 200, put.text

    async def test_a_stage_tries_its_endpoint_s_default_model_and_the_reply_says_so(
        self, admin_client, httpx_mock, proxy_settings
    ):
        client, _, api_key = admin_client
        await self._map_on(client)
        await _endpoint(client, "Planner", "planner", role_tag="planner", default_model="plan-model")
        upstream = _Upstream(httpx_mock, "default", "planner", failing={("planner", "fancy-model"): 500})

        status, reply = await _reply(client, api_key, model="fancy-model")

        assert upstream.sent == [("planner", "fancy-model"), ("planner", "plan-model")]
        assert status == 200
        assert reply == (
            "ok\n\n[OOC: GitV: model 'fancy-model' failed on endpoint 'Planner' (HTTP 500: down (500)); "
            "fell back to default model 'plan-model' for stage 1 'Plan' of map 'Routed']"
        )

    async def test_a_stage_whose_every_attempt_fails_becomes_the_reply(
        self, admin_client, httpx_mock, proxy_settings
    ):
        """Before 0.55.0 the map returned a 503, which a chat client shows as
        a generic failure of its own."""
        client, _, api_key = admin_client
        await self._map_on(client)
        await _endpoint(client, "Planner", "planner", role_tag="planner", default_model="plan-model")
        upstream = _Upstream(
            httpx_mock, "default", "planner",
            failing={("planner", "fancy-model"): 500, ("planner", "plan-model"): 503},
        )

        status, reply = await _reply(client, api_key, model="fancy-model")

        assert upstream.sent == [("planner", "fancy-model"), ("planner", "plan-model")]
        assert status == 200
        assert reply == (
            "[OOC: GitV: Stage 1 'Plan' of map 'Routed' failed: model 'fancy-model' failed on endpoint "
            "'Planner' (HTTP 500: down (500)); model 'plan-model' failed on endpoint 'Planner' (HTTP 503: down (503))]"
        )
        # The failed request is still a turn of the chat.
        assert len(await _anchors()) == 1

    async def test_a_stage_follows_its_endpoint_s_failover_link(
        self, admin_client, httpx_mock, proxy_settings
    ):
        client, _, api_key = admin_client
        await self._map_on(client)
        planner = await _endpoint(client, "Planner", "planner", role_tag="planner", retry_with_default_model=False)
        backup = await _endpoint(client, "Backup", "backup")
        linked = await client.put(f"/api/endpoints/{planner['id']}", json={"failover_endpoint_id": backup["id"]})
        assert linked.status_code == 200, linked.text
        upstream = _Upstream(httpx_mock, "default", "planner", "backup", failing={("planner", "fancy-model"): 500})

        status, reply = await _reply(client, api_key, model="fancy-model")

        assert upstream.sent == [("planner", "fancy-model"), ("backup", "fancy-model")]
        assert (status, reply) == (
            200,
            "ok\n\n[OOC: GitV: model 'fancy-model' failed on endpoint 'Planner' (HTTP 500: down (500)); "
            "fell back to endpoint 'Backup' for stage 1 'Plan' of map 'Routed']",
        )

    async def test_a_tag_s_members_stay_in_priority_order_and_each_bring_its_own_link(
        self, admin_client, httpx_mock, proxy_settings
    ):
        """The stage's tag names a group the user chose for it, so the group
        stays a list of starting points; the first one's failover is tried
        before the second one."""
        client, _, api_key = admin_client
        await self._map_on(client)
        first = await _endpoint(
            client, "Planner A", "planner-a", role_tag="planner", priority=1, retry_with_default_model=False
        )
        await _endpoint(client, "Planner B", "planner-b", role_tag="planner", priority=2)
        backup = await _endpoint(client, "Backup", "backup")
        linked = await client.put(f"/api/endpoints/{first['id']}", json={
            "failover_endpoint_id": backup["id"],
        })
        assert linked.status_code == 200, linked.text
        hosts = ("planner-a", "planner-b", "backup")
        upstream = _Upstream(
            httpx_mock, "default", *hosts,
            failing={("planner-a", "fancy-model"): 500},
            ok_content={host: f"from {host}" for host in hosts},
        )

        status, reply = await _reply(client, api_key, model="fancy-model")

        assert upstream.sent == [("planner-a", "fancy-model"), ("backup", "fancy-model")]
        assert (status, reply) == (
            200,
            "from backup\n\n[OOC: GitV: model 'fancy-model' failed on endpoint 'Planner A' (HTTP 500: down (500)); "
            "fell back to endpoint 'Backup' for stage 1 'Plan' of map 'Routed']",
        )

    async def test_a_stage_on_another_endpoint_gets_that_endpoint_s_default_model_for_a_nameless_request(
        self, admin_client, httpx_mock, proxy_settings
    ):
        """The request names no model and the routing endpoint has none: the
        stage used to send no model at all rather than its own endpoint's."""
        client, _, api_key = admin_client
        await self._map_on(client)
        await _endpoint(client, "Planner", "planner", role_tag="planner", default_model="plan-model")
        upstream = _Upstream(httpx_mock, "default", "planner")

        status, reply = await _reply(client, api_key, model=None)

        assert upstream.sent == [("planner", "plan-model")]
        assert (status, reply) == (200, "ok")

    async def test_a_stage_sends_no_model_when_nobody_named_one(self, admin_client, httpx_mock, proxy_settings):
        """The routing endpoint has a Default Model and the stage's endpoint
        has none. The routing endpoint's model is not the stage's to send."""
        client, _, api_key = admin_client
        driver = await _endpoint(client, "Default", "default", default_model="routing-default")
        put = await client.put("/api/settings", json={"default_endpoint_id": driver["id"]})
        assert put.status_code == 200, put.text
        created = await client.post("/api/maps", json={
            "name": "Routed", "tag": "", "stages": [_stage(1, "Plan", "planner")],
        })
        await client.put("/api/settings", json={"default_map_id": created.json()["id"]})
        await _endpoint(client, "Planner", "planner", role_tag="planner")
        upstream = _Upstream(httpx_mock, "default", "planner")

        status, reply = await _reply(client, api_key, model=None)

        assert status == 200
        assert "model" not in upstream.bodies[0], upstream.bodies[0].get("model")
        assert reply == "ok"

    async def test_a_tool_round_in_a_stage_that_fails_becomes_the_reply(
        self, admin_client, monkeypatch, httpx_mock, proxy_settings
    ):
        """A stage's tool round forwards a copy of the body. The failure has
        to reach the body the proxy reads for the stage to fail as a reply."""
        client, _, api_key = admin_client
        await self._map_on(client, driver_callable_turns=1)
        await _endpoint(client, "Planner", "planner", role_tag="planner", default_model="plan-model")

        uid = (await client.get("/api/auth/me")).json()["id"]

        async def tools(*args: Any, **kwargs: Any) -> list[Cantrip]:
            return [_tool(uid)]

        monkeypatch.setattr("app.services.cantrip._load_active_cantrips", tools)
        upstream = _Upstream(
            httpx_mock, "default", "planner",
            failing={("planner", "fancy-model"): 500, ("planner", "plan-model"): 503},
        )

        status, reply = await _reply(client, api_key, model="fancy-model")

        assert upstream.sent == [("planner", "fancy-model"), ("planner", "plan-model")]
        assert status == 200
        assert reply == (
            "[OOC: GitV: Stage 1 'Plan' of map 'Routed' failed: model 'fancy-model' failed on endpoint "
            "'Planner' (HTTP 500: down (500)); model 'plan-model' failed on endpoint 'Planner' (HTTP 503: down (503))]"
        )


# ============================================================================
# A Passenger call
# ============================================================================


class TestAPassengerCall:
    """A Passenger call's result goes to the script that asked for it, so the
    player is told nothing; the call still gets the endpoint's attempts."""

    async def test_the_script_s_model_then_the_endpoint_s_default_model(self, admin_client, httpx_mock):
        client, _, _ = admin_client
        uid = await _me(client)
        await _make_endpoint(client, "Psg A", "a.test", role_tag="tool_use", default_model="a-default")
        upstream = _Upstream(httpx_mock, "a", failing={("a", "fancy"): 500})
        body = _traced_body(uid)

        text, outcome = await (await _handler(body, uid)).call(
            tag="tool_use", instructions="i", context="c", model="fancy"
        )

        assert (text, outcome) == ("ok", "'Psg A' on a-default after 1 failover(s), 2 chars")
        assert upstream.sent == [("a", "fancy"), ("a", "a-default")]
        assert [row["failover_attempt"] for row in body["_gitv_metrics"]["rows_llm"]] == [0, 1]
        assert "_gitv_pending_notices" not in body

    async def test_it_follows_the_endpoint_s_failover_link(self, admin_client, httpx_mock):
        client, _, _ = admin_client
        uid = await _me(client)
        first = await _make_endpoint(client, "Psg A", "a.test", role_tag="tool_use", retry_with_default_model=False)
        second = await _make_endpoint(client, "Psg B", "b.test", role_tag="default")
        linked = await client.put(f"/api/endpoints/{first}", json={"failover_endpoint_id": second})
        assert linked.status_code == 200, linked.text
        upstream = _Upstream(httpx_mock, "a", "b", failing={("a", "fancy"): 500})
        body = _traced_body(uid)

        text, _ = await (await _handler(body, uid)).call(
            tag="tool_use", instructions="i", context="c", model="fancy"
        )

        assert text == "ok"
        assert upstream.sent == [("a", "fancy"), ("b", "fancy")]

    async def test_when_every_attempt_fails_it_still_resolves_to_null(self, admin_client, httpx_mock):
        client, _, _ = admin_client
        uid = await _me(client)
        await _make_endpoint(client, "Psg A", "a.test", role_tag="tool_use", default_model="a-default")
        upstream = _Upstream(httpx_mock, "a", failing={("a", "fancy"): 500, ("a", "a-default"): 503})
        body = _traced_body(uid)

        text, error = await (await _handler(body, uid)).call(
            tag="tool_use", instructions="i", context="c", model="fancy"
        )

        assert (text, error) == (None, "chain_failed")
        assert upstream.sent == [("a", "fancy"), ("a", "a-default")]
        assert len(body["_gitv_metrics"]["rows_llm"]) == 2
        assert "passenger_error_1" in _stage_names(body)
        assert "_gitv_pending_notices" not in body


# ============================================================================
# A tool round
# ============================================================================


def _tool(user_id: str) -> Cantrip:
    """A driver-callable cantrip the loop offers but never runs, built in
    Python rather than through a session: the column defaults a flush would
    apply are applied here, because the map path reads more of a cantrip than
    the tool loop does."""
    tool = Cantrip(
        user_id=user_id, name="dice", code="// never run", run_driver_callable=True, is_active=True,
    )
    for column in Cantrip.__table__.columns:
        if getattr(tool, column.key, None) is None and column.default is not None:
            default = column.default
            try:
                setattr(tool, column.key, default.arg(None) if default.is_callable else default.arg)
            except TypeError:
                pass
    return tool


class TestAToolRound:
    """A model using tools forwards once per round, and a round is a main-path
    call like the one before it. Those rounds went straight to the primary
    endpoint, so a failure there ended the request whatever the endpoint was
    set to do."""

    async def _request(
        self, admin_client, monkeypatch, httpx_mock, failing: dict[tuple[str, str], int]
    ) -> tuple[str, dict, _Upstream]:
        """A driver-callable request, its tool, and an upstream that fails as `failing` says."""
        client, _, _ = admin_client
        uid = await _me(client)
        endpoint = await _endpoint(client, "Main", "main", default_model="test-model")
        async with TestSessionLocal() as db:
            row = (await db.execute(select(Endpoint).where(Endpoint.id == endpoint["id"]))).scalar_one()
            chain = await _chain(db, row, uid)

        async def tools(*args: Any, **kwargs: Any) -> list[Cantrip]:
            return [_tool(uid)]

        monkeypatch.setattr("app.services.cantrip._load_active_cantrips", tools)
        body_json = {
            "model": "fancy-model", "_gitv_client_model": "fancy-model",
            "messages": [{"role": "user", "content": "roll"}],
            "_gitv_driver_callable": True, "_gitv_driver_callable_turns": 1,
            "_gitv_failover_chain": chain,
        }
        return uid, body_json, _Upstream(httpx_mock, "main", failing=failing)

    async def _loop(
        self, admin_client, monkeypatch, httpx_mock, failing: dict[tuple[str, str], int]
    ) -> tuple[tuple[dict, int] | None, _Upstream, dict]:
        from app.services.proxy import _run_driver_callable_loop

        uid, body_json, upstream = await self._request(admin_client, monkeypatch, httpx_mock, failing)
        result = await _run_driver_callable_loop(
            body_json, "POST", f"http://main.test{PATH}", {}, httpx.Timeout(30), uid, {}, path=PATH,
        )
        return result, upstream, body_json

    async def _through_the_exit(self, admin_client, monkeypatch, httpx_mock, failing) -> tuple[Any, _Upstream]:
        """The same request, returned through the exit the proxy answers from."""
        from app.services.proxy import _forward_non_streaming_verified

        uid, body_json, upstream = await self._request(admin_client, monkeypatch, httpx_mock, failing)
        body_json.update({
            "_gitv_chat_id": "chat-tools",
            "_gitv_messages_for_hash": [{"role": "user", "content": "roll"}],
        })
        sent = json.dumps({"model": "fancy-model", "messages": [{"role": "user", "content": "roll"}]}).encode()
        response = await _forward_non_streaming_verified(
            "POST", f"http://main.test{PATH}", {}, sent, body_json, httpx.Timeout(30), uid, {}, path=PATH,
        )
        return response, upstream

    async def test_a_round_that_fails_gets_the_endpoint_s_attempts(self, admin_client, monkeypatch, httpx_mock):
        result, upstream, body_json = await self._loop(
            admin_client, monkeypatch, httpx_mock, {("main", "fancy-model"): 500}
        )

        assert upstream.sent == [("main", "fancy-model"), ("main", "test-model")]
        assert result is not None and result[1] == 200
        assert result[0]["choices"][0]["message"]["content"] == "ok"
        assert body_json["_gitv_pending_notices"] == [
            "[OOC: GitV: model 'fancy-model' failed on endpoint 'Main' (HTTP 500: down (500)); "
            "fell back to default model 'test-model' for the main reply]"
        ]

    async def test_when_every_attempt_fails_the_failure_is_left_on_the_request_s_own_body(
        self, admin_client, monkeypatch, httpx_mock
    ):
        """The loop forwards a copy of the body; the proxy reads the original
        when it turns the failure into the reply."""
        result, upstream, body_json = await self._loop(
            admin_client, monkeypatch, httpx_mock, {("main", "fancy-model"): 500, ("main", "test-model"): 503}
        )

        assert upstream.sent == [("main", "fancy-model"), ("main", "test-model")]
        assert result is not None and result[1] == 503
        assert body_json["_gitv_upstream_failure"]["section"] == "the main reply"
        assert len(body_json["_gitv_upstream_failure"]["failed"]) == 2

    async def test_through_the_exit_the_failure_is_the_reply_and_the_chat_keeps_its_place(
        self, admin_client, monkeypatch, httpx_mock
    ):
        """The loop leaves the failure on the body. The exit that answers a
        driver-callable request is the one that turns it into the reply."""
        response, upstream = await self._through_the_exit(
            admin_client, monkeypatch, httpx_mock, {("main", "fancy-model"): 500, ("main", "test-model"): 503}
        )

        assert upstream.sent == [("main", "fancy-model"), ("main", "test-model")]
        assert response.status_code == 200
        assert json.loads(response.body)["choices"][0]["message"]["content"].startswith(
            "[OOC: GitV: The main reply failed: "
        )
        assert [chat for _, chat in await _anchors()] == ["chat-tools"]


def test_the_same_fallback_is_announced_once():
    """A tool loop forwards once per round and can reach the same fallback in
    each; the player is told once."""
    from app.services.upstream import _note_fallback

    body: dict[str, Any] = {}
    notice = "model 'x' failed on endpoint 'A' (HTTP 500: down); fell back to default model 'd' for the main reply"
    _note_fallback(body, notice)
    _note_fallback(body, notice)

    assert body["_gitv_pending_notices"] == [f"[OOC: GitV: {notice}]"]


# ============================================================================
# What a retry carries
# ============================================================================


class _Transport:
    """Stands in for the upstream under the chain function: fails the first
    attempt, answers the rest, and remembers every body."""

    def __init__(self) -> None:
        self.bodies: list[dict] = []

    async def __call__(self, method, url, headers, body, timeout, provider="", base_url="", api_key="", configured=None):
        self.bodies.append(json.loads(body))
        if len(self.bodies) == 1:
            return {"error": {"message": "upstream fail"}}, 502
        return {"choices": [{"message": {"role": "assistant", "content": "ok"}}]}, 200


@pytest.mark.asyncio
class TestWhatARetryCarries:
    async def _run(self, monkeypatch, body_json: dict, sent: dict) -> list[dict]:
        transport = _Transport()
        monkeypatch.setattr("app.services.proxy._do_forward", transport)
        candidate = _candidate("A", "d")
        await _forward(body_json, [candidate], json.dumps(sent).encode())
        return transport.bodies

    async def test_a_retry_carries_the_body_that_was_sent(self, monkeypatch):
        """A verification retry and a tool round send more than body_json's
        messages. A retry built on body_json would drop the correction the
        retry exists to deliver."""
        body_json = {"model": "fancy", "_gitv_client_model": "fancy", "messages": [{"role": "user", "content": "hi"}]}
        sent = {
            "model": "fancy", "stream": False,
            "messages": [
                {"role": "user", "content": "hi"},
                {"role": "system", "content": "CORRECTION: fix the ending"},
            ],
        }

        bodies = await self._run(monkeypatch, body_json, sent)

        assert [b["model"] for b in bodies] == ["fancy", "d"]
        assert bodies[1]["messages"][-1]["content"] == "CORRECTION: fix the ending"
        assert bodies[1]["stream"] is False
        assert len(bodies[1]["messages"]) == 2

    async def test_the_first_attempt_is_forwarded_byte_for_byte(self, monkeypatch):
        body_json = {"model": "fancy", "_gitv_client_model": "fancy", "messages": [{"role": "user", "content": "hi"}]}
        sent = {"model": "fancy", "stream": False, "messages": [{"role": "user", "content": "hi"}]}

        bodies = await self._run(monkeypatch, body_json, sent)

        assert bodies[0] == sent


async def _forward(body_json: dict, chain: list, body_bytes: bytes) -> None:
    from app.services.upstream import forward_llm_chain

    await forward_llm_chain(body_json, chain, body_bytes=body_bytes)


# ============================================================================
# The Debug timeline (rule 16) and the failure reply
# ============================================================================


@pytest.mark.asyncio
class TestTheDebugTimeline:
    async def _run(self, monkeypatch, body_json: dict, failing_twice: bool) -> tuple[dict, int]:
        from app.services.upstream import failure_reply, forward_llm_chain

        calls: list[tuple] = []

        async def transport(method, url, headers, body, timeout, provider="", base_url="", api_key="", configured=None):
            calls.append(json.loads(body))
            if len(calls) == 1 or failing_twice:
                return {"error": {"message": "upstream fail"}}, 502
            return {"choices": [{"message": {"role": "assistant", "content": "ok"}}]}, 200

        monkeypatch.setattr("app.services.proxy._do_forward", transport)
        sent = json.dumps({k: v for k, v in body_json.items() if not k.startswith("_gitv")}).encode()
        response, status = await forward_llm_chain(body_json, [_candidate("A", "d")], body_bytes=sent)
        return failure_reply(response, status, body_json)

    async def test_a_fallback_is_on_the_timeline(self, monkeypatch):
        body = _traced_body("u")

        await self._run(monkeypatch, body, failing_twice=False)

        assert "endpoint_fallback" in _stage_names(body)

    async def test_a_failure_reply_is_on_the_timeline(self, monkeypatch):
        body = _traced_body("u")

        response, status = await self._run(monkeypatch, body, failing_twice=True)

        assert "upstream_failure" in _stage_names(body)
        assert status == 200
        assert response["choices"][0]["message"]["content"].startswith("[OOC: GitV: The main reply failed: ")
        assert response["object"] == "chat.completion"
        assert response["choices"][0]["finish_reason"] == "stop"
        assert response["usage"] == {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}
        assert "_gitv_upstream_failure" not in body

    @pytest.mark.parametrize("status", [200, 503])
    def test_anything_that_is_not_such_a_failure_passes_through(self, status):
        from app.services.upstream import failure_reply

        response = {"error": {"message": "No endpoint configured for this request"}}

        assert failure_reply(response, status, {"messages": []}) == (response, status)


# ============================================================================
# The reply's place in the conversation
# ============================================================================


class TestTheAnchorOfAFailedRequest:
    """`_failure_as_reply`: the failure becomes the reply, and the failed
    request keeps its place in its conversation."""

    @staticmethod
    def _body(uid: str) -> dict:
        body = _traced_body(uid)
        body["_gitv_chat_id"] = "chat-1"
        body["_gitv_messages_for_hash"] = [{"role": "user", "content": "Hello"}]
        body["_gitv_upstream_failure"] = {
            "section": "the main reply",
            "failed": [{"endpoint": "A", "model": "m", "error": "HTTP 500"}],
        }
        return body

    async def test_the_anchor_is_recorded_and_named_on_the_timeline(self):
        from app.services.conversation import compute_hash
        from app.services.proxy import _failure_as_reply

        body = self._body("u")

        response, status = await _failure_as_reply({"error": {"message": "All endpoints failed"}}, 503, body, "u")

        assert status == 200
        assert response["choices"][0]["message"]["content"] == (
            "[OOC: GitV: The main reply failed: model 'm' failed on endpoint 'A' (HTTP 500)]"
        )
        assert _stage_names(body)[-2:] == ["upstream_failure", "conversation_anchor"]
        assert await _anchors() == [(compute_hash([{"role": "user", "content": "Hello"}]), "chat-1")]

    async def test_a_request_outside_any_chat_records_nothing(self):
        from app.services.proxy import _failure_as_reply

        body = self._body("u")
        body.pop("_gitv_chat_id")

        response, status = await _failure_as_reply({"error": {}}, 503, body, "u")

        assert status == 200
        assert "conversation_anchor" not in _stage_names(body)
        assert await _anchors() == []

    async def test_an_unauthenticated_request_records_nothing(self):
        from app.services.proxy import _failure_as_reply

        response, status = await _failure_as_reply({"error": {}}, 503, self._body("u"), None)

        assert status == 200
        assert await _anchors() == []

    async def test_a_reply_that_succeeded_is_left_to_the_response_stages(self):
        """They already record its anchor. A judge that ran out of attempts
        leaves the flag on a reply that is still returned, so the status, not
        the flag, decides."""
        from app.services.proxy import _failure_as_reply

        body = self._body("u")
        response = {"choices": [{"message": {"role": "assistant", "content": "ok"}}]}

        assert await _failure_as_reply(response, 200, body, "u") == (response, 200)

        assert await _anchors() == []
        assert "conversation_anchor" not in _stage_names(body)

    async def test_an_error_that_is_not_a_chain_s_is_left_alone(self):
        from app.services.proxy import _failure_as_reply

        body = self._body("u")
        body.pop("_gitv_upstream_failure")
        response = {"error": {"message": "No endpoint configured for this request"}}

        assert await _failure_as_reply(response, 503, body, "u") == (response, 503)

        assert await _anchors() == []
        assert "conversation_anchor" not in _stage_names(body)


# ============================================================================
# Upgrade path (rule 10): the columns on an install that predates them
# ============================================================================


@pytest.mark.asyncio
class TestOnUpgradedDatabase:
    """`create_all` never alters a table. `endpoints` predates the migration
    system, so an install at 0.54.0 has it without the three columns; this
    builds that table, lets the migrations bring it forward, then runs the
    query routing runs on every request."""

    NEW_COLUMNS = (
        r"\n\s*retry_with_default_model [^\n]*",
        r"\n\s*failover_endpoint_id [^\n]*",
        r"\n\s*failover_model [^\n]*",
    )

    @staticmethod
    async def _old_schema_engine():
        from app.models import Base

        engine = create_async_engine("sqlite+aiosqlite://", echo=False)
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
            ddl = (await conn.execute(text("SELECT sql FROM sqlite_master WHERE name = 'endpoints';"))).scalar_one()
            for pattern in TestOnUpgradedDatabase.NEW_COLUMNS:
                ddl, removed = re.subn(pattern, "", ddl)
                assert removed == 1, pattern
            await conn.execute(text("DROP TABLE endpoints;"))
            await conn.execute(text(ddl))
        return engine

    @staticmethod
    async def _columns(engine) -> set[str]:
        async with engine.connect() as conn:
            return {row[1] for row in (await conn.execute(text("PRAGMA table_info(endpoints);"))).fetchall()}

    async def test_the_old_table_really_lacks_the_columns(self):
        engine = await self._old_schema_engine()
        try:
            columns = await self._columns(engine)
            assert not {"retry_with_default_model", "failover_endpoint_id", "failover_model"} & columns
            # The failure an upgrade would have seen on every request.
            async with async_sessionmaker(engine)() as db:
                with pytest.raises(OperationalError, match="no such column: endpoints.retry_with_default_model"):
                    await db.execute(select(Endpoint))
        finally:
            await engine.dispose()

    async def test_after_the_migrations_routing_reads_the_columns(self):
        from app.services.migrations import run_migrations

        engine = await self._old_schema_engine()
        try:
            async with engine.begin() as conn:
                await conn.execute(text(
                    "INSERT INTO endpoints (id, user_id, name, base_url, api_key, api_base_path, provider, "
                    "default_model, bypass_method, enabled, role_tag, priority, custom_tag, parameters_json, "
                    "context_window, created_at) VALUES ('ep-old', 'u-old', 'old', 'http://old', '', '', '', "
                    "'old-default', 'none', 1, 'default', 1, '', '[]', 0, '2026-01-01 00:00:00');"
                ))
            await run_migrations(engine)
            assert {"retry_with_default_model", "failover_endpoint_id", "failover_model"} <= await self._columns(engine)

            factory = async_sessionmaker(engine, expire_on_commit=False)
            async with factory() as db:
                old = (await db.execute(select(Endpoint).where(Endpoint.id == "ep-old"))).scalar_one()
                # The row keeps what it had, and gains the defaults: the retry
                # on, the failover endpoint blank.
                assert old.retry_with_default_model is True
                assert old.failover_endpoint_id is None
                assert old.failover_model == ""
                chain = await _chain(db, old, "u-old")

            assert [c.endpoint_name for c in chain] == ["old"]
            assert [(a.model, a.default_retry) for a in attempts_for(chain, "fancy")] == [
                ("fancy", False), ("old-default", True),
            ]
        finally:
            await engine.dispose()

    async def test_a_second_startup_changes_nothing(self):
        from app.services.migrations import run_migrations

        engine = await self._old_schema_engine()
        try:
            await run_migrations(engine)
            before = await self._columns(engine)
            await run_migrations(engine)
            assert await self._columns(engine) == before
        finally:
            await engine.dispose()
