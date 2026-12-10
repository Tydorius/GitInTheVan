"""0.54.0: a context window on each endpoint, and on each curated model.

Until now the injection budget was sized by a list of model-name fragments and
otherwise by 8,192 tokens, silently. No llama-swap model name is on that list,
so a local model got about 819 tokens for all of its lore.

The order is fixed (`decisions.md`, 2026-11-30): the user's override, then the
curated model's window, then the endpoint's, then the model's name, then 8,192
with a warning that is no longer silent.
"""

from __future__ import annotations

import json
import logging
import re
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import OperationalError
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from starlette.requests import Request

from app.models.api_key import ApiKey
from app.models.endpoint import Endpoint, EndpointModel
from app.models.user import User
from app.models.user_settings import UserSettings
from app.routers.endpoints import MAX_CONTEXT_WINDOW
from app.services.auth import hash_api_key
from app.services.budget import (
    DEFAULT_CONTEXT_WINDOW,
    context_window_and_source,
    estimate_context_window,
    window_from_name,
)
from app.services.proxy import _forward_request_impl
from app.services.routing import resolve_routing
from tests.conftest import TestSessionLocal

LOCAL_URL = "http://127.0.0.1:9099"
# Not a fragment the name list knows, on purpose.
LOCAL_MODEL = "glm-steam"


class TestLookupPrecedence:
    """Every source has its own number, so a test cannot pass through the wrong rule."""

    ENDPOINT = 64000
    MODEL = 96000
    OVERRIDE = 111000

    def test_the_users_override_outranks_the_endpoint_and_the_model(self):
        found = context_window_and_source({"model": LOCAL_MODEL}, self.OVERRIDE, self.ENDPOINT, {LOCAL_MODEL: self.MODEL})
        assert found == (self.OVERRIDE, "override")

    def test_the_curated_models_window_outranks_the_endpoint(self):
        found = context_window_and_source({"model": LOCAL_MODEL}, 0, self.ENDPOINT, {LOCAL_MODEL: self.MODEL})
        assert found == (self.MODEL, "model")

    def test_the_curated_model_is_matched_by_its_exact_name(self):
        """The rule the per-model parameters already use: a near miss contributes nothing."""
        windows = {LOCAL_MODEL.upper(): self.MODEL, f"{LOCAL_MODEL}-32b": self.MODEL, "": self.MODEL}
        assert context_window_and_source({"model": LOCAL_MODEL}, 0, self.ENDPOINT, windows) == (self.ENDPOINT, "endpoint")
        assert context_window_and_source({"model": "deckard"}, 0, 0, windows) == (DEFAULT_CONTEXT_WINDOW, "fallback")

    def test_the_endpoint_outranks_the_models_name(self):
        assert context_window_and_source({"model": "gpt-4o"}, 0, self.ENDPOINT) == (self.ENDPOINT, "endpoint")

    def test_a_recognised_name_still_counts_when_nothing_is_set(self):
        assert context_window_and_source({"model": "gpt-4o"}, 0) == (128000, "name")
        assert window_from_name("claude-sonnet-4") == 200000
        assert window_from_name(LOCAL_MODEL) is None

    def test_an_unknown_model_falls_back_to_the_default_and_says_so(self):
        assert context_window_and_source({"model": LOCAL_MODEL}, 0) == (DEFAULT_CONTEXT_WINDOW, "fallback")
        assert DEFAULT_CONTEXT_WINDOW == 8192

    def test_the_window_follows_the_model_that_will_be_sent(self):
        """The caller names the model when it differs from the body's; the body is not rewritten."""
        windows = {"deckard": 32000, LOCAL_MODEL: self.MODEL}
        body = {"model": LOCAL_MODEL}

        assert context_window_and_source(body, 0, self.ENDPOINT, windows, model="deckard") == (32000, "model")
        assert context_window_and_source(body, 0, self.ENDPOINT, windows, model="") == (self.ENDPOINT, "endpoint")
        assert context_window_and_source(body, 0, 0, windows, model="") == (DEFAULT_CONTEXT_WINDOW, "fallback")
        assert body == {"model": LOCAL_MODEL}

    def test_the_number_alone_is_still_available_and_unchanged_for_older_callers(self):
        assert estimate_context_window({"model": "gpt-4o"}, 0) == 128000
        assert estimate_context_window({"model": LOCAL_MODEL}, 0) == 8192
        assert estimate_context_window({"model": LOCAL_MODEL}, 5000) == 5000


def _request(body: dict[str, Any], token: str) -> Request:
    raw = json.dumps(body).encode()

    async def receive() -> dict[str, Any]:
        return {"type": "http.request", "body": raw, "more_body": False}

    return Request(
        {
            "type": "http",
            "method": "POST",
            "path": "/v1/chat/completions",
            "query_string": b"",
            "headers": [(b"content-type", b"application/json"), (b"authorization", f"Bearer {token}".encode())],
        },
        receive,
    )


async def _set_settings(user_id: str, **values) -> None:
    async with TestSessionLocal() as db:
        settings = (await db.execute(select(UserSettings).where(UserSettings.user_id == user_id))).scalar_one_or_none()
        if settings is None:
            settings = UserSettings(user_id=user_id)
            db.add(settings)
        for name, value in values.items():
            setattr(settings, name, value)
        await db.commit()


async def _local_endpoint(
    client, *, window: int | None = None, models: list[dict] | None = None, default_model: str | None = None
) -> tuple[str, str]:
    """An endpoint on a local URL, and a proxy key bound to it. Returns (endpoint id, key)."""
    payload: dict[str, Any] = {"name": "llama-swap", "base_url": LOCAL_URL, "api_key": "sk-local"}
    if window is not None:
        payload["context_window"] = window
    if models is not None:
        payload["models"] = models
    if default_model is not None:
        payload["default_model"] = default_model
    resp = await client.post("/api/endpoints", json=payload)
    assert resp.status_code == 201, resp.text
    ep_id = resp.json()["id"]
    key = await client.post("/api/api-keys", json={"label": "test", "endpoint_id": ep_id})
    assert key.status_code == 201, key.text
    return ep_id, key.json()["api_key"]


@pytest.mark.asyncio
class TestRoutingCarriesTheWindows:
    async def test_the_chain_entry_carries_the_endpoint_s_window_and_its_models(self, admin_client):
        client, _, _ = admin_client
        ep_id, key = await _local_endpoint(
            client, window=65536, models=[{"name": LOCAL_MODEL, "context_window": 131072}, {"name": "deckard"}]
        )

        async with TestSessionLocal() as db:
            result = await resolve_routing(key, db)

        primary = result.failover_chain[0]
        assert primary.endpoint_id == ep_id
        assert primary.context_window == 65536
        assert primary.window_for_model(LOCAL_MODEL) == 131072
        assert primary.window_for_model("deckard") == 0

    async def test_a_hand_built_candidate_has_no_window_and_a_transient_endpoint_reads_as_zero(self):
        """Older callers build candidates by hand; the column default applies at flush, not on access."""
        from app.services.routing import FailoverEndpoint, _endpoint_to_candidate

        bare = FailoverEndpoint(base_url="http://x", endpoint_name="X")
        assert (bare.context_window, bare.window_for_model(LOCAL_MODEL)) == (0, 0)

        transient = Endpoint(name="x", base_url="http://x", api_key="", user_id="u")
        assert transient.context_window is None
        candidate = _endpoint_to_candidate(transient)
        assert (candidate.context_window, candidate.model_context_windows) == (0, {})


@pytest.mark.asyncio
class TestProxyBudget:
    """A request through the real entry point: real rows, real routing, real budget.

    Only the two boundaries are stubbed -- the upstream call and the response
    tail -- so the wiring from the endpoint row to the budget is what runs.
    """

    async def _budget_stage(
        self, admin_client, monkeypatch, model: str, *, window: int | None = None, models=None, default_model: str | None = None
    ):
        client, _, _ = admin_client
        uid = (await client.get("/api/auth/me")).json()["id"]
        await _set_settings(uid, debug_mode=True)
        _, key = await _local_endpoint(client, window=window, models=models, default_model=default_model)
        stages: list[dict[str, Any]] = []

        async def fake_do_forward(method, url, headers, body, timeout, provider="", base_url="", api_key="", configured=None):
            return {"id": "chatcmpl-cw", "choices": [{"index": 0, "message": {"role": "assistant", "content": "ok"}}]}, 200

        async def fake_finalize(response_data, status_code, body_json, *args, **kwargs):
            stages.extend(body_json.get("_gitv_debug", {}).get("stages", []))
            return response_data

        monkeypatch.setattr("app.services.proxy._do_forward", fake_do_forward)
        monkeypatch.setattr("app.services.proxy.finalize_response", fake_finalize)
        body = {"model": model, "messages": [{"role": "user", "content": "hi"}], "stream": False}
        await _forward_request_impl(_request(body, key))

        budget = [stage for stage in stages if stage["name"] == "budget_preparation"]
        assert len(budget) == 1, [stage["name"] for stage in stages]
        return budget[0]

    async def test_the_endpoint_s_window_sizes_the_budget(self, admin_client, monkeypatch):
        stage = await self._budget_stage(admin_client, monkeypatch, LOCAL_MODEL, window=65536)

        budget = stage["metadata"]["budget"]
        assert (budget["context_window"], budget["window_source"]) == (65536, "endpoint")
        assert budget["injection_budget"] == 6553
        assert "window_warning" not in budget
        assert stage["detail"] == "Context budget allocated"

    async def test_a_model_s_own_window_beats_its_endpoint_s(self, admin_client, monkeypatch):
        stage = await self._budget_stage(admin_client, monkeypatch, LOCAL_MODEL, window=65536,
                                         models=[{"name": LOCAL_MODEL, "context_window": 131072}])
        budget = stage["metadata"]["budget"]
        assert (budget["context_window"], budget["window_source"]) == (131072, "model")

    async def test_nothing_set_leaves_the_old_numbers_for_a_recognised_name(self, admin_client, monkeypatch):
        stage = await self._budget_stage(admin_client, monkeypatch, "gpt-4o")
        budget = stage["metadata"]["budget"]
        assert (budget["context_window"], budget["window_source"]) == (128000, "name")
        assert "window_warning" not in budget

    async def test_an_unknown_model_with_nothing_set_is_the_default_with_a_visible_warning(
        self, admin_client, monkeypatch, caplog
    ):
        with caplog.at_level(logging.WARNING, logger="app.services.budget"):
            stage = await self._budget_stage(admin_client, monkeypatch, LOCAL_MODEL)

        budget = stage["metadata"]["budget"]
        assert (budget["context_window"], budget["window_source"]) == (8192, "fallback")
        assert budget["injection_budget"] == 819
        warning = budget["window_warning"]
        assert LOCAL_MODEL in warning and "endpoint 'llama-swap'" in warning and "8192" in warning
        assert stage["detail"] == f"Context budget allocated -- {warning}"
        assert warning in caplog.text

    async def test_the_users_override_still_wins_on_the_hot_path(self, admin_client, monkeypatch):
        client, _, _ = admin_client
        await _set_settings((await client.get("/api/auth/me")).json()["id"], context_window_override=7000)
        stage = await self._budget_stage(admin_client, monkeypatch, LOCAL_MODEL, window=65536)
        assert (stage["metadata"]["budget"]["context_window"], stage["metadata"]["budget"]["window_source"]) == (7000, "override")

    async def test_the_model_the_request_named_is_sent_and_sizes_the_window(
        self, admin_client, monkeypatch, httpx_mock
    ):
        """An endpoint's Default Model is a fallback. A request that names a
        128K model is sent to that model on an endpoint whose Default Model is
        a 32K one, and is budgeted for 128K; a request that names none gets
        the Default Model and its 32K. The upstream call runs here against a
        mocked transport, so the model on the wire is asserted, not assumed."""
        client, _, _ = admin_client
        uid = (await client.get("/api/auth/me")).json()["id"]
        await _set_settings(uid, debug_mode=True)
        _, key = await _local_endpoint(
            client, window=65536, default_model="deckard",
            models=[{"name": "deckard", "context_window": 32000}, {"name": LOCAL_MODEL, "context_window": 131072}],
        )
        stages: list[dict[str, Any]] = []

        async def fake_finalize(response_data, status_code, body_json, *args, **kwargs):
            stages.extend(body_json.get("_gitv_debug", {}).get("stages", []))
            return response_data

        monkeypatch.setattr("app.services.proxy.finalize_response", fake_finalize)
        for _ in range(2):
            httpx_mock.add_response(
                url=f"{LOCAL_URL}/v1/chat/completions",
                json={"id": "chatcmpl-cw", "choices": [{"index": 0, "message": {"role": "assistant", "content": "ok"}}]},
            )

        async def sent_model_and_budget(body: dict[str, Any]) -> tuple[str, dict[str, Any]]:
            stages.clear()
            await _forward_request_impl(_request({**body, "messages": [{"role": "user", "content": "hi"}], "stream": False}, key))
            sent = json.loads(httpx_mock.get_requests()[-1].content)
            budget = next(stage for stage in stages if stage["name"] == "budget_preparation")["metadata"]["budget"]
            return sent["model"], budget

        sent_model, budget = await sent_model_and_budget({"model": LOCAL_MODEL})
        assert sent_model == LOCAL_MODEL
        assert (budget["context_window"], budget["window_source"]) == (131072, "model")
        assert "window_warning" not in budget

        sent_model, budget = await sent_model_and_budget({})
        assert sent_model == "deckard"
        assert (budget["context_window"], budget["window_source"]) == (32000, "model")

    async def test_the_fallback_warning_names_the_model_that_will_be_sent(self, admin_client, monkeypatch, caplog):
        """The warning says which model to give a window; that is the one sent."""
        with caplog.at_level(logging.WARNING, logger="app.services.budget"):
            stage = await self._budget_stage(admin_client, monkeypatch, LOCAL_MODEL, default_model="deckard")

        budget = stage["metadata"]["budget"]
        assert (budget["context_window"], budget["window_source"]) == (8192, "fallback")
        assert f"'{LOCAL_MODEL}'" in budget["window_warning"]
        assert "deckard" not in budget["window_warning"]

    async def test_the_fallback_warning_names_the_default_model_when_the_request_names_none(
        self, admin_client, monkeypatch, caplog
    ):
        with caplog.at_level(logging.WARNING, logger="app.services.budget"):
            stage = await self._budget_stage(admin_client, monkeypatch, "", default_model="deckard")

        budget = stage["metadata"]["budget"]
        assert (budget["context_window"], budget["window_source"]) == (8192, "fallback")
        assert "'deckard'" in budget["window_warning"]
        assert LOCAL_MODEL not in budget["window_warning"]


@pytest.mark.asyncio
class TestEndpointApi:
    async def test_the_window_round_trips_on_the_endpoint_and_on_each_model(self, admin_client):
        client, _, _ = admin_client
        created = await client.post("/api/endpoints", json={
            "name": "llama-swap", "base_url": LOCAL_URL, "api_key": "sk-local", "context_window": 65536,
            "models": [{"name": LOCAL_MODEL, "context_window": 131072}, {"name": "deckard"}],
        })
        assert created.status_code == 201, created.text
        assert created.json()["context_window"] == 65536
        assert [m["context_window"] for m in created.json()["models"]] == [131072, 0]

        listed = (await client.get("/api/endpoints")).json()["endpoints"]
        assert [ep["context_window"] for ep in listed] == [65536]
        assert [m["context_window"] for m in listed[0]["models"]] == [131072, 0]

    async def test_no_window_is_zero_so_an_older_client_changes_nothing(self, admin_client):
        client, _, _ = admin_client
        created = await client.post("/api/endpoints", json={
            "name": "llama-swap", "base_url": LOCAL_URL, "api_key": "sk-local", "models": [{"name": "deckard"}],
        })
        assert created.status_code == 201, created.text
        assert created.json()["context_window"] == 0
        assert created.json()["models"][0]["context_window"] == 0

    async def test_update_sets_and_clears_the_window_and_leaves_it_alone_when_omitted(self, admin_client):
        client, _, _ = admin_client
        ep_id = (await client.post("/api/endpoints", json={"name": "e", "base_url": LOCAL_URL, "api_key": "k"})).json()["id"]

        assert (await client.put(f"/api/endpoints/{ep_id}", json={"context_window": 32000})).json()["context_window"] == 32000
        # An older client that never sends the field must not clear what the user set.
        assert (await client.put(f"/api/endpoints/{ep_id}", json={"name": "renamed"})).json()["context_window"] == 32000
        assert (await client.put(f"/api/endpoints/{ep_id}", json={"context_window": 0})).json()["context_window"] == 0

    async def test_the_model_list_is_replaced_as_a_whole_with_its_windows(self, admin_client):
        client, _, _ = admin_client
        ep_id = (await client.post("/api/endpoints", json={
            "name": "e", "base_url": LOCAL_URL, "api_key": "k", "models": [{"name": "a", "context_window": 1000}],
        })).json()["id"]

        replaced = await client.put(f"/api/endpoints/{ep_id}", json={"models": [{"name": "b", "context_window": 2000}, {"name": "c"}]})
        assert [(m["name"], m["context_window"]) for m in replaced.json()["models"]] == [("b", 2000), ("c", 0)]

    async def test_duplicate_carries_both_windows(self, admin_client):
        client, _, _ = admin_client
        ep_id = (await client.post("/api/endpoints", json={
            "name": "e", "base_url": LOCAL_URL, "api_key": "k", "context_window": 65536,
            "models": [{"name": LOCAL_MODEL, "context_window": 131072}],
        })).json()["id"]

        copy = await client.post(f"/api/endpoints/{ep_id}/duplicate")
        assert copy.status_code == 201, copy.text
        assert copy.json()["context_window"] == 65536
        assert [(m["name"], m["context_window"]) for m in copy.json()["models"]] == [(LOCAL_MODEL, 131072)]

    @pytest.mark.parametrize("payload", [
        {"context_window": -1},
        {"context_window": MAX_CONTEXT_WINDOW + 1},
        {"models": [{"name": "m", "context_window": -5}]},
    ], ids=["negative", "above the ceiling", "negative on a model"])
    async def test_a_window_out_of_range_is_refused_and_nothing_is_created(self, admin_client, payload):
        client, _, _ = admin_client
        resp = await client.post("/api/endpoints", json={"name": "e", "base_url": LOCAL_URL, "api_key": "k", **payload})
        assert resp.status_code == 422, resp.text
        assert (await client.get("/api/endpoints")).json()["endpoints"] == []


@pytest.mark.asyncio
class TestContextWindowOnUpgradedDatabase:
    """The 0.18.0 lesson: a column that exists on a fresh install and on no upgrade.

    `create_all` never alters a table, so this build the two tables as an
    install at 0.53.2 has them, then lets the migrations bring them forward,
    then runs the query the proxy hot path runs.
    """

    @staticmethod
    async def _old_schema_engine():
        from app.models import Base
        from app.services.migrations import MIGRATIONS, _resolve_sql

        engine = create_async_engine("sqlite+aiosqlite://", echo=False)
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
            # `endpoint_models` was created by migration 048: its DDL as it shipped.
            await conn.execute(text("DROP TABLE endpoint_models;"))
            for statement in (s.strip() for s in _resolve_sql(dict(MIGRATIONS)["048_create_endpoint_models"], "sqlite").split(";")):
                if statement:
                    await conn.execute(text(statement))
            # `endpoints` predates the migration system and was only ever built by
            # create_all: that definition, with the new column taken back out.
            ddl = (await conn.execute(text("SELECT sql FROM sqlite_master WHERE name = 'endpoints';"))).scalar_one()
            old_ddl, removed = re.subn(r"\n\s*context_window INTEGER DEFAULT '0' NOT NULL,", "", ddl)
            assert removed == 1, old_ddl
            await conn.execute(text("DROP TABLE endpoints;"))
            await conn.execute(text(old_ddl))
        return engine

    @staticmethod
    async def _columns(engine, table: str) -> set[str]:
        async with engine.connect() as conn:
            return {row[1] for row in (await conn.execute(text(f"PRAGMA table_info({table});"))).fetchall()}

    async def test_the_old_tables_really_lack_the_column(self):
        engine = await self._old_schema_engine()
        try:
            assert "context_window" not in await self._columns(engine, "endpoints")
            assert "context_window" not in await self._columns(engine, "endpoint_models")
            # The failure an upgrade would have seen on every request.
            async with async_sessionmaker(engine)() as db:
                with pytest.raises(OperationalError, match="no such column: endpoints.context_window"):
                    await db.execute(select(Endpoint))
        finally:
            await engine.dispose()

    async def test_after_the_migrations_the_routing_query_reads_both_windows(self):
        from app.services.migrations import run_migrations

        engine = await self._old_schema_engine()
        try:
            # A row that predates the migration keeps today's behaviour: no window.
            async with engine.begin() as conn:
                await conn.execute(text(
                    "INSERT INTO endpoints (id, user_id, name, base_url, api_key, api_base_path, provider, "
                    "default_model, bypass_method, enabled, role_tag, priority, custom_tag, parameters_json, created_at) "
                    "VALUES ('ep-old', 'u-old', 'old', 'http://old', '', '', '', '', 'none', 1, 'default', 1, '', '[]', "
                    "'2026-01-01 00:00:00');"
                ))
            await run_migrations(engine)
            assert "context_window" in await self._columns(engine, "endpoints")
            assert "context_window" in await self._columns(engine, "endpoint_models")

            factory = async_sessionmaker(engine, expire_on_commit=False)
            async with factory() as db:
                old = (await db.execute(select(Endpoint).where(Endpoint.id == "ep-old"))).scalar_one()
                assert old.context_window == 0

                user = User(username="upgraded", password_hash="x", gitv_api_key="gitv_upgraded_user")
                db.add(user)
                await db.flush()
                endpoint = Endpoint(
                    user_id=user.id, name="llama-swap", base_url=LOCAL_URL, api_key="sk-local", context_window=65536,
                    models=[EndpointModel(name=LOCAL_MODEL, context_window=131072)],
                )
                db.add(endpoint)
                await db.flush()
                db.add(ApiKey(key_hash=hash_api_key("gitv_upgraded"), user_id=user.id, endpoint_id=endpoint.id))
                await db.commit()

                result = await resolve_routing("gitv_upgraded", db)
            primary = result.failover_chain[0]
            assert (primary.endpoint_id, primary.context_window) == (endpoint.id, 65536)
            assert primary.window_for_model(LOCAL_MODEL) == 131072
        finally:
            await engine.dispose()


class TestEndpointDialogSource:
    """The suite runs no browser. Two faults in the endpoint dialog were found
    only by driving a real instance, so each is guarded where it lives: in the
    source of the dialog.
    """

    SOURCE = Path(__file__).parent.parent / "frontend" / "src" / "pages" / "Endpoints.svelte"

    def test_a_context_window_field_accepts_any_whole_number_of_tokens(self):
        """`step="1000"` let the browser refuse to save an endpoint whose window was
        32768, 65536 or 131072 -- the usual sizes of a local model -- and it said
        nothing unless the field was in view."""
        tags = re.findall(r'<input id="ep-(?:m-)?ctx[^>]*>', self.SOURCE.read_text(encoding="utf-8"))
        assert len(tags) == 2
        assert all('min="0" step="1"' in tag for tag in tags)

    def test_a_cleared_window_is_sent_as_zero(self):
        """A cleared number input binds to nothing, and JSON drops what is nothing.
        An update that omits the field leaves the stored value alone, so the dialog
        has to send the zero itself or clearing the field changes nothing."""
        source = self.SOURCE.read_text(encoding="utf-8")
        # The whole expression, not a fragment: the edit form loads each model
        # with a `|| 0` of its own, and a fragment would be satisfied by that one.
        assert "context_window: form.context_window || 0," in source
        assert "({ ...m, context_window: m.context_window || 0 })" in source
