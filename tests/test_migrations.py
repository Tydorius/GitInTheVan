"""Tests for dialect-aware database migrations.

These tests verify:
- Dialect-specific SQL resolution (rowid vs ROW_NUMBER, INSERT OR IGNORE vs ON CONFLICT)
- DDL generation for the _migrations tracking table per dialect
- Error tolerance for re-running migrations after create_all
- Full migration run on a fresh SQLite database
- Migration idempotency (running twice is a no-op)
- Advisory lock no-op for SQLite
"""

import inspect
import re

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from app.models import *  # noqa: F401,F403 -- ensure all models register on Base.metadata
from app.models import Base
from app.services.migrations import (
    MIGRATIONS,
    _acquire_lock,
    _is_tolerable_error,
    _migrations_table_ddl,
    _release_lock,
    _resolve_sql,
    run_migrations,
)

# ---------------------------------------------------------------------------
# SQL resolution
# ---------------------------------------------------------------------------

class TestResolveSql:
    def test_plain_string_returned_for_all_dialects(self):
        sql_def = "ALTER TABLE foo ADD COLUMN bar INTEGER;"
        assert _resolve_sql(sql_def, "sqlite") == sql_def
        assert _resolve_sql(sql_def, "postgresql") == sql_def
        assert _resolve_sql(sql_def, "mysql") == sql_def

    def test_dict_picks_dialect_specific(self):
        sql_def = {
            "sqlite": "INSERT OR IGNORE",
            "postgresql": "INSERT ON CONFLICT",
            "mysql": "INSERT IGNORE",
        }
        assert "OR IGNORE" in _resolve_sql(sql_def, "sqlite")
        assert "ON CONFLICT" in _resolve_sql(sql_def, "postgresql")
        assert "IGNORE" in _resolve_sql(sql_def, "mysql")

    def test_dict_falls_back_to_default(self):
        sql_def = {"default": "fallback", "sqlite": "sqlite-sql"}
        assert _resolve_sql(sql_def, "postgresql") == "fallback"

    def test_dict_missing_dialect_and_default_returns_empty(self):
        sql_def = {"sqlite": "only-sqlite"}
        assert _resolve_sql(sql_def, "postgresql") == ""


class TestMigration006DialectVariants:
    """Migration 006 uses rowid (SQLite-specific). Verify dialect variants."""

    def _get_migration(self, name: str):
        for n, sql in MIGRATIONS:
            if n == name:
                return sql
        raise KeyError(name)

    def test_sqlite_uses_rowid(self):
        sql = _resolve_sql(self._get_migration("006_seed_default_tags"), "sqlite")
        assert "rowid" in sql.lower()

    def test_postgresql_uses_row_number(self):
        sql = _resolve_sql(self._get_migration("006_seed_default_tags"), "postgresql")
        assert "row_number()" in sql.lower()
        assert "rowid" not in sql.lower()

    def test_mysql_uses_row_number_join(self):
        sql = _resolve_sql(self._get_migration("006_seed_default_tags"), "mysql")
        assert "row_number()" in sql.lower()
        assert "inner join" in sql.lower()
        assert "rowid" not in sql.lower()


class TestMigration023DialectVariants:
    """Migration 023 uses INSERT OR IGNORE (SQLite-specific). Verify dialect variants."""

    def _get_migration(self, name: str):
        for n, sql in MIGRATIONS:
            if n == name:
                return sql
        raise KeyError(name)

    def test_sqlite_uses_insert_or_ignore(self):
        sql = _resolve_sql(self._get_migration("023_add_admin_settings_and_caps"), "sqlite")
        assert "INSERT OR IGNORE" in sql

    def test_postgresql_uses_on_conflict(self):
        sql = _resolve_sql(self._get_migration("023_add_admin_settings_and_caps"), "postgresql")
        assert "ON CONFLICT" in sql
        assert "DO NOTHING" in sql

    def test_mysql_uses_insert_ignore(self):
        sql = _resolve_sql(self._get_migration("023_add_admin_settings_and_caps"), "mysql")
        assert "INSERT IGNORE" in sql


# ---------------------------------------------------------------------------
# DDL generation
# ---------------------------------------------------------------------------

class TestMigrationsTableDDL:
    def test_sqlite_uses_autoincrement(self):
        ddl = _migrations_table_ddl("sqlite")
        assert "AUTOINCREMENT" in ddl
        assert "CREATE TABLE IF NOT EXISTS _migrations" in ddl

    def test_postgresql_uses_serial(self):
        ddl = _migrations_table_ddl("postgresql")
        assert "SERIAL" in ddl
        assert "AUTOINCREMENT" not in ddl

    def test_mysql_uses_auto_increment(self):
        ddl = _migrations_table_ddl("mysql")
        assert "AUTO_INCREMENT" in ddl
        assert "AUTOINCREMENT" not in ddl

    def test_all_have_name_unique_and_applied_at(self):
        for dialect in ("sqlite", "postgresql", "mysql"):
            ddl = _migrations_table_ddl(dialect)
            assert "name VARCHAR(128) UNIQUE NOT NULL" in ddl
            assert "applied_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP" in ddl


# ---------------------------------------------------------------------------
# Error tolerance
# ---------------------------------------------------------------------------

class TestTolerableErrors:
    def test_sqlite_duplicate_column(self):
        assert _is_tolerable_error(Exception('duplicate column name: "foo"'))

    def test_sqlite_unique_constraint(self):
        assert _is_tolerable_error(Exception("UNIQUE constraint failed: _migrations.name"))

    def test_postgresql_already_exists(self):
        assert _is_tolerable_error(
            Exception('column "foo" of relation "bar" already exists')
        )

    def test_postgresql_unique_violation(self):
        assert _is_tolerable_error(
            Exception('duplicate key value violates unique constraint "_migrations_name_key"')
        )

    def test_mysql_duplicate_entry(self):
        assert _is_tolerable_error(Exception("Duplicate entry '1' for key 'PRIMARY'"))

    def test_mysql_duplicate_column(self):
        assert _is_tolerable_error(Exception("Duplicate column name 'foo'"))

    def test_real_error_not_tolerated(self):
        assert not _is_tolerable_error(Exception("syntax error at or near 'SELEC'"))
        assert not _is_tolerable_error(Exception("permission denied for table users"))


# ---------------------------------------------------------------------------
# Full migration run (SQLite integration)
# ---------------------------------------------------------------------------

@pytest.fixture
async def fresh_sqlite_engine():
    """A fresh in-memory SQLite engine with all ORM tables created."""
    engine = create_async_engine("sqlite+aiosqlite://", echo=False)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    yield engine
    await engine.dispose()


class TestFullMigrationRun:
    async def test_all_migrations_apply_on_fresh_sqlite(self, fresh_sqlite_engine):
        """Running migrations after create_all should complete without errors."""
        await run_migrations(fresh_sqlite_engine)

        async with fresh_sqlite_engine.begin() as conn:
            result = await conn.execute(text("SELECT name FROM _migrations ORDER BY name;"))
            applied = {row[0] for row in result.fetchall()}

        expected = {name for name, _ in MIGRATIONS}
        assert applied == expected, f"Missing migrations: {expected - applied}"

    async def test_running_migrations_twice_is_idempotent(self, fresh_sqlite_engine):
        await run_migrations(fresh_sqlite_engine)
        await run_migrations(fresh_sqlite_engine)

        async with fresh_sqlite_engine.begin() as conn:
            result = await conn.execute(text("SELECT COUNT(*) FROM _migrations;"))
            count = result.scalar()

        assert count == len(MIGRATIONS)

    async def test_admin_settings_seeded_after_migration(self, fresh_sqlite_engine):
        await run_migrations(fresh_sqlite_engine)

        async with fresh_sqlite_engine.begin() as conn:
            result = await conn.execute(text("SELECT COUNT(*) FROM admin_settings WHERE id = 1;"))
            assert result.scalar() == 1


class TestParameterColumnUpgradePath:
    """Phase 23's columns must appear on an *upgraded* database, not just a fresh one.

    `fresh_sqlite_engine` runs `create_all` first, so every test above it is
    structurally unable to catch a model column with no matching migration --
    that is exactly how `skills.budget_weight` shipped broken in 0.18.0. This
    test tears the new columns back out to reconstruct a pre-047 schema, then
    migrates onto it, which is the path a real upgrade takes.
    """

    # (table, column) added by 047. endpoint_models (048) is handled separately
    # because it is a whole table rather than a column.
    ADDED_COLUMNS = [
        ("endpoints", "parameters_json"),
        ("verification_rules", "parameters_json"),
        ("scenario_rules", "parameters_json"),
        ("map_stages", "parameters_json"),
        ("map_stages", "verification_parameters_json"),
        ("user_settings", "parameters_json"),
        ("user_settings", "verification_parameters_json"),
        ("user_settings", "summarization_parameters_json"),
    ]

    async def _columns(self, conn, table):
        result = await conn.execute(text(f"PRAGMA table_info({table});"))
        return {row[1] for row in result.fetchall()}

    async def test_columns_and_table_arrive_on_an_upgraded_database(self, fresh_sqlite_engine):
        async with fresh_sqlite_engine.begin() as conn:
            for table, column in self.ADDED_COLUMNS:
                await conn.execute(text(f"ALTER TABLE {table} DROP COLUMN {column};"))
            await conn.execute(text("DROP TABLE endpoint_models;"))

            # Prove the teardown actually removed them, or the assertions below
            # would pass against a schema that never needed migrating.
            for table, column in self.ADDED_COLUMNS:
                assert column not in await self._columns(conn, table)

        await run_migrations(fresh_sqlite_engine)

        async with fresh_sqlite_engine.begin() as conn:
            for table, column in self.ADDED_COLUMNS:
                assert column in await self._columns(conn, table), (
                    f"{table}.{column} is missing after migration -- the model has a "
                    f"column that no migration adds"
                )
            assert "parameters_json" in await self._columns(conn, "endpoint_models")

    async def test_upgraded_columns_default_to_an_empty_list(self, fresh_sqlite_engine):
        """Existing rows must come out of the upgrade with a value parse_params
        accepts, not NULL -- the proxy reads these on every request."""
        async with fresh_sqlite_engine.begin() as conn:
            await conn.execute(text("ALTER TABLE endpoints DROP COLUMN parameters_json;"))
            await conn.execute(
                text(
                    "INSERT INTO endpoints (id, user_id, name, base_url, api_key, "
                    "api_base_path, provider, default_model, bypass_method, enabled, "
                    "role_tag, priority, custom_tag, created_at) VALUES "
                    "('e1', 'u1', 'Legacy', 'https://x', '', '', '', '', 'none', 1, "
                    "'default', 1, '', CURRENT_TIMESTAMP);"
                )
            )

        await run_migrations(fresh_sqlite_engine)

        async with fresh_sqlite_engine.begin() as conn:
            result = await conn.execute(
                text("SELECT parameters_json FROM endpoints WHERE id = 'e1';")
            )
            assert result.scalar() == "[]"


class TestAssistantConversationsUpgradePath:
    """`assistant_conversations` (049) is a whole new table, so -- unlike
    `TestParameterColumnUpgradePath` above, which reconstructs a pre-047
    schema by dropping columns -- there is no earlier DDL to reconstruct: the
    table simply does not exist before this migration runs. `fresh_sqlite_engine`
    already builds it via `create_all` (the model is registered on
    `Base.metadata`), so the pre-upgrade state is produced by dropping it back
    out, exactly the same technique `TestParameterColumnUpgradePath` uses for
    `endpoint_models` (048)."""

    async def test_table_is_absent_before_migrating(self, fresh_sqlite_engine):
        """Vacuity check: prove the fixture really reproduces a pre-026a
        install before trusting the assertions that follow."""
        async with fresh_sqlite_engine.begin() as conn:
            await conn.execute(text("DROP TABLE assistant_conversations;"))
            result = await conn.execute(
                text("SELECT name FROM sqlite_master WHERE type='table' "
                     "AND name='assistant_conversations';")
            )
            assert result.fetchone() is None

    async def test_table_arrives_and_is_usable_through_the_orm(self, fresh_sqlite_engine):
        from sqlalchemy.ext.asyncio import async_sessionmaker

        from app.models.assistant_conversation import AssistantConversation
        from app.models.user import User

        async with fresh_sqlite_engine.begin() as conn:
            await conn.execute(text("DROP TABLE assistant_conversations;"))

        await run_migrations(fresh_sqlite_engine)

        async with fresh_sqlite_engine.begin() as conn:
            result = await conn.execute(
                text("SELECT name FROM sqlite_master WHERE type='table' "
                     "AND name='assistant_conversations';")
            )
            assert result.fetchone() is not None, (
                "assistant_conversations is missing after migration 049"
            )

        session_factory = async_sessionmaker(fresh_sqlite_engine, expire_on_commit=False)
        async with session_factory() as db:
            user = User(username="u-assistant", password_hash="x", gitv_api_key="k")
            db.add(user)
            await db.flush()
            convo = AssistantConversation(user_id=user.id, title="Test convo")
            db.add(convo)
            await db.commit()

            fetched = await db.get(AssistantConversation, convo.id)
            assert fetched is not None
            assert fetched.title == "Test convo"
            assert fetched.messages_json == "[]"
            assert fetched.yolo is False
            assert fetched.saved is False


class TestResourceSnapshotsUpgradePath:
    """`resource_snapshots` (051) is a new table, so the pre-upgrade state is
    produced by dropping what `create_all` built -- the same technique
    `TestAssistantConversationsUpgradePath` uses for 049."""

    async def test_table_is_absent_before_migrating(self, fresh_sqlite_engine):
        """Vacuity check: prove the fixture reproduces a pre-025 install."""
        async with fresh_sqlite_engine.begin() as conn:
            await conn.execute(text("DROP TABLE resource_snapshots;"))
            result = await conn.execute(
                text("SELECT name FROM sqlite_master WHERE type='table' "
                     "AND name='resource_snapshots';")
            )
            assert result.fetchone() is None

    async def test_table_arrives_and_is_usable_through_the_orm(self, fresh_sqlite_engine):
        from sqlalchemy.ext.asyncio import async_sessionmaker

        from app.models.resource_snapshot import ResourceSnapshot
        from app.models.user import User

        async with fresh_sqlite_engine.begin() as conn:
            await conn.execute(text("DROP TABLE resource_snapshots;"))

        await run_migrations(fresh_sqlite_engine)

        async with fresh_sqlite_engine.begin() as conn:
            result = await conn.execute(
                text("SELECT name FROM sqlite_master WHERE type='table' "
                     "AND name='resource_snapshots';")
            )
            assert result.fetchone() is not None, (
                "resource_snapshots is missing after migration 051"
            )

        session_factory = async_sessionmaker(fresh_sqlite_engine, expire_on_commit=False)
        async with session_factory() as db:
            user = User(username="u-snapshots", password_hash="x", gitv_api_key="k")
            db.add(user)
            await db.flush()
            snapshot = ResourceSnapshot(
                user_id=user.id,
                resource_type="cantrip",
                resource_id="c-1",
                resource_name="Dice Controller",
                content_hash="sha256:abc",
                content_json='{"code": "x"}',
            )
            db.add(snapshot)
            await db.commit()

            fetched = await db.get(ResourceSnapshot, snapshot.id)
            assert fetched is not None
            assert fetched.resource_name == "Dice Controller"
            assert fetched.source == "pre_edit"
            assert fetched.label == ""

    async def test_the_snapshot_cap_arrives_on_admin_settings(self, fresh_sqlite_engine):
        """052 is an ALTER on a table that predates the migration system, so the
        pre-upgrade state is the column dropped rather than the table."""
        async with fresh_sqlite_engine.begin() as conn:
            await conn.execute(
                text("ALTER TABLE admin_settings DROP COLUMN max_snapshots_per_object;")
            )

        await run_migrations(fresh_sqlite_engine)

        async with fresh_sqlite_engine.begin() as conn:
            result = await conn.execute(
                text("SELECT max_snapshots_per_object FROM admin_settings LIMIT 1;")
            )
            row = result.fetchone()
            assert row is None or row[0] == 20


class TestMigrationCoverage:
    """Guard against the 0.18.0 skills.budget_weight class of bug.

    A column added to a model without a matching migration is invisible on any
    existing install: create_all only creates missing *tables*, it never alters
    an existing one.  For tables that a migration CREATEs, the migration set is
    the sole source of truth on an upgrade, so every model column must appear in
    that CREATE TABLE or in a later ADD COLUMN.

    Tables predating the migration system (users, endpoints, cantrips, ...) are
    exempt: they were only ever created by create_all, and migrations merely add
    to them.
    """

    @staticmethod
    def _migration_schema() -> dict[str, set[str]]:
        """Columns each table gets from the migration set, keyed by table name."""
        create_re = re.compile(
            r"CREATE TABLE (?:IF NOT EXISTS )?(\w+)\s*\((.*?)\n\s*\);", re.S
        )
        alter_re = re.compile(r"ALTER TABLE (\w+) ADD COLUMN (\w+)")
        skip_prefixes = ("PRIMARY KEY", "FOREIGN KEY", "UNIQUE", "CONSTRAINT", "CHECK")

        schema: dict[str, set[str]] = {}
        for _name, sql_def in MIGRATIONS:
            # Any dialect describes the same logical columns; sqlite is representative.
            sql = _resolve_sql(sql_def, "sqlite")
            for table, body in create_re.findall(sql):
                if table in schema:
                    continue
                cols = set()
                for line in body.splitlines():
                    line = line.strip().rstrip(",")
                    if not line or line.upper().startswith(skip_prefixes):
                        continue
                    cols.add(line.split()[0])
                schema[table] = cols
            for table, column in alter_re.findall(sql):
                schema.setdefault(table, set()).add(column)
        return schema

    def test_migration_created_tables_cover_every_model_column(self):
        schema = self._migration_schema()
        create_re = re.compile(r"CREATE TABLE (?:IF NOT EXISTS )?(\w+)", re.S)
        migration_owned = {
            table
            for _name, sql_def in MIGRATIONS
            for table in create_re.findall(_resolve_sql(sql_def, "sqlite"))
        }

        missing: list[str] = []
        for table_name, table in Base.metadata.tables.items():
            if table_name not in migration_owned:
                continue
            for column in table.columns:
                if column.name not in schema.get(table_name, set()):
                    missing.append(f"{table_name}.{column.name}")

        assert not missing, (
            "Model columns with no migration -- these are missing on every existing "
            f"install: {sorted(missing)}"
        )


class TestAdvisoryLock:
    async def test_sqlite_lock_is_noop(self, fresh_sqlite_engine):
        """SQLite should not acquire or release any advisory lock."""
        await _acquire_lock(fresh_sqlite_engine, "sqlite")
        await _release_lock(fresh_sqlite_engine, "sqlite")

    async def test_migration_count(self):
        """Sanity check: verify we have the expected number of migrations."""
        assert len(MIGRATIONS) == 78  # 078_openai_compatible_v1_into_api_base_path (0.55.1)

    async def test_all_migrations_have_unique_names(self):
        names = [name for name, _ in MIGRATIONS]
        assert len(names) == len(set(names)), "Duplicate migration names found"

    async def test_no_plain_string_uses_sqlite_only_syntax(self):
        """Migrations that are plain strings (not dicts) should not contain SQLite-only keywords."""
        sqlite_keywords = ["rowid", "INSERT OR IGNORE", "AUTOINCREMENT"]
        for name, sql_def in MIGRATIONS:
            if isinstance(sql_def, str):
                for kw in sqlite_keywords:
                    assert kw.lower() not in sql_def.lower(), (
                        f"Migration {name} is a plain string but contains '{kw}' "
                        f"(should be a dialect-specific dict)"
                    )

    async def test_postgresql_blocks_never_default_booleans_to_integers(self):
        """PostgreSQL rejects `BOOLEAN DEFAULT 0/1` (no implicit integer-to-
        boolean cast in DEFAULT expressions) and the failure is not a
        tolerable migration error, so startup raises. SQLite accepts anything
        and MySQL treats BOOLEAN as TINYINT, which is why this shipped
        repeatedly unseen by every SQLite test: 054/055 in 0.31.0/0.32.0
        (postgresql blocks), then 053 and sixteen other PLAIN-STRING
        migrations (003-050) found by the 2026-11-18 upgrade-path validation
        -- a plain string executes on every dialect, so any hit breaks PG
        upgrades across that version boundary. Boolean defaults must be
        TRUE/FALSE everywhere they can reach PostgreSQL: postgresql blocks
        and plain strings. (sqlite/mysql dict-block variants never execute on
        PG and are allowed to keep their 0/1 spelling.)"""
        import re

        from app.services import migrations as migrations_module
        from app.services.migrations import MIGRATIONS

        for name, sql_def in MIGRATIONS:
            if isinstance(sql_def, str):
                offenders = re.findall(r"BOOLEAN DEFAULT [01]\b", sql_def)
                assert not offenders, (
                    f"migration {name} is a plain string (runs on every "
                    f"dialect) and uses integer boolean defaults ({offenders}); "
                    "use DEFAULT TRUE / DEFAULT FALSE"
                )

        src = inspect.getsource(migrations_module)
        for block in re.finditer(r'"postgresql":\s*"""(.*?)"""', src, re.DOTALL):
            offenders = re.findall(r"BOOLEAN DEFAULT [01]\b", block.group(1))
            assert not offenders, (
                f"postgresql DDL uses integer boolean defaults ({offenders}); "
                "use DEFAULT TRUE / DEFAULT FALSE"
            )


class TestUserSettingsStreamingColumnUpgrade:
    """Regression guard for the 0.29.0 `streaming_post_processing_enabled` column.

    `user_settings` is on the proxy hot path (`_load_ux_settings` runs on every
    buffered streaming response). A model column with no migration works on a
    fresh `create_all` install and is silently absent on every upgrade, failing
    at query time (see the 0.18.0 `skills.budget_weight` precedent). This test
    builds the 0.28.0 shape -- column dropped after `create_all` -- then runs
    the real migrations and exercises the query the proxy makes.
    """

    @staticmethod
    async def _upgraded_engine():
        from sqlalchemy import text
        from sqlalchemy.ext.asyncio import create_async_engine

        from app.models import Base
        from app.services.migrations import run_migrations

        engine = create_async_engine("sqlite+aiosqlite://", echo=False)
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
            await conn.execute(
                text("ALTER TABLE user_settings DROP COLUMN streaming_post_processing_enabled;")
            )
        # Vacuity check: prove this reproduces the broken state before
        # migrating, or the test proves nothing.
        async with engine.connect() as conn:
            cols = [r[1] for r in await conn.exec_driver_sql("PRAGMA table_info(user_settings)")]
            assert "streaming_post_processing_enabled" not in cols
        await run_migrations(engine)
        return engine

    async def test_migration_053_adds_column_and_query_works(self):
        engine = await self._upgraded_engine()

        from sqlalchemy import select
        from sqlalchemy.ext.asyncio import AsyncSession

        from app.models.user_settings import UserSettings

        async with engine.begin() as conn:
            cols = [r[1] for r in await conn.exec_driver_sql("PRAGMA table_info(user_settings)")]
            assert "streaming_post_processing_enabled" in cols

        # Insert and read through the ORM, as production code does -- raw SQL
        # would need to satisfy every NOT NULL default by hand.
        async with AsyncSession(engine) as session:
            settings = UserSettings(user_id="u1")
            settings.streaming_post_processing_enabled = True
            session.add(settings)
            await session.commit()

            loaded = (
                await session.execute(
                    select(UserSettings).where(UserSettings.user_id == "u1")
                )
            ).scalar_one()
            assert loaded.streaming_post_processing_enabled is True

        await engine.dispose()
