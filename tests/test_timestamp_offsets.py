"""Stored timestamps leave the API with their zone offset (0.53.2).

Every timestamp column is ``DateTime(timezone=True)`` and every writer stores
UTC, but SQLite -- the default database, and the engine this suite runs on --
reads such a column back without a zone. ``.isoformat()`` on that value gave
``2026-12-08T15:30:00``, and a browser reads an offset-less date-time as
*local* time, so the 0.49.0 timezone selector applied an offset to an instant
that was already wrong. ``iso_utc`` is now the one way a stored timestamp is
serialized.

Two layers, because either alone can be bypassed:

- endpoint tests: the routes that show a timestamp return ``+00:00``;
- a static guard: outside the helper, ``.isoformat()`` is allowed only on a
  fresh ``datetime.now(...)``, never on a value that came from the database.
"""

from __future__ import annotations

import ast
import re
from datetime import UTC, date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import select

from app.models.api_key import ApiKey
from app.models.audit_log import AuditLog
from app.models.backup_run import BackupRun
from app.models.chat_data import ChatData
from app.models.debug_exchange import DebugExchange
from app.models.debug_sandbox import DebugSandbox
from app.models.metrics import LlmCallMetric, PromptObjectMetric
from app.models.resource_snapshot import ResourceSnapshot
from app.models.user import User
from app.services.timezones import iso_utc
from tests.conftest import TestSessionLocal

ROOT = Path(__file__).resolve().parent.parent
APP_DIR = ROOT / "app"
HELPER = APP_DIR / "services" / "timezones.py"

# 10:30 on the US East coast, which is the case from the field report.
STAMP = datetime(2026, 12, 8, 15, 30, 0, 123456, tzinfo=UTC)
STAMP_ISO = "2026-12-08T15:30:00.123456+00:00"
HAS_OFFSET = re.compile(r"(?:Z|[+-]\d{2}:\d{2})$")


def _stamps(node, key=None):
    """Every non-empty string under a timestamp-shaped key, at any depth."""
    if isinstance(node, dict):
        for name, value in node.items():
            yield from _stamps(value, name)
    elif isinstance(node, list):
        for item in node:
            yield from _stamps(item, key)
    elif (
        isinstance(node, str)
        and node
        and key is not None
        and (key.endswith("_at") or key == "updated")
    ):
        yield f"{key}={node}"


def _assert_offsets(label, payload, *exact):
    """Fail on a timestamp without an offset, on none being found, and on a
    seeded instant that moved -- a shifted time still carries ``+00:00``."""
    found = sorted(_stamps(payload))
    assert found, f"{label}: the response carries no timestamp to check"
    bare = [stamp for stamp in found if not HAS_OFFSET.search(stamp)]
    assert not bare, f"{label}: timestamp without an offset: {bare}"
    for key in exact:
        assert f"{key}={STAMP_ISO}" in found, f"{label}: {key} is not {STAMP_ISO}: {found}"
    return found


@pytest.fixture
async def seeded(admin_client):
    """One row per timestamped table, all stamped 15:30 UTC."""
    client, _token, _api_key = admin_client
    async with TestSessionLocal() as db:
        user = (await db.execute(select(User).where(User.username == "admin"))).scalar_one()
        exchange = DebugExchange(
            user_id=user.id,
            chat_id="chat-offsets",
            model="test-model",
            pipeline_data="{}",
            response_content="",
            verification_data="{}",
            created_at=STAMP,
            saved=True,
            saved_at=STAMP,
        )
        db.add_all([
            exchange,
            DebugSandbox(
                user_id=user.id,
                name="offsets",
                source_exchange_id="source",
                sandbox_chat_id="sandbox-offsets",
                messages="[]",
                last_run_at=STAMP,
                created_at=STAMP,
            ),
            ChatData(
                user_id=user.id,
                conversation_id="conv-offsets",
                key="day",
                value_json="12",
                created_at=STAMP,
                updated_at=STAMP,
            ),
            PromptObjectMetric(user_id=user.id, created_at=STAMP),
            LlmCallMetric(user_id=user.id, created_at=STAMP),
            AuditLog(user_id=user.id, action="test.stamp", created_at=STAMP),
            BackupRun(
                triggered_by="admin",
                status="completed",
                started_at=STAMP,
                completed_at=STAMP,
            ),
            ResourceSnapshot(user_id=user.id, resource_type="skill", created_at=STAMP),
            # The setup's proxy key is not a row in this table, so the list
            # would be empty without one.
            ApiKey(
                user_id=user.id, key_hash="offsets-key-hash", label="offsets",
                created_at=STAMP, last_used_at=STAMP,
            ),
        ])
        await db.commit()
        return {"client": client, "exchange_id": exchange.id}


# ---------------------------------------------------------------------------
# The helper
# ---------------------------------------------------------------------------


class TestIsoUtc:
    def test_naive_value_is_read_as_utc(self):
        # What SQLite hands back for a column that was written as UTC.
        assert iso_utc(datetime(2026, 12, 8, 15, 30, 0, 123456)) == STAMP_ISO

    def test_aware_value_in_another_zone_is_converted(self):
        eastern = datetime(2026, 12, 8, 10, 30, 0, 123456, tzinfo=ZoneInfo("America/New_York"))
        assert iso_utc(eastern) == STAMP_ISO

    def test_aware_utc_value_keeps_its_instant(self):
        # What PostgreSQL hands back: aware already, and must not shift.
        assert iso_utc(STAMP) == STAMP_ISO

    def test_none_stays_none_so_callers_keep_their_empty_convention(self):
        assert iso_utc(None) is None

    def test_calendar_date_has_no_zone_to_lose(self):
        assert iso_utc(date(2026, 12, 8)) == "2026-12-08"

    async def test_round_trip_through_a_sqlite_column(self, admin_client):
        # Store through the real column type, read back, serialize: the instant
        # that comes out is the instant that went in.
        async with TestSessionLocal() as db:
            user = (await db.execute(select(User).where(User.username == "admin"))).scalar_one()
            db.add(DebugExchange(
                user_id=user.id, chat_id="c", model="m", pipeline_data="{}",
                response_content="", verification_data="{}", created_at=STAMP,
            ))
            await db.commit()
            row = (await db.execute(select(DebugExchange))).scalar_one()

        # The precondition of this whole file, on this engine: the zone that was
        # written is not the zone that comes back. If this ever fails, SQLite
        # has started returning aware values and the naive branch above is no
        # longer exercised by anything but the unit test.
        assert row.created_at.tzinfo is None, "SQLite returned an aware datetime; revisit this suite"
        assert iso_utc(row.created_at) == STAMP_ISO


# ---------------------------------------------------------------------------
# Routes that show a timestamp
# ---------------------------------------------------------------------------


class TestRoutesCarryTheOffset:
    async def test_debug_list_and_detail(self, seeded):
        client, exchange_id = seeded["client"], seeded["exchange_id"]
        _assert_offsets(
            "GET /api/debug", (await client.get("/api/debug")).json(), "created_at", "saved_at"
        )
        _assert_offsets(
            f"GET /api/debug/{exchange_id}",
            (await client.get(f"/api/debug/{exchange_id}")).json(),
            "created_at",
            "saved_at",
        )

    async def test_debug_markdown_export_states_the_zone(self, seeded):
        client, exchange_id = seeded["client"], seeded["exchange_id"]
        body = (await client.get(f"/api/debug/{exchange_id}/export?format=markdown")).text
        assert STAMP_ISO in body, body[:400]

    async def test_debug_sandbox_list(self, seeded):
        _assert_offsets(
            "GET /api/debug/sandboxes/list",
            (await seeded["client"].get("/api/debug/sandboxes/list")).json(),
            "last_run_at",
            "created_at",
        )

    async def test_storage_conversations_and_rows(self, seeded):
        client = seeded["client"]
        _assert_offsets(
            "GET /api/storage/chats", (await client.get("/api/storage/chats")).json(), "updated_at"
        )
        _assert_offsets(
            "GET /api/storage/chat-data",
            (await client.get("/api/storage/chat-data?conversation_id=conv-offsets")).json(),
            "updated_at",
        )

    async def test_metrics_rows(self, seeded):
        client = seeded["client"]
        _assert_offsets(
            "GET /api/metrics/prompt-objects",
            (await client.get("/api/metrics/prompt-objects")).json(),
            "created_at",
        )
        _assert_offsets(
            "GET /api/metrics/llm-calls",
            (await client.get("/api/metrics/llm-calls")).json(),
            "created_at",
        )

    async def test_audit_log(self, seeded):
        _assert_offsets(
            "GET /api/admin/audit",
            (await seeded["client"].get("/api/admin/audit")).json(),
            "created_at",
        )

    async def test_api_keys(self, seeded):
        _assert_offsets(
            "GET /api/api-keys",
            (await seeded["client"].get("/api/api-keys")).json(),
            "created_at",
            "last_used_at",
        )

    async def test_admin_user_list(self, seeded):
        # Stamped by the setup call rather than the seed, so offset only.
        _assert_offsets("GET /api/users", (await seeded["client"].get("/api/users")).json())

    async def test_backup_list(self, seeded):
        _assert_offsets(
            "GET /api/admin/backup/list",
            (await seeded["client"].get("/api/admin/backup/list")).json(),
            "started_at",
            "completed_at",
        )

    async def test_snapshot_list(self, seeded):
        _assert_offsets(
            "GET /api/snapshots",
            (await seeded["client"].get("/api/snapshots")).json(),
            "created_at",
        )


# ---------------------------------------------------------------------------
# Static guard
# ---------------------------------------------------------------------------


def _bare_isoformat_calls(root: Path) -> list[str]:
    """`.isoformat()` on anything that is not a fresh `datetime.now(...)`."""
    violations: list[str] = []
    for path in sorted(root.rglob("*.py")):
        if path.resolve() == HELPER.resolve():
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and node.func.attr == "isoformat"
                and not isinstance(node.func.value, (ast.Call, ast.Await))
            ):
                violations.append(f"{path.relative_to(root).as_posix()}:{node.lineno}")
    return violations


class TestStoredTimestampsUseTheHelper:
    def test_no_isoformat_on_a_value_that_may_come_from_the_database(self):
        # The receiver must be a call (`datetime.now(UTC)`), because a name or
        # an attribute (`row.created_at`, `stamp`) may hold a naive UTC value
        # read from SQLite. Anything else goes through `iso_utc`.
        assert not _bare_isoformat_calls(APP_DIR), (
            "serialize stored timestamps with iso_utc() from app.services.timezones: "
            + ", ".join(_bare_isoformat_calls(APP_DIR))
        )

    def test_guard_sees_a_planted_violation(self, tmp_path):
        # Vacuity: the scan must fail on the pattern it exists to stop, and
        # must not flag the fresh timestamp beside it.
        (tmp_path / "planted.py").write_text(
            "from datetime import UTC, datetime\n"
            "def a(row):\n    return row.created_at.isoformat()\n"
            "def b():\n    return datetime.now(UTC).isoformat()\n",
            encoding="utf-8",
        )
        assert _bare_isoformat_calls(tmp_path) == ["planted.py:3"]
