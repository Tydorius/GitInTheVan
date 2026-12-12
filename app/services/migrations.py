from __future__ import annotations

import logging

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

logger = logging.getLogger(__name__)

_MIGRATION_LOCK_ID = 784523

# ---------------------------------------------------------------------------
# Migration definitions
#
# Each entry is (name, sql) where sql is either:
#   - A plain string executed on every dialect, or
#   - A dict keyed by dialect name ("sqlite", "postgresql", "mysql") so that
#     dialect-incompatible DDL can be resolved at runtime.
#
# Migrations are forward-only (ADD COLUMN / CREATE TABLE IF NOT EXISTS).
# Existing SQLite databases skip already-applied migrations via the _migrations
# table; new databases on any dialect run them from scratch.
# ---------------------------------------------------------------------------

MIGRATIONS: list[tuple[str, str | dict[str, str]]] = [
    (
        "001_add_lorebook_is_active",
        "ALTER TABLE lorebooks ADD COLUMN is_active BOOLEAN DEFAULT TRUE NOT NULL;",
    ),
    (
        "002_add_endpoint_api_base_path",
        "ALTER TABLE endpoints ADD COLUMN api_base_path VARCHAR(128) DEFAULT '' NOT NULL;",
    ),
    (
        "003_add_user_settings_verification_fields",
        """
        ALTER TABLE user_settings ADD COLUMN verification_enabled BOOLEAN DEFAULT FALSE NOT NULL;
        ALTER TABLE user_settings ADD COLUMN verification_endpoint_id VARCHAR(36);
        ALTER TABLE user_settings ADD COLUMN verification_model VARCHAR(128) DEFAULT '' NOT NULL;
        """,
    ),
    (
        "004_add_user_settings_ux_fields",
        """
        ALTER TABLE user_settings ADD COLUMN preserve_thinking BOOLEAN DEFAULT TRUE NOT NULL;
        ALTER TABLE user_settings ADD COLUMN gitv_status BOOLEAN DEFAULT FALSE NOT NULL;
        ALTER TABLE user_settings ADD COLUMN simulated_streaming_speed INTEGER DEFAULT 0 NOT NULL;
        """,
    ),
    (
        "005_add_tagging_columns",
        """
        ALTER TABLE lorebooks ADD COLUMN tag VARCHAR(128) DEFAULT '' NOT NULL;
        ALTER TABLE cantrips ADD COLUMN tag VARCHAR(128) DEFAULT '' NOT NULL;
        ALTER TABLE verification_rules ADD COLUMN tag VARCHAR(128) DEFAULT '' NOT NULL;
        """,
    ),
    (
        "006_seed_default_tags",
        {
            "sqlite": """
                UPDATE lorebooks SET tag = (
                    SELECT COUNT(*) FROM lorebooks AS l2 WHERE l2.rowid < lorebooks.rowid
                ) + 1 WHERE tag = '' OR tag IS NULL;
                UPDATE cantrips SET tag = (
                    SELECT COUNT(*) FROM cantrips AS c2 WHERE c2.rowid < cantrips.rowid
                ) + 1 WHERE tag = '' OR tag IS NULL;
                UPDATE verification_rules SET tag = (
                    SELECT COUNT(*) FROM verification_rules AS v2 WHERE v2.rowid < verification_rules.rowid
                ) + 1 WHERE tag = '' OR tag IS NULL;
            """,
            "postgresql": """
                WITH numbered AS (
                    SELECT id, (ROW_NUMBER() OVER (ORDER BY created_at) - 1) AS preceding_count
                    FROM lorebooks
                )
                UPDATE lorebooks SET tag = numbered.preceding_count + 1
                FROM numbered WHERE lorebooks.id = numbered.id
                AND (lorebooks.tag = '' OR lorebooks.tag IS NULL);

                WITH numbered AS (
                    SELECT id, (ROW_NUMBER() OVER (ORDER BY created_at) - 1) AS preceding_count
                    FROM cantrips
                )
                UPDATE cantrips SET tag = numbered.preceding_count + 1
                FROM numbered WHERE cantrips.id = numbered.id
                AND (cantrips.tag = '' OR cantrips.tag IS NULL);

                WITH numbered AS (
                    SELECT id, (ROW_NUMBER() OVER (ORDER BY created_at) - 1) AS preceding_count
                    FROM verification_rules
                )
                UPDATE verification_rules SET tag = numbered.preceding_count + 1
                FROM numbered WHERE verification_rules.id = numbered.id
                AND (verification_rules.tag = '' OR verification_rules.tag IS NULL);
            """,
            "mysql": """
                UPDATE lorebooks INNER JOIN (
                    SELECT id, (ROW_NUMBER() OVER (ORDER BY created_at) - 1) AS preceding_count
                    FROM lorebooks
                ) AS numbered ON lorebooks.id = numbered.id
                SET lorebooks.tag = numbered.preceding_count + 1
                WHERE lorebooks.tag = '' OR lorebooks.tag IS NULL;

                UPDATE cantrips INNER JOIN (
                    SELECT id, (ROW_NUMBER() OVER (ORDER BY created_at) - 1) AS preceding_count
                    FROM cantrips
                ) AS numbered ON cantrips.id = numbered.id
                SET cantrips.tag = numbered.preceding_count + 1
                WHERE cantrips.tag = '' OR cantrips.tag IS NULL;

                UPDATE verification_rules INNER JOIN (
                    SELECT id, (ROW_NUMBER() OVER (ORDER BY created_at) - 1) AS preceding_count
                    FROM verification_rules
                ) AS numbered ON verification_rules.id = numbered.id
                SET verification_rules.tag = numbered.preceding_count + 1
                WHERE verification_rules.tag = '' OR verification_rules.tag IS NULL;
            """,
        },
    ),
    (
        "007_fix_double_prefixed_tags",
        """
        UPDATE lorebooks SET tag = REPLACE(REPLACE(tag, 'lore-', ''), 'lore_', '') WHERE tag LIKE 'lore-%' OR tag LIKE 'lore_%';
        UPDATE cantrips SET tag = REPLACE(REPLACE(tag, 'cantrip-', ''), 'cantrip_', '') WHERE tag LIKE 'cantrip-%' OR tag LIKE 'cantrip_%';
        UPDATE verification_rules SET tag = REPLACE(REPLACE(tag, 'verify-', ''), 'verify_', '') WHERE tag LIKE 'verify-%' OR tag LIKE 'verify_%';
        """,
    ),
    (
        "008_add_user_settings_summarization_fields",
        """
        ALTER TABLE user_settings ADD COLUMN summarization_enabled BOOLEAN DEFAULT FALSE NOT NULL;
        ALTER TABLE user_settings ADD COLUMN summarization_endpoint_id VARCHAR(36);
        ALTER TABLE user_settings ADD COLUMN summarization_model VARCHAR(128) DEFAULT '' NOT NULL;
        ALTER TABLE user_settings ADD COLUMN summarization_token_threshold INTEGER DEFAULT 8000 NOT NULL;
        ALTER TABLE user_settings ADD COLUMN summarization_keep_recent INTEGER DEFAULT 6 NOT NULL;
        """,
    ),
    (
        "009_add_user_settings_summarization_prompt",
        """
        ALTER TABLE user_settings ADD COLUMN summarization_prompt TEXT DEFAULT 'Summarize the following roleplay conversation excerpt. Preserve key facts, character development, important plot points, established relationships, locations, items, and any commitments or promises made. Write in concise bullet points. Do not add new information. Output only the summary.' NOT NULL;
        """,
    ),
    (
        "010_add_cantrip_position_flags",
        """
        ALTER TABLE cantrips ADD COLUMN run_pre_driver BOOLEAN DEFAULT TRUE NOT NULL;
        ALTER TABLE cantrips ADD COLUMN run_driver_callable BOOLEAN DEFAULT FALSE NOT NULL;
        ALTER TABLE cantrips ADD COLUMN run_pre_navigator BOOLEAN DEFAULT FALSE NOT NULL;
        ALTER TABLE cantrips ADD COLUMN run_post_navigator BOOLEAN DEFAULT FALSE NOT NULL;
        """,
    ),
    (
        "011_add_lorebook_position_flags",
        """
        ALTER TABLE lorebooks ADD COLUMN run_pre_driver BOOLEAN DEFAULT TRUE NOT NULL;
        ALTER TABLE lorebooks ADD COLUMN run_driver_callable BOOLEAN DEFAULT FALSE NOT NULL;
        ALTER TABLE lorebooks ADD COLUMN run_pre_navigator BOOLEAN DEFAULT FALSE NOT NULL;
        ALTER TABLE lorebooks ADD COLUMN run_post_navigator BOOLEAN DEFAULT FALSE NOT NULL;
        """,
    ),
    (
        "012_add_user_settings_forbidden_words_fields",
        """
        ALTER TABLE user_settings ADD COLUMN forbidden_words_enabled BOOLEAN DEFAULT FALSE NOT NULL;
        ALTER TABLE user_settings ADD COLUMN forbidden_words_case_sensitive BOOLEAN DEFAULT FALSE NOT NULL;
        ALTER TABLE user_settings ADD COLUMN driver_callable_turns INTEGER DEFAULT 1 NOT NULL;
        """,
    ),
    (
        "013_create_forbidden_words_table",
        """
        CREATE TABLE IF NOT EXISTS forbidden_words (
            id VARCHAR(36) PRIMARY KEY,
            user_id VARCHAR(36) NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            phrase TEXT NOT NULL,
            is_regex BOOLEAN DEFAULT FALSE NOT NULL,
            created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        """,
    ),
    (
        "014_add_user_is_disabled",
        """
        ALTER TABLE users ADD COLUMN is_disabled BOOLEAN DEFAULT FALSE NOT NULL;
        """,
    ),
    (
        "015_add_llm_instructions",
        """
        ALTER TABLE cantrips ADD COLUMN llm_instructions TEXT DEFAULT '' NOT NULL;
        ALTER TABLE lorebooks ADD COLUMN llm_instructions TEXT DEFAULT '' NOT NULL;
        """,
    ),
    (
        "016_add_bypass_and_prefill_settings",
        """
        ALTER TABLE user_settings ADD COLUMN bypass_method VARCHAR(32) DEFAULT 'none' NOT NULL;
        ALTER TABLE user_settings ADD COLUMN prefill_enabled BOOLEAN DEFAULT FALSE NOT NULL;
        """,
    ),
    (
        "017_add_context_budget_fields",
        """
        ALTER TABLE cantrips ADD COLUMN budget_weight REAL DEFAULT 1.0 NOT NULL;
        ALTER TABLE lorebooks ADD COLUMN budget_weight REAL DEFAULT 1.0 NOT NULL;
        ALTER TABLE user_settings ADD COLUMN context_budget_percent REAL DEFAULT 10.0 NOT NULL;
        ALTER TABLE user_settings ADD COLUMN context_window_override INTEGER DEFAULT 0 NOT NULL;
        """,
    ),
    (
        "018_create_memory_rules_table",
        """
        CREATE TABLE IF NOT EXISTS memory_rules (
            id VARCHAR(36) PRIMARY KEY,
            user_id VARCHAR(36) NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            name VARCHAR(128) NOT NULL,
            description TEXT DEFAULT '' NOT NULL,
            summarization_enabled BOOLEAN DEFAULT TRUE NOT NULL,
            token_threshold INTEGER DEFAULT 0 NOT NULL,
            keep_recent INTEGER DEFAULT 0 NOT NULL,
            prompt TEXT DEFAULT '' NOT NULL,
            tag VARCHAR(128) DEFAULT '' NOT NULL,
            execution_order INTEGER DEFAULT 10 NOT NULL,
            is_active BOOLEAN DEFAULT TRUE NOT NULL,
            created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE INDEX IF NOT EXISTS ix_memory_rules_user_id ON memory_rules (user_id);
        """,
    ),
    (
        "019_add_debug_mode_fields",
        """
        ALTER TABLE user_settings ADD COLUMN debug_mode BOOLEAN DEFAULT FALSE NOT NULL;
        CREATE TABLE IF NOT EXISTS debug_exchanges (
            id VARCHAR(36) PRIMARY KEY,
            user_id VARCHAR(36) NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            chat_id VARCHAR(256) DEFAULT '' NOT NULL,
            model VARCHAR(128) DEFAULT '' NOT NULL,
            pipeline_data TEXT DEFAULT '{}' NOT NULL,
            response_content TEXT DEFAULT '' NOT NULL,
            verification_data TEXT DEFAULT '' NOT NULL,
            created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE INDEX IF NOT EXISTS ix_debug_exchanges_user_id ON debug_exchanges (user_id);
        """,
    ),
    (
        "020_add_per_rule_verification_endpoints",
        """
        ALTER TABLE verification_rules ADD COLUMN verification_endpoint_id VARCHAR(36);
        ALTER TABLE verification_rules ADD COLUMN verification_model VARCHAR(128) DEFAULT '' NOT NULL;
        """,
    ),
    (
        "021_add_api_key_endpoint_mapping",
        """
        ALTER TABLE api_keys ADD COLUMN endpoint_id VARCHAR(36) REFERENCES endpoints(id) ON DELETE SET NULL;
        ALTER TABLE api_keys ADD COLUMN is_active BOOLEAN DEFAULT TRUE NOT NULL;
        ALTER TABLE api_keys ADD COLUMN last_used_at TIMESTAMP;
        """,
    ),
    (
        "022_add_security_hardening_fields",
        """
        ALTER TABLE user_settings ADD COLUMN allowed_origins TEXT DEFAULT '' NOT NULL;
        ALTER TABLE user_settings ADD COLUMN max_request_size INTEGER DEFAULT 0 NOT NULL;
        CREATE TABLE IF NOT EXISTS audit_logs (
            id VARCHAR(36) PRIMARY KEY,
            user_id VARCHAR(36) NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            action VARCHAR(128) NOT NULL,
            target_type VARCHAR(64) DEFAULT '' NOT NULL,
            target_id VARCHAR(36) DEFAULT '' NOT NULL,
            details TEXT DEFAULT '' NOT NULL,
            ip_address VARCHAR(64) DEFAULT '' NOT NULL,
            created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE INDEX IF NOT EXISTS ix_audit_logs_user_id ON audit_logs (user_id);
        CREATE INDEX IF NOT EXISTS ix_audit_logs_created_at ON audit_logs (created_at);
        """,
    ),
    (
        "023_add_admin_settings_and_caps",
        {
            "sqlite": """
                CREATE TABLE IF NOT EXISTS admin_settings (
                    id INTEGER PRIMARY KEY CHECK (id = 1),
                    max_driver_callable_turns INTEGER DEFAULT 2 NOT NULL,
                    max_verification_retries INTEGER DEFAULT 3 NOT NULL,
                    rate_limit_proxy_per_min INTEGER DEFAULT 60 NOT NULL,
                    rate_limit_api_per_min INTEGER DEFAULT 120 NOT NULL,
                    runtime_log_level VARCHAR(16) DEFAULT '' NOT NULL,
                    updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
                );
                INSERT OR IGNORE INTO admin_settings (id, max_driver_callable_turns, max_verification_retries, rate_limit_proxy_per_min, rate_limit_api_per_min, runtime_log_level, updated_at) VALUES (1, 2, 3, 60, 120, '', CURRENT_TIMESTAMP);
            """,
            "postgresql": """
                CREATE TABLE IF NOT EXISTS admin_settings (
                    id INTEGER PRIMARY KEY CHECK (id = 1),
                    max_driver_callable_turns INTEGER DEFAULT 2 NOT NULL,
                    max_verification_retries INTEGER DEFAULT 3 NOT NULL,
                    rate_limit_proxy_per_min INTEGER DEFAULT 60 NOT NULL,
                    rate_limit_api_per_min INTEGER DEFAULT 120 NOT NULL,
                    runtime_log_level VARCHAR(16) DEFAULT '' NOT NULL,
                    updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
                );
                INSERT INTO admin_settings (id, max_driver_callable_turns, max_verification_retries, rate_limit_proxy_per_min, rate_limit_api_per_min, runtime_log_level, updated_at)
                VALUES (1, 2, 3, 60, 120, '', CURRENT_TIMESTAMP)
                ON CONFLICT (id) DO NOTHING;
            """,
            "mysql": """
                CREATE TABLE IF NOT EXISTS admin_settings (
                    id INTEGER PRIMARY KEY CHECK (id = 1),
                    max_driver_callable_turns INTEGER DEFAULT 2 NOT NULL,
                    max_verification_retries INTEGER DEFAULT 3 NOT NULL,
                    rate_limit_proxy_per_min INTEGER DEFAULT 60 NOT NULL,
                    rate_limit_api_per_min INTEGER DEFAULT 120 NOT NULL,
                    runtime_log_level VARCHAR(16) DEFAULT '' NOT NULL,
                    updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
                );
                INSERT IGNORE INTO admin_settings (id, max_driver_callable_turns, max_verification_retries, rate_limit_proxy_per_min, rate_limit_api_per_min, runtime_log_level, updated_at) VALUES (1, 2, 3, 60, 120, '', CURRENT_TIMESTAMP);
            """,
        },
    ),
    (
        "024_add_endpoint_bypass_method",
        """
        ALTER TABLE endpoints ADD COLUMN bypass_method VARCHAR(32) DEFAULT 'none' NOT NULL;
        """,
    ),
    (
        "025_create_maps_tables",
        """
        CREATE TABLE IF NOT EXISTS maps (
            id VARCHAR(36) PRIMARY KEY,
            user_id VARCHAR(36) NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            name VARCHAR(128) NOT NULL,
            description TEXT DEFAULT '' NOT NULL,
            tag VARCHAR(128) DEFAULT '' NOT NULL,
            is_public BOOLEAN DEFAULT FALSE NOT NULL,
            is_active BOOLEAN DEFAULT TRUE NOT NULL,
            version VARCHAR(32) DEFAULT '1.0' NOT NULL,
            author VARCHAR(128) DEFAULT '' NOT NULL,
            global_llm_instructions TEXT DEFAULT '' NOT NULL,
            created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE INDEX IF NOT EXISTS ix_maps_user_id ON maps (user_id);
        CREATE TABLE IF NOT EXISTS map_stages (
            id VARCHAR(36) PRIMARY KEY,
            map_id VARCHAR(36) NOT NULL REFERENCES maps(id) ON DELETE CASCADE,
            stage_order INTEGER NOT NULL,
            name VARCHAR(128) NOT NULL,
            description TEXT DEFAULT '' NOT NULL,
            system_instructions TEXT DEFAULT '' NOT NULL,
            endpoint_id VARCHAR(36) REFERENCES endpoints(id) ON DELETE SET NULL,
            model_override VARCHAR(128) DEFAULT '' NOT NULL,
            driver_callable_turns INTEGER DEFAULT 0 NOT NULL,
            verification_enabled BOOLEAN DEFAULT FALSE NOT NULL,
            verification_endpoint_id VARCHAR(36) REFERENCES endpoints(id) ON DELETE SET NULL,
            verification_model VARCHAR(128) DEFAULT '' NOT NULL,
            verification_max_retries INTEGER DEFAULT 2 NOT NULL,
            verification_instructions TEXT DEFAULT '' NOT NULL,
            output_mode VARCHAR(16) DEFAULT 'persist' NOT NULL,
            created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE INDEX IF NOT EXISTS ix_map_stages_map_id ON map_stages (map_id);
        CREATE TABLE IF NOT EXISTS map_stage_resources (
            id VARCHAR(36) PRIMARY KEY,
            map_stage_id VARCHAR(36) NOT NULL REFERENCES map_stages(id) ON DELETE CASCADE,
            resource_type VARCHAR(16) NOT NULL,
            resource_id VARCHAR(36) NOT NULL,
            position VARCHAR(32) DEFAULT 'pre_driver' NOT NULL,
            sticky BOOLEAN DEFAULT FALSE NOT NULL,
            created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE INDEX IF NOT EXISTS ix_map_stage_resources_stage_id ON map_stage_resources (map_stage_id);
        """,
    ),
    (
        "026_add_max_map_stages",
        """
        ALTER TABLE admin_settings ADD COLUMN max_map_stages INTEGER DEFAULT 3 NOT NULL;
        """,
    ),
    (
        "027_add_default_map_id",
        """
        ALTER TABLE user_settings ADD COLUMN default_map_id VARCHAR(36) REFERENCES maps(id) ON DELETE SET NULL;
        """,
    ),
    (
        "028_create_user_data_table",
        {
            "sqlite": """
                CREATE TABLE IF NOT EXISTS user_data (
                    id VARCHAR(36) PRIMARY KEY,
                    user_id VARCHAR(36) NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                    key VARCHAR(256) NOT NULL,
                    value_json TEXT DEFAULT '' NOT NULL,
                    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
                );
                CREATE INDEX IF NOT EXISTS ix_user_data_user_id ON user_data (user_id);
                CREATE UNIQUE INDEX IF NOT EXISTS uq_user_data_key ON user_data (user_id, key);
            """,
            "postgresql": """
                CREATE TABLE IF NOT EXISTS user_data (
                    id VARCHAR(36) PRIMARY KEY,
                    user_id VARCHAR(36) NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                    key VARCHAR(256) NOT NULL,
                    value_json TEXT DEFAULT '' NOT NULL,
                    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
                );
                CREATE INDEX IF NOT EXISTS ix_user_data_user_id ON user_data (user_id);
                CREATE UNIQUE INDEX IF NOT EXISTS uq_user_data_key ON user_data (user_id, key);
            """,
            "mysql": """
                CREATE TABLE IF NOT EXISTS user_data (
                    id VARCHAR(36) PRIMARY KEY,
                    user_id VARCHAR(36) NOT NULL,
                    `key` VARCHAR(256) NOT NULL,
                    value_json TEXT NOT NULL DEFAULT '',
                    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
                );
                CREATE INDEX ix_user_data_user_id ON user_data (user_id);
                CREATE UNIQUE INDEX uq_user_data_key ON user_data (user_id, `key`);
            """,
        },
    ),
    (
        "029_create_cantrip_data_table",
        {
            "sqlite": """
                CREATE TABLE IF NOT EXISTS cantrip_data (
                    id VARCHAR(36) PRIMARY KEY,
                    user_id VARCHAR(36) NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                    cantrip_id VARCHAR(36) NOT NULL REFERENCES cantrips(id) ON DELETE CASCADE,
                    key VARCHAR(256) NOT NULL,
                    value_json TEXT DEFAULT '' NOT NULL,
                    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
                );
                CREATE INDEX IF NOT EXISTS ix_cantrip_data_user_cantrip ON cantrip_data (user_id, cantrip_id);
                CREATE UNIQUE INDEX IF NOT EXISTS uq_cantrip_data_key ON cantrip_data (user_id, cantrip_id, key);
            """,
            "postgresql": """
                CREATE TABLE IF NOT EXISTS cantrip_data (
                    id VARCHAR(36) PRIMARY KEY,
                    user_id VARCHAR(36) NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                    cantrip_id VARCHAR(36) NOT NULL REFERENCES cantrips(id) ON DELETE CASCADE,
                    key VARCHAR(256) NOT NULL,
                    value_json TEXT DEFAULT '' NOT NULL,
                    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
                );
                CREATE INDEX IF NOT EXISTS ix_cantrip_data_user_cantrip ON cantrip_data (user_id, cantrip_id);
                CREATE UNIQUE INDEX IF NOT EXISTS uq_cantrip_data_key ON cantrip_data (user_id, cantrip_id, key);
            """,
            "mysql": """
                CREATE TABLE IF NOT EXISTS cantrip_data (
                    id VARCHAR(36) PRIMARY KEY,
                    user_id VARCHAR(36) NOT NULL,
                    cantrip_id VARCHAR(36) NOT NULL,
                    `key` VARCHAR(256) NOT NULL,
                    value_json TEXT NOT NULL DEFAULT '',
                    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE,
                    FOREIGN KEY (cantrip_id) REFERENCES cantrips(id) ON DELETE CASCADE
                );
                CREATE INDEX ix_cantrip_data_user_cantrip ON cantrip_data (user_id, cantrip_id);
                CREATE UNIQUE INDEX uq_cantrip_data_key ON cantrip_data (user_id, cantrip_id, `key`);
            """,
        },
    ),
    (
        "030_add_endpoint_provider",
        """
        ALTER TABLE endpoints ADD COLUMN provider VARCHAR(32) DEFAULT '' NOT NULL;
        """,
    ),
    (
        "031_add_endpoint_default_model",
        """
        ALTER TABLE endpoints ADD COLUMN default_model VARCHAR(128) DEFAULT '' NOT NULL;
        """,
    ),
    (
        "032_create_skills_tables",
        """
        CREATE TABLE IF NOT EXISTS skills (
            id VARCHAR(36) PRIMARY KEY NOT NULL,
            user_id VARCHAR(36) NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            name VARCHAR(128) NOT NULL,
            description VARCHAR(512) NOT NULL DEFAULT '',
            content TEXT NOT NULL DEFAULT '',
            type VARCHAR(16) NOT NULL DEFAULT 'skill',
            created_at TIMESTAMP WITH TIME ZONE NOT NULL,
            updated_at TIMESTAMP WITH TIME ZONE NOT NULL
        );
        CREATE TABLE IF NOT EXISTS endpoint_skills (
            id VARCHAR(36) PRIMARY KEY NOT NULL,
            endpoint_id VARCHAR(36) NOT NULL REFERENCES endpoints(id) ON DELETE CASCADE,
            skill_id VARCHAR(36) NOT NULL REFERENCES skills(id) ON DELETE CASCADE,
            created_at TIMESTAMP WITH TIME ZONE NOT NULL,
            CONSTRAINT uq_endpoint_skill UNIQUE (endpoint_id, skill_id)
        );
        """,
    ),
    (
        "033_create_scenario_rules",
        """
        CREATE TABLE IF NOT EXISTS scenario_rules (
            id VARCHAR(36) PRIMARY KEY NOT NULL,
            user_id VARCHAR(36) NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            name VARCHAR(128) NOT NULL,
            token_threshold INTEGER NOT NULL DEFAULT 2000,
            fire_position VARCHAR(16) NOT NULL DEFAULT 'pre',
            endpoint_id VARCHAR(36) REFERENCES endpoints(id) ON DELETE SET NULL,
            model VARCHAR(128) NOT NULL DEFAULT '',
            prompt TEXT NOT NULL DEFAULT '',
            is_active BOOLEAN NOT NULL DEFAULT 1,
            created_at TIMESTAMP WITH TIME ZONE NOT NULL
        );
        """,
    ),
    (
        "034_add_repo_local_global",
        """
        ALTER TABLE linked_repos ADD COLUMN is_local BOOLEAN DEFAULT FALSE NOT NULL;
        ALTER TABLE linked_repos ADD COLUMN is_global BOOLEAN DEFAULT FALSE NOT NULL;
        """,
    ),
    (
        "035_create_tag_groups",
        """
        CREATE TABLE IF NOT EXISTS tag_groups (
            id VARCHAR(36) PRIMARY KEY NOT NULL,
            user_id VARCHAR(36) NOT NULL,
            name VARCHAR(128) NOT NULL,
            tag VARCHAR(128) NOT NULL DEFAULT '',
            is_active BOOLEAN NOT NULL DEFAULT 0,
            created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
            updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
        );
        CREATE INDEX IF NOT EXISTS ix_tag_groups_user_id ON tag_groups (user_id);

        CREATE TABLE IF NOT EXISTS tag_group_members (
            id VARCHAR(36) PRIMARY KEY NOT NULL,
            group_id VARCHAR(36) NOT NULL,
            member_type VARCHAR(32) NOT NULL,
            member_id VARCHAR(36) NOT NULL,
            created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (group_id) REFERENCES tag_groups(id) ON DELETE CASCADE
        );
        CREATE INDEX IF NOT EXISTS ix_tag_group_members_group_id ON tag_group_members (group_id);
        """,
    ),
    (
        "036_add_content_size_limits",
        """
        ALTER TABLE admin_settings ADD COLUMN max_memory_size_mb INTEGER DEFAULT 50 NOT NULL;
        ALTER TABLE admin_settings ADD COLUMN max_script_size_kb INTEGER DEFAULT 50 NOT NULL;
        ALTER TABLE admin_settings ADD COLUMN max_rule_size_kb INTEGER DEFAULT 25 NOT NULL;
        ALTER TABLE admin_settings ADD COLUMN max_lorebook_size_kb INTEGER DEFAULT 500 NOT NULL;
        """,
    ),
    (
        "037_add_url_blocklist",
        """
        ALTER TABLE admin_settings ADD COLUMN url_blocklist TEXT DEFAULT '' NOT NULL;
        """,
    ),
    (
        "038_add_site_banner",
        """
        ALTER TABLE admin_settings ADD COLUMN site_banner TEXT DEFAULT '' NOT NULL;
        ALTER TABLE admin_settings ADD COLUMN site_banner_level VARCHAR(16) DEFAULT 'info' NOT NULL;
        """,
    ),
    (
        "039_add_backup_settings",
        """
        ALTER TABLE admin_settings ADD COLUMN backup_schedule_enabled BOOLEAN DEFAULT FALSE NOT NULL;
        ALTER TABLE admin_settings ADD COLUMN backup_schedule_days VARCHAR(32) DEFAULT '' NOT NULL;
        ALTER TABLE admin_settings ADD COLUMN backup_schedule_time VARCHAR(8) DEFAULT '03:00' NOT NULL;
        ALTER TABLE admin_settings ADD COLUMN backup_retention_count INTEGER DEFAULT 7 NOT NULL;
        ALTER TABLE admin_settings ADD COLUMN backup_dir VARCHAR(512) DEFAULT '' NOT NULL;
        """,
    ),
    (
        "040_create_backup_runs_table",
        {
            "sqlite": """
                CREATE TABLE IF NOT EXISTS backup_runs (
                    id VARCHAR(36) PRIMARY KEY,
                    triggered_by VARCHAR(16) NOT NULL,
                    status VARCHAR(16) NOT NULL,
                    file_path TEXT DEFAULT '' NOT NULL,
                    size_bytes INTEGER DEFAULT 0 NOT NULL,
                    error_message TEXT DEFAULT '' NOT NULL,
                    started_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    completed_at TIMESTAMP
                );
                CREATE INDEX IF NOT EXISTS ix_backup_runs_started_at ON backup_runs (started_at);
            """,
            "postgresql": """
                CREATE TABLE IF NOT EXISTS backup_runs (
                    id VARCHAR(36) PRIMARY KEY,
                    triggered_by VARCHAR(16) NOT NULL,
                    status VARCHAR(16) NOT NULL,
                    file_path TEXT DEFAULT '' NOT NULL,
                    size_bytes INTEGER DEFAULT 0 NOT NULL,
                    error_message TEXT DEFAULT '' NOT NULL,
                    started_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    completed_at TIMESTAMP
                );
                CREATE INDEX IF NOT EXISTS ix_backup_runs_started_at ON backup_runs (started_at);
            """,
            "mysql": """
                CREATE TABLE IF NOT EXISTS backup_runs (
                    id VARCHAR(36) PRIMARY KEY,
                    triggered_by VARCHAR(16) NOT NULL,
                    status VARCHAR(16) NOT NULL,
                    file_path TEXT NOT NULL,
                    size_bytes INTEGER NOT NULL DEFAULT 0,
                    error_message TEXT NOT NULL,
                    started_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    completed_at TIMESTAMP NULL
                );
                CREATE INDEX ix_backup_runs_started_at ON backup_runs (started_at);
            """,
        },
    ),
    (
        "041_endpoint_tagging_failover",
        """
        ALTER TABLE endpoints ADD COLUMN role_tag VARCHAR(32) DEFAULT 'default' NOT NULL;
        ALTER TABLE endpoints ADD COLUMN priority INTEGER DEFAULT 1 NOT NULL;
        ALTER TABLE endpoints ADD COLUMN custom_tag VARCHAR(64) DEFAULT '' NOT NULL;
        ALTER TABLE map_stages ADD COLUMN endpoint_tag VARCHAR(32) DEFAULT '' NOT NULL;
        """,
    ),
    (
        # skills.budget_weight was added to app/models/skill.py in 0.18.0 without a
        # migration.  The skills table is created by 032, which shipped in 0.15.x, so
        # create_all skips it and every pre-0.18.0 database is missing the column --
        # breaking every skills query with "no such column: skills.budget_weight".
        # Matches the REAL/1.0 shape used for cantrips and lorebooks in 017.
        "042_add_skill_budget_weight",
        """
        ALTER TABLE skills ADD COLUMN budget_weight REAL DEFAULT 1.0 NOT NULL;
        """,
    ),
    (
        # Resource provenance, so installing a map can tell "I already have this
        # cantrip" from "this is a new one".  source_url is the normalized repo
        # location: repo_id is a local UUID and is CASCADE-deleted when a repo is
        # unlinked, so identity cannot rest on it.  content_hash is filled lazily
        # by the matcher -- raw SQL cannot hash -- and backfilled to "" here.
        "043_installed_item_provenance",
        """
        ALTER TABLE installed_items ADD COLUMN source_url TEXT DEFAULT '' NOT NULL;
        ALTER TABLE installed_items ADD COLUMN content_hash VARCHAR(80) DEFAULT '' NOT NULL;
        ALTER TABLE installed_items ADD COLUMN parent_item_id VARCHAR(36) DEFAULT '' NOT NULL;
        ALTER TABLE installed_items ADD COLUMN link_mode VARCHAR(16) DEFAULT 'embedded' NOT NULL;
        UPDATE installed_items SET source_url = (
            SELECT linked_repos.url FROM linked_repos
            WHERE linked_repos.id = installed_items.repo_id
        ) WHERE repo_id IS NOT NULL AND source_url = '';
        UPDATE installed_items SET source_url = '' WHERE source_url IS NULL;
        CREATE INDEX IF NOT EXISTS ix_installed_items_origin
            ON installed_items (user_id, source_url, file_path);
        """,
    ),
    (
        # Phase 22.  Two admin caps for the debug store: how many runs a user may
        # pin against the rolling retention prune, and the ceiling on a single
        # serialized exchange now that reasoning is no longer truncated.
        "044_add_debug_caps",
        """
        ALTER TABLE admin_settings ADD COLUMN max_saved_debug_runs INTEGER DEFAULT 10 NOT NULL;
        ALTER TABLE admin_settings ADD COLUMN max_debug_exchange_kb INTEGER DEFAULT 512 NOT NULL;
        """,
    ),
    (
        # Phase 22.  A saved run is exempt from the rolling prune and from Clear
        # All, so a comparison baseline cannot be evicted mid-comparison.
        # saved_at is nullable on purpose: it records when the user pinned the
        # run, which is not the same instant the run happened.
        "045_debug_exchange_saved",
        {
            "sqlite": """
            ALTER TABLE debug_exchanges ADD COLUMN saved BOOLEAN DEFAULT 0 NOT NULL;
            ALTER TABLE debug_exchanges ADD COLUMN label VARCHAR(128) DEFAULT '' NOT NULL;
            ALTER TABLE debug_exchanges ADD COLUMN saved_at TIMESTAMP NULL;
            CREATE INDEX IF NOT EXISTS ix_debug_exchanges_saved
                ON debug_exchanges (user_id, saved);
            """,
            "postgresql": """
            ALTER TABLE debug_exchanges ADD COLUMN saved BOOLEAN DEFAULT FALSE NOT NULL;
            ALTER TABLE debug_exchanges ADD COLUMN label VARCHAR(128) DEFAULT '' NOT NULL;
            ALTER TABLE debug_exchanges ADD COLUMN saved_at TIMESTAMP NULL;
            CREATE INDEX IF NOT EXISTS ix_debug_exchanges_saved
                ON debug_exchanges (user_id, saved);
            """,
            "mysql": """
            ALTER TABLE debug_exchanges ADD COLUMN saved BOOLEAN DEFAULT 0 NOT NULL;
            ALTER TABLE debug_exchanges ADD COLUMN label VARCHAR(128) DEFAULT '' NOT NULL;
            ALTER TABLE debug_exchanges ADD COLUMN saved_at TIMESTAMP NULL;
            CREATE INDEX ix_debug_exchanges_saved ON debug_exchanges (user_id, saved);
            """,
        },
    ),
    (
        # Phase 22b.  A sandbox is a forked copy of one request that can be
        # re-fired from inside GitInTheVan.  sandbox_chat_id is its own
        # conversation id: the forked memories, chat data and summary are keyed
        # to it, so repeated runs accumulate there and never touch the
        # conversation the sandbox was made from.
        "046_create_debug_sandboxes",
        {
            "sqlite": """
            CREATE TABLE IF NOT EXISTS debug_sandboxes (
                id VARCHAR(36) PRIMARY KEY,
                user_id VARCHAR(36) NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                name VARCHAR(128) DEFAULT '' NOT NULL,
                source_exchange_id VARCHAR(36) DEFAULT '' NOT NULL,
                source_chat_id VARCHAR(256) DEFAULT '' NOT NULL,
                sandbox_chat_id VARCHAR(256) DEFAULT '' NOT NULL,
                messages TEXT DEFAULT '[]' NOT NULL,
                model VARCHAR(128) DEFAULT '' NOT NULL,
                run_count INTEGER DEFAULT 0 NOT NULL,
                last_run_at TIMESTAMP NULL,
                created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
            );
            CREATE INDEX IF NOT EXISTS ix_debug_sandboxes_user_id
                ON debug_sandboxes (user_id);
            CREATE INDEX IF NOT EXISTS ix_debug_sandboxes_chat
                ON debug_sandboxes (sandbox_chat_id);
            """,
            "postgresql": """
            CREATE TABLE IF NOT EXISTS debug_sandboxes (
                id VARCHAR(36) PRIMARY KEY,
                user_id VARCHAR(36) NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                name VARCHAR(128) DEFAULT '' NOT NULL,
                source_exchange_id VARCHAR(36) DEFAULT '' NOT NULL,
                source_chat_id VARCHAR(256) DEFAULT '' NOT NULL,
                sandbox_chat_id VARCHAR(256) DEFAULT '' NOT NULL,
                messages TEXT DEFAULT '[]' NOT NULL,
                model VARCHAR(128) DEFAULT '' NOT NULL,
                run_count INTEGER DEFAULT 0 NOT NULL,
                last_run_at TIMESTAMP NULL,
                created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
            );
            CREATE INDEX IF NOT EXISTS ix_debug_sandboxes_user_id
                ON debug_sandboxes (user_id);
            CREATE INDEX IF NOT EXISTS ix_debug_sandboxes_chat
                ON debug_sandboxes (sandbox_chat_id);
            """,
            "mysql": """
            CREATE TABLE IF NOT EXISTS debug_sandboxes (
                id VARCHAR(36) PRIMARY KEY,
                user_id VARCHAR(36) NOT NULL,
                name VARCHAR(128) DEFAULT '' NOT NULL,
                source_exchange_id VARCHAR(36) DEFAULT '' NOT NULL,
                source_chat_id VARCHAR(256) DEFAULT '' NOT NULL,
                sandbox_chat_id VARCHAR(256) DEFAULT '' NOT NULL,
                messages TEXT NOT NULL,
                model VARCHAR(128) DEFAULT '' NOT NULL,
                run_count INTEGER DEFAULT 0 NOT NULL,
                last_run_at TIMESTAMP NULL,
                created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
            );
            CREATE INDEX ix_debug_sandboxes_user_id ON debug_sandboxes (user_id);
            CREATE INDEX ix_debug_sandboxes_chat ON debug_sandboxes (sandbox_chat_id);
            """,
        },
    ),
    # Phase 23: layered LLM parameters. One JSON-array column per scope that can
    # already name a model, plus a curated per-endpoint model list to hang
    # per-model parameters on. `map_stages` gets two, because a stage names both
    # a generation model and a verification model.
    #
    # Written as a plain string rather than a dialect dict, matching the six
    # existing `ADD COLUMN ... TEXT DEFAULT '' NOT NULL` migrations (142, 192,
    # 193, 268, 578, 584, 670). MariaDB 10.2+ accepts a literal default on TEXT;
    # stock MySQL does not, which is why 046 dropped the default in its own
    # mysql variant. If this is ever run against stock MySQL and rejected, split
    # it into a dialect dict whose mysql variant omits the DEFAULT -- parse_params
    # already treats NULL as an empty list.
    (
        "047_llm_parameters",
        """
        ALTER TABLE endpoints ADD COLUMN parameters_json TEXT DEFAULT '[]' NOT NULL;
        ALTER TABLE verification_rules ADD COLUMN parameters_json TEXT DEFAULT '[]' NOT NULL;
        ALTER TABLE scenario_rules ADD COLUMN parameters_json TEXT DEFAULT '[]' NOT NULL;
        ALTER TABLE map_stages ADD COLUMN parameters_json TEXT DEFAULT '[]' NOT NULL;
        ALTER TABLE map_stages ADD COLUMN verification_parameters_json TEXT DEFAULT '[]' NOT NULL;
        ALTER TABLE user_settings ADD COLUMN parameters_json TEXT DEFAULT '[]' NOT NULL;
        ALTER TABLE user_settings ADD COLUMN verification_parameters_json TEXT DEFAULT '[]' NOT NULL;
        ALTER TABLE user_settings ADD COLUMN summarization_parameters_json TEXT DEFAULT '[]' NOT NULL;
        """,
    ),
    (
        "048_create_endpoint_models",
        {
            "sqlite": """
            CREATE TABLE IF NOT EXISTS endpoint_models (
                id VARCHAR(36) PRIMARY KEY,
                endpoint_id VARCHAR(36) NOT NULL REFERENCES endpoints(id) ON DELETE CASCADE,
                name VARCHAR(128) NOT NULL,
                description VARCHAR(512) DEFAULT '' NOT NULL,
                sort_order INTEGER DEFAULT 0 NOT NULL,
                parameters_json TEXT DEFAULT '[]' NOT NULL,
                created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
            );
            CREATE INDEX IF NOT EXISTS ix_endpoint_models_endpoint_id
                ON endpoint_models (endpoint_id);
            """,
            "postgresql": """
            CREATE TABLE IF NOT EXISTS endpoint_models (
                id VARCHAR(36) PRIMARY KEY,
                endpoint_id VARCHAR(36) NOT NULL REFERENCES endpoints(id) ON DELETE CASCADE,
                name VARCHAR(128) NOT NULL,
                description VARCHAR(512) DEFAULT '' NOT NULL,
                sort_order INTEGER DEFAULT 0 NOT NULL,
                parameters_json TEXT DEFAULT '[]' NOT NULL,
                created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
            );
            CREATE INDEX IF NOT EXISTS ix_endpoint_models_endpoint_id
                ON endpoint_models (endpoint_id);
            """,
            "mysql": """
            CREATE TABLE IF NOT EXISTS endpoint_models (
                id VARCHAR(36) PRIMARY KEY,
                endpoint_id VARCHAR(36) NOT NULL,
                name VARCHAR(128) NOT NULL,
                description VARCHAR(512) DEFAULT '' NOT NULL,
                sort_order INTEGER DEFAULT 0 NOT NULL,
                parameters_json TEXT NOT NULL,
                created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (endpoint_id) REFERENCES endpoints(id) ON DELETE CASCADE
            );
            CREATE INDEX ix_endpoint_models_endpoint_id ON endpoint_models (endpoint_id);
            """,
        },
    ),
    # Phase 26a. The Assistant Pane's only state: every message, tool call and
    # pending confirmation is committed to this row before its SSE event is
    # emitted. See app.models.assistant_conversation.AssistantConversation.
    (
        "049_create_assistant_conversations",
        {
            "sqlite": """
            CREATE TABLE IF NOT EXISTS assistant_conversations (
                id VARCHAR(36) PRIMARY KEY,
                user_id VARCHAR(36) NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                title VARCHAR(200) DEFAULT '' NOT NULL,
                messages_json TEXT DEFAULT '[]' NOT NULL,
                compaction_json TEXT DEFAULT '' NOT NULL,
                pending_json TEXT DEFAULT '' NOT NULL,
                session_allows_json TEXT DEFAULT '[]' NOT NULL,
                last_route VARCHAR(512) DEFAULT '' NOT NULL,
                yolo BOOLEAN DEFAULT 0 NOT NULL,
                saved BOOLEAN DEFAULT 0 NOT NULL,
                prompt_tokens INTEGER DEFAULT 0 NOT NULL,
                completion_tokens INTEGER DEFAULT 0 NOT NULL,
                llm_calls INTEGER DEFAULT 0 NOT NULL,
                tool_calls INTEGER DEFAULT 0 NOT NULL,
                created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
            );
            CREATE INDEX IF NOT EXISTS ix_assistant_conversations_user_id
                ON assistant_conversations (user_id);
            """,
            "postgresql": """
            CREATE TABLE IF NOT EXISTS assistant_conversations (
                id VARCHAR(36) PRIMARY KEY,
                user_id VARCHAR(36) NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                title VARCHAR(200) DEFAULT '' NOT NULL,
                messages_json TEXT DEFAULT '[]' NOT NULL,
                compaction_json TEXT DEFAULT '' NOT NULL,
                pending_json TEXT DEFAULT '' NOT NULL,
                session_allows_json TEXT DEFAULT '[]' NOT NULL,
                last_route VARCHAR(512) DEFAULT '' NOT NULL,
                yolo BOOLEAN DEFAULT FALSE NOT NULL,
                saved BOOLEAN DEFAULT FALSE NOT NULL,
                prompt_tokens INTEGER DEFAULT 0 NOT NULL,
                completion_tokens INTEGER DEFAULT 0 NOT NULL,
                llm_calls INTEGER DEFAULT 0 NOT NULL,
                tool_calls INTEGER DEFAULT 0 NOT NULL,
                created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
            );
            CREATE INDEX IF NOT EXISTS ix_assistant_conversations_user_id
                ON assistant_conversations (user_id);
            """,
            "mysql": """
            CREATE TABLE IF NOT EXISTS assistant_conversations (
                id VARCHAR(36) PRIMARY KEY,
                user_id VARCHAR(36) NOT NULL,
                title VARCHAR(200) DEFAULT '' NOT NULL,
                messages_json TEXT NOT NULL,
                compaction_json TEXT NOT NULL,
                pending_json TEXT NOT NULL,
                session_allows_json TEXT NOT NULL,
                last_route VARCHAR(512) DEFAULT '' NOT NULL,
                yolo BOOLEAN DEFAULT 0 NOT NULL,
                saved BOOLEAN DEFAULT 0 NOT NULL,
                prompt_tokens INTEGER DEFAULT 0 NOT NULL,
                completion_tokens INTEGER DEFAULT 0 NOT NULL,
                llm_calls INTEGER DEFAULT 0 NOT NULL,
                tool_calls INTEGER DEFAULT 0 NOT NULL,
                created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
            );
            CREATE INDEX ix_assistant_conversations_user_id ON assistant_conversations (user_id);
            """,
        },
    ),
    # Phase 26a. Assistant endpoint/model/permission choice per user, and the
    # admin caps/flags that gate the pane. Written as plain strings, matching
    # the existing precedent for ALTER TABLE ADD COLUMN of these same shapes
    # (BOOLEAN DEFAULT 0 NOT NULL: 039; TEXT DEFAULT '...' NOT NULL: 047).
    (
        "050_assistant_settings",
        """
        ALTER TABLE user_settings ADD COLUMN assistant_endpoint_id VARCHAR(36);
        ALTER TABLE user_settings ADD COLUMN assistant_model VARCHAR(128) DEFAULT '' NOT NULL;
        ALTER TABLE user_settings ADD COLUMN assistant_parameters_json TEXT DEFAULT '[]' NOT NULL;
        ALTER TABLE user_settings ADD COLUMN assistant_permissions_json TEXT DEFAULT '{}' NOT NULL;
        ALTER TABLE user_settings ADD COLUMN assistant_context_tokens INTEGER DEFAULT 64000 NOT NULL;
        ALTER TABLE admin_settings ADD COLUMN assistant_enabled BOOLEAN DEFAULT TRUE NOT NULL;
        ALTER TABLE admin_settings ADD COLUMN assistant_admin_reads_enabled BOOLEAN DEFAULT FALSE NOT NULL;
        ALTER TABLE admin_settings ADD COLUMN assistant_packs_enabled BOOLEAN DEFAULT FALSE NOT NULL;
        ALTER TABLE admin_settings ADD COLUMN max_assistant_tool_calls_per_turn INTEGER DEFAULT 16 NOT NULL;
        ALTER TABLE admin_settings ADD COLUMN max_assistant_conversations INTEGER DEFAULT 20 NOT NULL;
        ALTER TABLE admin_settings ADD COLUMN max_assistant_tool_result_kb INTEGER DEFAULT 32 NOT NULL;
        """,
    ),
    # Phase 25. Per-object version history.  resource_id carries no foreign key
    # on purpose: the snapshot taken immediately before a delete is the one the
    # user needs afterwards, so it has to outlive the row it describes.
    # See app.models.resource_snapshot.ResourceSnapshot.
    (
        "051_create_resource_snapshots",
        {
            "sqlite": """
            CREATE TABLE IF NOT EXISTS resource_snapshots (
                id VARCHAR(36) PRIMARY KEY,
                user_id VARCHAR(36) NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                resource_type VARCHAR(32) DEFAULT '' NOT NULL,
                resource_id VARCHAR(36) DEFAULT '' NOT NULL,
                resource_name VARCHAR(128) DEFAULT '' NOT NULL,
                content_hash VARCHAR(71) DEFAULT '' NOT NULL,
                content_json TEXT DEFAULT '{}' NOT NULL,
                source VARCHAR(16) DEFAULT 'pre_edit' NOT NULL,
                label VARCHAR(128) DEFAULT '' NOT NULL,
                created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
            );
            CREATE INDEX IF NOT EXISTS ix_resource_snapshots_user_id
                ON resource_snapshots (user_id);
            CREATE INDEX IF NOT EXISTS ix_resource_snapshots_resource_id
                ON resource_snapshots (resource_id);
            """,
            "postgresql": """
            CREATE TABLE IF NOT EXISTS resource_snapshots (
                id VARCHAR(36) PRIMARY KEY,
                user_id VARCHAR(36) NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                resource_type VARCHAR(32) DEFAULT '' NOT NULL,
                resource_id VARCHAR(36) DEFAULT '' NOT NULL,
                resource_name VARCHAR(128) DEFAULT '' NOT NULL,
                content_hash VARCHAR(71) DEFAULT '' NOT NULL,
                content_json TEXT DEFAULT '{}' NOT NULL,
                source VARCHAR(16) DEFAULT 'pre_edit' NOT NULL,
                label VARCHAR(128) DEFAULT '' NOT NULL,
                created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
            );
            CREATE INDEX IF NOT EXISTS ix_resource_snapshots_user_id
                ON resource_snapshots (user_id);
            CREATE INDEX IF NOT EXISTS ix_resource_snapshots_resource_id
                ON resource_snapshots (resource_id);
            """,
            "mysql": """
            CREATE TABLE IF NOT EXISTS resource_snapshots (
                id VARCHAR(36) PRIMARY KEY,
                user_id VARCHAR(36) NOT NULL,
                resource_type VARCHAR(32) DEFAULT '' NOT NULL,
                resource_id VARCHAR(36) DEFAULT '' NOT NULL,
                resource_name VARCHAR(128) DEFAULT '' NOT NULL,
                content_hash VARCHAR(71) DEFAULT '' NOT NULL,
                content_json TEXT NOT NULL,
                source VARCHAR(16) DEFAULT 'pre_edit' NOT NULL,
                label VARCHAR(128) DEFAULT '' NOT NULL,
                created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
            );
            CREATE INDEX ix_resource_snapshots_user_id ON resource_snapshots (user_id);
            CREATE INDEX ix_resource_snapshots_resource_id ON resource_snapshots (resource_id);
            """,
        },
    ),
    # Phase 25. How many snapshots one object keeps before the oldest pre_edit
    # ones are pruned.  Manual snapshots are never pruned, so this is a floor on
    # automatic history, not a hard ceiling on the table.
    (
        "052_snapshot_caps",
        """
        ALTER TABLE admin_settings ADD COLUMN max_snapshots_per_object INTEGER DEFAULT 20 NOT NULL;
        """,
    ),
    # 0.29.0: response-side stages (pre/post-navigator cantrips, forbidden
    # words) run on buffered streaming responses. Default on -- a configured
    # check should actually run, and the stream is already buffered for
    # <memstore> extraction so the marginal cost is the checks themselves.
    (
        "053_streaming_post_processing",
        """
        ALTER TABLE user_settings ADD COLUMN streaming_post_processing_enabled BOOLEAN DEFAULT TRUE NOT NULL;
        """,
    ),
    # 0.31.0. Token metrics tracking: per-object prompt deltas and per-call LLM
    # metrics, plus the admin retention cap. (chat_id, object_type, object_id)
    # on the prompt table is a lookup index, never a unique key -- the same
    # object fires once per matching request. See app/models/metrics.py.
    (
        "054_metrics_tables",
        {
            "sqlite": """
            CREATE TABLE IF NOT EXISTS prompt_object_metrics (
                id VARCHAR(36) PRIMARY KEY,
                user_id VARCHAR(36) NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                chat_id VARCHAR(64) DEFAULT '' NOT NULL,
                object_type VARCHAR(32) DEFAULT '' NOT NULL,
                object_id VARCHAR(64) DEFAULT '' NOT NULL,
                parent_id VARCHAR(64) DEFAULT '' NOT NULL,
                pre_tokens INTEGER DEFAULT 0 NOT NULL,
                post_tokens INTEGER DEFAULT 0 NOT NULL,
                difference INTEGER DEFAULT 0 NOT NULL,
                context VARCHAR(16) DEFAULT 'live' NOT NULL,
                is_retry BOOLEAN DEFAULT FALSE NOT NULL,
                created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
            );
            CREATE INDEX IF NOT EXISTS ix_prompt_object_metrics_lookup
                ON prompt_object_metrics (chat_id, object_type, object_id);
            CREATE INDEX IF NOT EXISTS ix_prompt_object_metrics_user_created
                ON prompt_object_metrics (user_id, created_at);
            CREATE TABLE IF NOT EXISTS llm_call_metrics (
                id VARCHAR(36) PRIMARY KEY,
                user_id VARCHAR(36) NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                chat_id VARCHAR(64) DEFAULT '' NOT NULL,
                purpose VARCHAR(32) DEFAULT '' NOT NULL,
                endpoint_id VARCHAR(36) DEFAULT '' NOT NULL,
                endpoint_name VARCHAR(128) DEFAULT '' NOT NULL,
                model VARCHAR(128) DEFAULT '' NOT NULL,
                status_code INTEGER,
                latency_ms FLOAT DEFAULT 0 NOT NULL,
                failover_attempt INTEGER DEFAULT 0 NOT NULL,
                prompt_tokens INTEGER,
                completion_tokens INTEGER,
                reasoning_tokens INTEGER,
                tokens_source VARCHAR(16) DEFAULT '' NOT NULL,
                rule_id VARCHAR(36) DEFAULT '' NOT NULL,
                context VARCHAR(16) DEFAULT 'live' NOT NULL,
                is_retry BOOLEAN DEFAULT FALSE NOT NULL,
                created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
            );
            CREATE INDEX IF NOT EXISTS ix_llm_call_metrics_user_created
                ON llm_call_metrics (user_id, created_at);
            CREATE INDEX IF NOT EXISTS ix_llm_call_metrics_chat
                ON llm_call_metrics (chat_id);
            ALTER TABLE admin_settings ADD COLUMN metrics_retention_days INTEGER DEFAULT 30 NOT NULL;
            """,
            "postgresql": """
            CREATE TABLE IF NOT EXISTS prompt_object_metrics (
                id VARCHAR(36) PRIMARY KEY,
                user_id VARCHAR(36) NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                chat_id VARCHAR(64) DEFAULT '' NOT NULL,
                object_type VARCHAR(32) DEFAULT '' NOT NULL,
                object_id VARCHAR(64) DEFAULT '' NOT NULL,
                parent_id VARCHAR(64) DEFAULT '' NOT NULL,
                pre_tokens INTEGER DEFAULT 0 NOT NULL,
                post_tokens INTEGER DEFAULT 0 NOT NULL,
                difference INTEGER DEFAULT 0 NOT NULL,
                context VARCHAR(16) DEFAULT 'live' NOT NULL,
                is_retry BOOLEAN DEFAULT FALSE NOT NULL,
                created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
            );
            CREATE INDEX IF NOT EXISTS ix_prompt_object_metrics_lookup
                ON prompt_object_metrics (chat_id, object_type, object_id);
            CREATE INDEX IF NOT EXISTS ix_prompt_object_metrics_user_created
                ON prompt_object_metrics (user_id, created_at);
            CREATE TABLE IF NOT EXISTS llm_call_metrics (
                id VARCHAR(36) PRIMARY KEY,
                user_id VARCHAR(36) NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                chat_id VARCHAR(64) DEFAULT '' NOT NULL,
                purpose VARCHAR(32) DEFAULT '' NOT NULL,
                endpoint_id VARCHAR(36) DEFAULT '' NOT NULL,
                endpoint_name VARCHAR(128) DEFAULT '' NOT NULL,
                model VARCHAR(128) DEFAULT '' NOT NULL,
                status_code INTEGER,
                latency_ms FLOAT DEFAULT 0 NOT NULL,
                failover_attempt INTEGER DEFAULT 0 NOT NULL,
                prompt_tokens INTEGER,
                completion_tokens INTEGER,
                reasoning_tokens INTEGER,
                tokens_source VARCHAR(16) DEFAULT '' NOT NULL,
                rule_id VARCHAR(36) DEFAULT '' NOT NULL,
                context VARCHAR(16) DEFAULT 'live' NOT NULL,
                is_retry BOOLEAN DEFAULT FALSE NOT NULL,
                created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
            );
            CREATE INDEX IF NOT EXISTS ix_llm_call_metrics_user_created
                ON llm_call_metrics (user_id, created_at);
            CREATE INDEX IF NOT EXISTS ix_llm_call_metrics_chat
                ON llm_call_metrics (chat_id);
            ALTER TABLE admin_settings ADD COLUMN metrics_retention_days INTEGER DEFAULT 30 NOT NULL;
            """,
            "mysql": """
            CREATE TABLE IF NOT EXISTS prompt_object_metrics (
                id VARCHAR(36) PRIMARY KEY,
                user_id VARCHAR(36) NOT NULL,
                chat_id VARCHAR(64) DEFAULT '' NOT NULL,
                object_type VARCHAR(32) DEFAULT '' NOT NULL,
                object_id VARCHAR(64) DEFAULT '' NOT NULL,
                parent_id VARCHAR(64) DEFAULT '' NOT NULL,
                pre_tokens INTEGER DEFAULT 0 NOT NULL,
                post_tokens INTEGER DEFAULT 0 NOT NULL,
                difference INTEGER DEFAULT 0 NOT NULL,
                context VARCHAR(16) DEFAULT 'live' NOT NULL,
                is_retry BOOLEAN DEFAULT FALSE NOT NULL,
                created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
            );
            CREATE INDEX ix_prompt_object_metrics_lookup
                ON prompt_object_metrics (chat_id, object_type, object_id);
            CREATE INDEX ix_prompt_object_metrics_user_created
                ON prompt_object_metrics (user_id, created_at);
            CREATE TABLE IF NOT EXISTS llm_call_metrics (
                id VARCHAR(36) PRIMARY KEY,
                user_id VARCHAR(36) NOT NULL,
                chat_id VARCHAR(64) DEFAULT '' NOT NULL,
                purpose VARCHAR(32) DEFAULT '' NOT NULL,
                endpoint_id VARCHAR(36) DEFAULT '' NOT NULL,
                endpoint_name VARCHAR(128) DEFAULT '' NOT NULL,
                model VARCHAR(128) DEFAULT '' NOT NULL,
                status_code INTEGER,
                latency_ms FLOAT DEFAULT 0 NOT NULL,
                failover_attempt INTEGER DEFAULT 0 NOT NULL,
                prompt_tokens INTEGER,
                completion_tokens INTEGER,
                reasoning_tokens INTEGER,
                tokens_source VARCHAR(16) DEFAULT '' NOT NULL,
                rule_id VARCHAR(36) DEFAULT '' NOT NULL,
                context VARCHAR(16) DEFAULT 'live' NOT NULL,
                is_retry BOOLEAN DEFAULT FALSE NOT NULL,
                created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
            );
            CREATE INDEX ix_llm_call_metrics_user_created
                ON llm_call_metrics (user_id, created_at);
            CREATE INDEX ix_llm_call_metrics_chat
                ON llm_call_metrics (chat_id);
            ALTER TABLE admin_settings ADD COLUMN metrics_retention_days INTEGER DEFAULT 30 NOT NULL;
            """,
        },
    ),
    # 0.32.0. Phase 29: Chat Lexicon & Cantrip Drafts. Conversation bindings
    # (fifth activation source -- one lexicon lorebook per chat, see
    # app/models/conversation_lorebook_binding.py), the cantrip draft queue,
    # the lexicon settings block and the doubly-gated auto-install flags.
    (
        "055_phase29_lexicon_and_drafts",
        {
            "sqlite": """
            CREATE TABLE IF NOT EXISTS conversation_lorebook_bindings (
                id VARCHAR(36) PRIMARY KEY,
                user_id VARCHAR(36) NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                conversation_id VARCHAR(256) NOT NULL,
                identity_source VARCHAR(16) DEFAULT 'rolling_hash' NOT NULL,
                lorebook_id VARCHAR(36) NOT NULL REFERENCES lorebooks(id) ON DELETE CASCADE,
                created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
                UNIQUE (user_id, conversation_id)
            );
            CREATE INDEX IF NOT EXISTS ix_conversation_lorebook_bindings_user_id
                ON conversation_lorebook_bindings (user_id);
            CREATE INDEX IF NOT EXISTS ix_conversation_lorebook_bindings_conversation_id
                ON conversation_lorebook_bindings (conversation_id);
            CREATE TABLE IF NOT EXISTS cantrip_requests (
                id VARCHAR(36) PRIMARY KEY,
                user_id VARCHAR(36) NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                conversation_id VARCHAR(256) DEFAULT '' NOT NULL,
                request_text TEXT DEFAULT '' NOT NULL,
                context_text TEXT DEFAULT '' NOT NULL,
                status VARCHAR(16) DEFAULT 'pending' NOT NULL,
                outcome_note TEXT DEFAULT '' NOT NULL,
                created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
            );
            CREATE INDEX IF NOT EXISTS ix_cantrip_requests_user_status
                ON cantrip_requests (user_id, status);
            ALTER TABLE user_settings ADD COLUMN lexicon_enabled BOOLEAN DEFAULT TRUE NOT NULL;
            ALTER TABLE user_settings ADD COLUMN lexicon_endpoint_id VARCHAR(36);
            ALTER TABLE user_settings ADD COLUMN lexicon_parameters_json TEXT DEFAULT '[]' NOT NULL;
            ALTER TABLE user_settings ADD COLUMN cantrip_auto_install_enabled BOOLEAN DEFAULT FALSE NOT NULL;
            ALTER TABLE admin_settings ADD COLUMN assistant_cantrip_auto_install_allowed BOOLEAN DEFAULT FALSE NOT NULL;
            """,
            "postgresql": """
            CREATE TABLE IF NOT EXISTS conversation_lorebook_bindings (
                id VARCHAR(36) PRIMARY KEY,
                user_id VARCHAR(36) NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                conversation_id VARCHAR(256) NOT NULL,
                identity_source VARCHAR(16) DEFAULT 'rolling_hash' NOT NULL,
                lorebook_id VARCHAR(36) NOT NULL REFERENCES lorebooks(id) ON DELETE CASCADE,
                created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
                UNIQUE (user_id, conversation_id)
            );
            CREATE INDEX IF NOT EXISTS ix_conversation_lorebook_bindings_user_id
                ON conversation_lorebook_bindings (user_id);
            CREATE INDEX IF NOT EXISTS ix_conversation_lorebook_bindings_conversation_id
                ON conversation_lorebook_bindings (conversation_id);
            CREATE TABLE IF NOT EXISTS cantrip_requests (
                id VARCHAR(36) PRIMARY KEY,
                user_id VARCHAR(36) NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                conversation_id VARCHAR(256) DEFAULT '' NOT NULL,
                request_text TEXT DEFAULT '' NOT NULL,
                context_text TEXT DEFAULT '' NOT NULL,
                status VARCHAR(16) DEFAULT 'pending' NOT NULL,
                outcome_note TEXT DEFAULT '' NOT NULL,
                created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
            );
            CREATE INDEX IF NOT EXISTS ix_cantrip_requests_user_status
                ON cantrip_requests (user_id, status);
            ALTER TABLE user_settings ADD COLUMN lexicon_enabled BOOLEAN DEFAULT TRUE NOT NULL;
            ALTER TABLE user_settings ADD COLUMN lexicon_endpoint_id VARCHAR(36);
            ALTER TABLE user_settings ADD COLUMN lexicon_parameters_json TEXT DEFAULT '[]' NOT NULL;
            ALTER TABLE user_settings ADD COLUMN cantrip_auto_install_enabled BOOLEAN DEFAULT FALSE NOT NULL;
            ALTER TABLE admin_settings ADD COLUMN assistant_cantrip_auto_install_allowed BOOLEAN DEFAULT FALSE NOT NULL;
            """,
            "mysql": """
            CREATE TABLE IF NOT EXISTS conversation_lorebook_bindings (
                id VARCHAR(36) PRIMARY KEY,
                user_id VARCHAR(36) NOT NULL,
                conversation_id VARCHAR(256) NOT NULL,
                identity_source VARCHAR(16) DEFAULT 'rolling_hash' NOT NULL,
                lorebook_id VARCHAR(36) NOT NULL,
                created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
                UNIQUE (user_id, conversation_id),
                KEY ix_conversation_lorebook_bindings_user_id (user_id),
                KEY ix_conversation_lorebook_bindings_conversation_id (conversation_id),
                FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE,
                FOREIGN KEY (lorebook_id) REFERENCES lorebooks(id) ON DELETE CASCADE
            );
            CREATE TABLE IF NOT EXISTS cantrip_requests (
                id VARCHAR(36) PRIMARY KEY,
                user_id VARCHAR(36) NOT NULL,
                conversation_id VARCHAR(256) DEFAULT '' NOT NULL,
                request_text TEXT NOT NULL,
                context_text TEXT NOT NULL,
                status VARCHAR(16) DEFAULT 'pending' NOT NULL,
                outcome_note TEXT NOT NULL,
                created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
                KEY ix_cantrip_requests_user_status (user_id, status),
                FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
            );
            ALTER TABLE user_settings ADD COLUMN lexicon_enabled BOOLEAN DEFAULT TRUE NOT NULL;
            ALTER TABLE user_settings ADD COLUMN lexicon_endpoint_id VARCHAR(36);
            ALTER TABLE user_settings ADD COLUMN lexicon_parameters_json TEXT DEFAULT '[]' NOT NULL;
            ALTER TABLE user_settings ADD COLUMN cantrip_auto_install_enabled BOOLEAN DEFAULT FALSE NOT NULL;
            ALTER TABLE admin_settings ADD COLUMN assistant_cantrip_auto_install_allowed BOOLEAN DEFAULT FALSE NOT NULL;
            """,
        },    ),
    (
        "056_map_stage_base_prompt_and_condition",
        # Maps QoL (0.33.0): per-stage prompt isolation and skip condition.
        # Plain SQL, valid on all three dialects.
        """
        ALTER TABLE map_stages ADD COLUMN base_prompt_mode VARCHAR(16) DEFAULT 'full' NOT NULL;
        ALTER TABLE map_stages ADD COLUMN condition_json TEXT DEFAULT '' NOT NULL;
        """,
    ),
    (
        "057_lorebook_ordering_scan_depth_turn_counters",
        # Lorebook & Chat Context (0.35.0): inject-after-cantrips ordering,
        # per-book scan depth, and the monotonic per-conversation turn
        # counter. PostgreSQL needs TRUE/FALSE boolean defaults (no implicit
        # int-to-bool cast); MySQL declares its keys inline.
        {
            "sqlite": """
            ALTER TABLE lorebooks ADD COLUMN inject_after_cantrips BOOLEAN DEFAULT 0 NOT NULL;
            ALTER TABLE lorebooks ADD COLUMN scan_depth INTEGER DEFAULT 0 NOT NULL;
            CREATE TABLE IF NOT EXISTS conversation_turn_counters (
                id VARCHAR(36) PRIMARY KEY,
                user_id VARCHAR(36) NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                conversation_id VARCHAR(256) NOT NULL,
                turn_count INTEGER DEFAULT 0 NOT NULL,
                created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
                UNIQUE (user_id, conversation_id)
            );
            CREATE INDEX IF NOT EXISTS ix_conversation_turn_counters_user_id
                ON conversation_turn_counters (user_id);
            CREATE INDEX IF NOT EXISTS ix_conversation_turn_counters_conversation_id
                ON conversation_turn_counters (conversation_id);
            """,
            "postgresql": """
            ALTER TABLE lorebooks ADD COLUMN inject_after_cantrips BOOLEAN DEFAULT FALSE NOT NULL;
            ALTER TABLE lorebooks ADD COLUMN scan_depth INTEGER DEFAULT 0 NOT NULL;
            CREATE TABLE IF NOT EXISTS conversation_turn_counters (
                id VARCHAR(36) PRIMARY KEY,
                user_id VARCHAR(36) NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                conversation_id VARCHAR(256) NOT NULL,
                turn_count INTEGER DEFAULT 0 NOT NULL,
                created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
                UNIQUE (user_id, conversation_id)
            );
            CREATE INDEX IF NOT EXISTS ix_conversation_turn_counters_user_id
                ON conversation_turn_counters (user_id);
            CREATE INDEX IF NOT EXISTS ix_conversation_turn_counters_conversation_id
                ON conversation_turn_counters (conversation_id);
            """,
            "mysql": """
            ALTER TABLE lorebooks ADD COLUMN inject_after_cantrips BOOLEAN DEFAULT 0 NOT NULL;
            ALTER TABLE lorebooks ADD COLUMN scan_depth INTEGER DEFAULT 0 NOT NULL;
            CREATE TABLE IF NOT EXISTS conversation_turn_counters (
                id VARCHAR(36) PRIMARY KEY,
                user_id VARCHAR(36) NOT NULL,
                conversation_id VARCHAR(256) NOT NULL,
                turn_count INTEGER DEFAULT 0 NOT NULL,
                created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
                UNIQUE (user_id, conversation_id),
                KEY ix_conversation_turn_counters_user_id (user_id),
                KEY ix_conversation_turn_counters_conversation_id (conversation_id),
                FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
            );
            """,
        },
    ),
    (
        "058_passenger_calls",
        # Phase 17 (0.36.0): Passenger scripted LLM calls. The admin columns
        # are the ceiling halves of the rule-22 budgets; passenger_call_budget
        # on user_settings is the optional user half (0 = no self-imposed
        # limit, effective = min(admin, user)). PostgreSQL needs TRUE/FALSE
        # boolean defaults.
        {
            "sqlite": """
            ALTER TABLE user_settings ADD COLUMN passenger_calling_enabled BOOLEAN DEFAULT 1 NOT NULL;
            ALTER TABLE user_settings ADD COLUMN passenger_call_budget INTEGER DEFAULT 0 NOT NULL;
            ALTER TABLE user_settings ADD COLUMN passenger_parameters_json TEXT DEFAULT '[]' NOT NULL;
            ALTER TABLE admin_settings ADD COLUMN passenger_calling_enabled BOOLEAN DEFAULT 1 NOT NULL;
            ALTER TABLE admin_settings ADD COLUMN max_passenger_calls_per_request INTEGER DEFAULT 3 NOT NULL;
            ALTER TABLE admin_settings ADD COLUMN passenger_timeout_seconds INTEGER DEFAULT 60 NOT NULL;
            """,
            "postgresql": """
            ALTER TABLE user_settings ADD COLUMN passenger_calling_enabled BOOLEAN DEFAULT TRUE NOT NULL;
            ALTER TABLE user_settings ADD COLUMN passenger_call_budget INTEGER DEFAULT 0 NOT NULL;
            ALTER TABLE user_settings ADD COLUMN passenger_parameters_json TEXT DEFAULT '[]' NOT NULL;
            ALTER TABLE admin_settings ADD COLUMN passenger_calling_enabled BOOLEAN DEFAULT TRUE NOT NULL;
            ALTER TABLE admin_settings ADD COLUMN max_passenger_calls_per_request INTEGER DEFAULT 3 NOT NULL;
            ALTER TABLE admin_settings ADD COLUMN passenger_timeout_seconds INTEGER DEFAULT 60 NOT NULL;
            """,
            "mysql": """
            ALTER TABLE user_settings ADD COLUMN passenger_calling_enabled BOOLEAN DEFAULT 1 NOT NULL;
            ALTER TABLE user_settings ADD COLUMN passenger_call_budget INTEGER DEFAULT 0 NOT NULL;
            ALTER TABLE user_settings ADD COLUMN passenger_parameters_json TEXT DEFAULT '[]' NOT NULL;
            ALTER TABLE admin_settings ADD COLUMN passenger_calling_enabled BOOLEAN DEFAULT 1 NOT NULL;
            ALTER TABLE admin_settings ADD COLUMN max_passenger_calls_per_request INTEGER DEFAULT 3 NOT NULL;
            ALTER TABLE admin_settings ADD COLUMN passenger_timeout_seconds INTEGER DEFAULT 60 NOT NULL;
            """,
        },
    ),
    (
        "059_phase20_dynamic_lorebooks",
        # Phase 20 (0.37.0): dynamic lorebooks. Script-created books
        # (context.lorebook) are multi-book-per-conversation, which the lexicon
        # binding table's UNIQUE (user_id, conversation_id) cannot hold, so they
        # get their own binding-shaped table unioned into the fifth activation
        # source. conversation_id="" rows are not bindings: they record
        # script-created cross-conversation (tagged) books so a later request
        # can re-find them by name. cantrips.lorebook_reads names static books
        # seeded read-only into the sandbox; MySQL has no literal TEXT
        # defaults, so the column is nullable there and readers treat NULL as
        # "none configured" (055's lexicon_endpoint_id precedent).
        {
            "sqlite": """
            CREATE TABLE IF NOT EXISTS conversation_dynamic_lorebooks (
                id VARCHAR(36) PRIMARY KEY,
                user_id VARCHAR(36) NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                conversation_id VARCHAR(256) DEFAULT '' NOT NULL,
                name VARCHAR(128) NOT NULL,
                lorebook_id VARCHAR(36) NOT NULL REFERENCES lorebooks(id) ON DELETE CASCADE,
                created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
                UNIQUE (user_id, conversation_id, name)
            );
            CREATE INDEX IF NOT EXISTS ix_conversation_dynamic_lorebooks_user_id
                ON conversation_dynamic_lorebooks (user_id);
            CREATE INDEX IF NOT EXISTS ix_conversation_dynamic_lorebooks_conversation_id
                ON conversation_dynamic_lorebooks (conversation_id);
            ALTER TABLE cantrips ADD COLUMN lorebook_reads TEXT DEFAULT '[]' NOT NULL;
            """,
            "postgresql": """
            CREATE TABLE IF NOT EXISTS conversation_dynamic_lorebooks (
                id VARCHAR(36) PRIMARY KEY,
                user_id VARCHAR(36) NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                conversation_id VARCHAR(256) DEFAULT '' NOT NULL,
                name VARCHAR(128) NOT NULL,
                lorebook_id VARCHAR(36) NOT NULL REFERENCES lorebooks(id) ON DELETE CASCADE,
                created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
                UNIQUE (user_id, conversation_id, name)
            );
            CREATE INDEX IF NOT EXISTS ix_conversation_dynamic_lorebooks_user_id
                ON conversation_dynamic_lorebooks (user_id);
            CREATE INDEX IF NOT EXISTS ix_conversation_dynamic_lorebooks_conversation_id
                ON conversation_dynamic_lorebooks (conversation_id);
            ALTER TABLE cantrips ADD COLUMN lorebook_reads TEXT DEFAULT '[]' NOT NULL;
            """,
            "mysql": """
            CREATE TABLE IF NOT EXISTS conversation_dynamic_lorebooks (
                id VARCHAR(36) PRIMARY KEY,
                user_id VARCHAR(36) NOT NULL,
                conversation_id VARCHAR(256) DEFAULT '' NOT NULL,
                name VARCHAR(128) NOT NULL,
                lorebook_id VARCHAR(36) NOT NULL,
                created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
                UNIQUE (user_id, conversation_id, name),
                KEY ix_conversation_dynamic_lorebooks_user_id (user_id),
                KEY ix_conversation_dynamic_lorebooks_conversation_id (conversation_id),
                FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE,
                FOREIGN KEY (lorebook_id) REFERENCES lorebooks(id) ON DELETE CASCADE
            );
            ALTER TABLE cantrips ADD COLUMN lorebook_reads TEXT;
            """,
        },
    ),
    (
        "060_package3_response_capture",
        # Package 3 (0.39.0): response tags + registered strip patterns +
        # the is_regenerate fingerprint. cantrips.response_tags is the
        # per-cantrip registry of tag names extracted from the model's final
        # reply and delivered to post-Navigator cantrips the same turn;
        # user_settings.response_strip_patterns is the user's regex strip
        # list applied at the same point; conversation_turn_counters stores
        # the previous request's (message_count, trailing-user-text)
        # fingerprint so the is_regenerate heuristic has state. MySQL TEXT
        # columns follow the 055/059 precedent: nullable, NULL reads as
        # empty by every reader.
        {
            "sqlite": """
            ALTER TABLE cantrips ADD COLUMN response_tags TEXT DEFAULT '[]' NOT NULL;
            ALTER TABLE user_settings ADD COLUMN response_strip_patterns TEXT DEFAULT '[]' NOT NULL;
            ALTER TABLE conversation_turn_counters ADD COLUMN last_request_fingerprint TEXT DEFAULT '' NOT NULL;
            """,
            "postgresql": """
            ALTER TABLE cantrips ADD COLUMN response_tags TEXT DEFAULT '[]' NOT NULL;
            ALTER TABLE user_settings ADD COLUMN response_strip_patterns TEXT DEFAULT '[]' NOT NULL;
            ALTER TABLE conversation_turn_counters ADD COLUMN last_request_fingerprint TEXT DEFAULT '' NOT NULL;
            """,
            "mysql": """
            ALTER TABLE cantrips ADD COLUMN response_tags TEXT;
            ALTER TABLE user_settings ADD COLUMN response_strip_patterns TEXT;
            ALTER TABLE conversation_turn_counters ADD COLUMN last_request_fingerprint TEXT;
            """,
        },
    ),
    (
        "061_pipeline_order",
        # Pipeline ordering (0.41.0): the user-defined interleaved order for
        # the pre-forward window. Empty string = manual ordering off. MySQL
        # TEXT follows the 055/059/060 precedent: nullable, NULL reads as
        # empty by every reader.
        {
            "sqlite": """
            ALTER TABLE user_settings ADD COLUMN pipeline_order_json TEXT DEFAULT '' NOT NULL;
            """,
            "postgresql": """
            ALTER TABLE user_settings ADD COLUMN pipeline_order_json TEXT DEFAULT '' NOT NULL;
            """,
            "mysql": """
            ALTER TABLE user_settings ADD COLUMN pipeline_order_json TEXT;
            """,
        },
    ),
    (
        "062_tag_group_activate_members",
        # 0.42.0: per-group opt-in (default off) making membership a direct
        # activation source, so blank-tag members run when the group fires.
        # Boolean literals follow the 054/055 precedent: TRUE/FALSE on
        # PostgreSQL, 0/1 elsewhere.
        {
            "sqlite": """
            ALTER TABLE tag_groups ADD COLUMN activate_members BOOLEAN NOT NULL DEFAULT 0;
            """,
            "postgresql": """
            ALTER TABLE tag_groups ADD COLUMN activate_members BOOLEAN NOT NULL DEFAULT FALSE;
            """,
            "mysql": """
            ALTER TABLE tag_groups ADD COLUMN activate_members BOOLEAN NOT NULL DEFAULT 0;
            """,
        },
    ),
    (
        "063_lorebook_word_boundary_keys",
        # 0.42.0: per-book opt-in (default off = substring matching, the
        # original behavior). When on, keywords match on word boundaries
        # only ("Rook" no longer fires on "rookie").
        {
            "sqlite": """
            ALTER TABLE lorebooks ADD COLUMN word_boundary_keys BOOLEAN NOT NULL DEFAULT 0;
            """,
            "postgresql": """
            ALTER TABLE lorebooks ADD COLUMN word_boundary_keys BOOLEAN NOT NULL DEFAULT FALSE;
            """,
            "mysql": """
            ALTER TABLE lorebooks ADD COLUMN word_boundary_keys BOOLEAN NOT NULL DEFAULT 0;
            """,
        },
    ),
    (
        "064_map_final_verification",
        # 0.44.0: opt-in map-level final verification toggle (off by default).
        {
            "sqlite": """
            ALTER TABLE maps ADD COLUMN final_verification_enabled BOOLEAN NOT NULL DEFAULT 0;
            """,
            "postgresql": """
            ALTER TABLE maps ADD COLUMN final_verification_enabled BOOLEAN NOT NULL DEFAULT FALSE;
            """,
            "mysql": """
            ALTER TABLE maps ADD COLUMN final_verification_enabled BOOLEAN NOT NULL DEFAULT 0;
            """,
        },
    ),
    (
        "065_verification_regex_pattern",
        # 0.44.0: optional regex pattern on verification rules for deterministic pre-checks.
        {
            "sqlite": """
            ALTER TABLE verification_rules ADD COLUMN regex_pattern TEXT NOT NULL DEFAULT '';
            """,
            "postgresql": """
            ALTER TABLE verification_rules ADD COLUMN regex_pattern TEXT NOT NULL DEFAULT '';
            """,
            "mysql": """
            ALTER TABLE verification_rules ADD COLUMN regex_pattern TEXT NOT NULL;
            """,
        },
    ),
    (
        "066_budget_reserved_tokens",
        # 0.45.0: per-resource reserved token budget floor.
        """
        ALTER TABLE cantrips ADD COLUMN reserved_tokens INTEGER NOT NULL DEFAULT 0;
        ALTER TABLE lorebooks ADD COLUMN reserved_tokens INTEGER NOT NULL DEFAULT 0;
        ALTER TABLE skills ADD COLUMN reserved_tokens INTEGER NOT NULL DEFAULT 0;
        """,
    ),
    (
        "067_cantrip_user_data_prefixes",
        # 0.45.0: JSON list of user_data key prefixes this cantrip can access.
        # MySQL TEXT cannot carry a literal default; NOT NULL stands (existing
        # rows backfill '' via implicit default, which parses as []) -- the
        # same parity fix migration 065 received in 0.44.0.
        {
            "sqlite": """
            ALTER TABLE cantrips ADD COLUMN user_data_prefixes TEXT DEFAULT '[]' NOT NULL;
            """,
            "postgresql": """
            ALTER TABLE cantrips ADD COLUMN user_data_prefixes TEXT DEFAULT '[]' NOT NULL;
            """,
            "mysql": """
            ALTER TABLE cantrips ADD COLUMN user_data_prefixes TEXT NOT NULL;
            """,
        },
    ),
    (
        "068_llm_call_metrics_cached_tokens",
        # 0.46.0 (G2): nullable prompt-cache hit token count on llm_call_metrics.
        """
        ALTER TABLE llm_call_metrics ADD COLUMN cached_tokens INTEGER;
        """,
    ),
    (
        "069_map_stage_history_window",
        # 0.46.0 (N8): per-stage history window (0 = full history, >0 = newest N non-system messages).
        """
        ALTER TABLE map_stages ADD COLUMN history_window INTEGER NOT NULL DEFAULT 0;
        """,
    ),
    (
        "070_user_settings_summarization_block_size",
        # 0.46.0 (N9): block-aligned summarization size (0 = legacy per-turn compaction).
        """
        ALTER TABLE user_settings ADD COLUMN summarization_block_size INTEGER NOT NULL DEFAULT 0;
        """,
    ),
    (
        "071_admin_deno_pool_settings",
        # 0.47.0: Deno warm process pool sizing and burst idle TTL on admin_settings.
        """
        ALTER TABLE admin_settings ADD COLUMN deno_pool_min_idle INTEGER NOT NULL DEFAULT 1;
        ALTER TABLE admin_settings ADD COLUMN deno_pool_max_idle INTEGER NOT NULL DEFAULT 4;
        ALTER TABLE admin_settings ADD COLUMN deno_pool_idle_ttl_seconds INTEGER NOT NULL DEFAULT 60;
        """,
    ),
    (
        "072_user_settings_prompt_caching",
        # 0.48.0 (Phase A): opt-in cache-friendly mode & automatic cache_control breakpoints.
        """
        ALTER TABLE user_settings ADD COLUMN cache_friendly_mode BOOLEAN NOT NULL DEFAULT FALSE;
        ALTER TABLE user_settings ADD COLUMN auto_cache_control BOOLEAN NOT NULL DEFAULT FALSE;
        """,
    ),
    (
        "073_timezone_settings",
        # 0.49.0: global admin log_timezone and per-user timezone override (empty = default/inherit).
        """
        ALTER TABLE admin_settings ADD COLUMN log_timezone VARCHAR(64) NOT NULL DEFAULT '';
        ALTER TABLE user_settings ADD COLUMN timezone VARCHAR(64) NOT NULL DEFAULT '';
        """,
    ),
    (
        "074_cantrip_card_edits_standing",
        # 0.50.0 (N13): per-cantrip toggle keeping card-field appends in the cached system prompt.
        """
        ALTER TABLE cantrips ADD COLUMN card_edits_standing BOOLEAN NOT NULL DEFAULT FALSE;
        """,
    ),
    (
        "075_request_strip_patterns",
        # 0.52.0 (N1): user regex strip rules for request message text.
        # JSON list of {"pattern", "scope"}; scope "hash" normalizes
        # conversation identity only, "forward" also strips the outbound
        # body (forward implies hash). MySQL TEXT follows the 060
        # precedent: nullable, NULL reads as empty by every reader.
        {
            "sqlite": "ALTER TABLE user_settings ADD COLUMN request_strip_patterns TEXT DEFAULT '[]' NOT NULL;",
            "postgresql": "ALTER TABLE user_settings ADD COLUMN request_strip_patterns TEXT DEFAULT '[]' NOT NULL;",
            "mysql": "ALTER TABLE user_settings ADD COLUMN request_strip_patterns TEXT;",
        },
    ),
    (
        "076_context_window_per_endpoint",
        # 0.54.0: a context window on the endpoint and on each curated model, in
        # tokens. 0 = not set, so every existing row keeps today's behaviour
        # (the model's name, then 8,192). One form serves all three dialects,
        # as in 074: an integer with a default and NOT NULL.
        """
        ALTER TABLE endpoints ADD COLUMN context_window INTEGER DEFAULT 0 NOT NULL;
        ALTER TABLE endpoint_models ADD COLUMN context_window INTEGER DEFAULT 0 NOT NULL;
        """,
    ),
    (
        "077_endpoint_failure_behaviour",
        # 0.55.0: what a call does when it fails on an endpoint. The Default
        # Model retry is on for every endpoint and only acts when the endpoint
        # has a Default Model; the failover link stays blank until the user
        # picks an endpoint. One form serves all three dialects, as in 074.
        """
        ALTER TABLE endpoints ADD COLUMN retry_with_default_model BOOLEAN NOT NULL DEFAULT TRUE;
        ALTER TABLE endpoints ADD COLUMN failover_endpoint_id VARCHAR(36);
        ALTER TABLE endpoints ADD COLUMN failover_model VARCHAR(128) DEFAULT '' NOT NULL;
        """,
    ),
    (
        "078_openai_compatible_v1_into_api_base_path",
        # 0.55.1: an OpenAI-compatible endpoint's chat calls now post under
        # base URL + API Base Path (or `/v1` when blank), as the model list
        # always did. Before, they posted under the bare base URL, so a user
        # who made chat work by ending the base URL in `/v1` would now get
        # `/v1/v1`. Moving that `/v1` into the empty API Base Path keeps the
        # address every call goes to exactly the same. The `/v1/` form runs
        # first so its trailing slash goes too. MySQL counts characters with
        # CHAR_LENGTH (LENGTH is bytes there).
        {
            "sqlite": """
        UPDATE endpoints SET api_base_path = '/v1', base_url = SUBSTR(base_url, 1, LENGTH(base_url) - 4) WHERE provider IN ('openai_compatible', 'custom_openai') AND COALESCE(api_base_path, '') = '' AND base_url LIKE '%/v1/';
        UPDATE endpoints SET api_base_path = '/v1', base_url = SUBSTR(base_url, 1, LENGTH(base_url) - 3) WHERE provider IN ('openai_compatible', 'custom_openai') AND COALESCE(api_base_path, '') = '' AND base_url LIKE '%/v1';
        """,
            "postgresql": """
        UPDATE endpoints SET api_base_path = '/v1', base_url = SUBSTR(base_url, 1, LENGTH(base_url) - 4) WHERE provider IN ('openai_compatible', 'custom_openai') AND COALESCE(api_base_path, '') = '' AND base_url LIKE '%/v1/';
        UPDATE endpoints SET api_base_path = '/v1', base_url = SUBSTR(base_url, 1, LENGTH(base_url) - 3) WHERE provider IN ('openai_compatible', 'custom_openai') AND COALESCE(api_base_path, '') = '' AND base_url LIKE '%/v1';
        """,
            "mysql": """
        UPDATE endpoints SET api_base_path = '/v1', base_url = SUBSTR(base_url, 1, CHAR_LENGTH(base_url) - 4) WHERE provider IN ('openai_compatible', 'custom_openai') AND COALESCE(api_base_path, '') = '' AND base_url LIKE '%/v1/';
        UPDATE endpoints SET api_base_path = '/v1', base_url = SUBSTR(base_url, 1, CHAR_LENGTH(base_url) - 3) WHERE provider IN ('openai_compatible', 'custom_openai') AND COALESCE(api_base_path, '') = '' AND base_url LIKE '%/v1';
        """,
        },
    ),
]


# Error substrings that indicate a migration statement is a no-op because the
# schema element already exists (create_all may have pre-created it).  These are
# matched case-insensitively against the exception message.
_TOLERABLE_ERROR_FRAGMENTS: list[str] = [
    # SQLite / MySQL -- column already exists
    "duplicate column name",
    # PostgreSQL -- "column \"x\" of relation \"y\" already exists"
    "already exists",
    # SQLite -- table or index name conflict
    "object name already exists",
    # SQLite -- defensive (should not occur with IF NOT EXISTS)
    "no such column",
    "no such table",
    # Unique constraint violations (seed inserts already present)
    # SQLite: "UNIQUE constraint failed: ..."
    # PostgreSQL: "duplicate key value violates unique constraint"
    "unique constraint",
    # MySQL / MariaDB -- "Duplicate entry '...' for key"
    "duplicate entry",
    # MySQL / MariaDB -- duplicate index name
    "duplicate key name",
]


def _is_tolerable_error(exc: Exception) -> bool:
    msg = str(exc).lower()
    return any(fragment in msg for fragment in _TOLERABLE_ERROR_FRAGMENTS)


def _resolve_sql(sql_def: str | dict[str, str], dialect: str) -> str:
    """Return the SQL string for the given dialect."""
    if isinstance(sql_def, str):
        return sql_def
    return sql_def.get(dialect, sql_def.get("default", ""))


def _migrations_table_ddl(dialect: str) -> str:
    """Dialect-appropriate DDL for the migration tracking table."""
    if dialect == "sqlite":
        id_col = "id INTEGER PRIMARY KEY AUTOINCREMENT"
    elif dialect == "postgresql":
        id_col = "id SERIAL PRIMARY KEY"
    else:
        id_col = "id INT AUTO_INCREMENT PRIMARY KEY"

    return (
        f"CREATE TABLE IF NOT EXISTS _migrations ("
        f"{id_col}, "
        f"name VARCHAR(128) UNIQUE NOT NULL, "
        f"applied_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP"
        f");"
    )


async def _ensure_migrations_table(engine: AsyncEngine, dialect: str) -> None:
    async with engine.begin() as conn:
        await conn.execute(text(_migrations_table_ddl(dialect)))


async def _get_applied_migrations(engine: AsyncEngine) -> set[str]:
    async with engine.begin() as conn:
        result = await conn.execute(text("SELECT name FROM _migrations;"))
        return {row[0] for row in result.fetchall()}


async def _mark_migration_applied(engine: AsyncEngine, name: str) -> None:
    async with engine.begin() as conn:
        await conn.execute(
            text("INSERT INTO _migrations (name) VALUES (:name);"),
            {"name": name},
        )


async def _acquire_lock(engine: AsyncEngine, dialect: str) -> None:
    """Acquire a database-level lock to serialise concurrent migrations.

    SQLite is single-writer and needs no lock.  PostgreSQL and MariaDB/MySQL
    use advisory/named locks so that multiple application instances sharing one
    database do not race during startup.
    """
    if dialect == "sqlite":
        return

    async with engine.connect() as conn:
        if dialect == "postgresql":
            await conn.execute(text(f"SELECT pg_advisory_lock({_MIGRATION_LOCK_ID})"))
            await conn.commit()
        elif dialect == "mysql":
            result = await conn.execute(text("SELECT GET_LOCK('gitv_migrations', 30)"))
            if result.scalar() != 1:
                raise RuntimeError("Could not acquire migration lock within 30 seconds")
            await conn.commit()


async def _release_lock(engine: AsyncEngine, dialect: str) -> None:
    if dialect == "sqlite":
        return

    async with engine.connect() as conn:
        if dialect == "postgresql":
            await conn.execute(text(f"SELECT pg_advisory_unlock({_MIGRATION_LOCK_ID})"))
            await conn.commit()
        elif dialect == "mysql":
            await conn.execute(text("SELECT RELEASE_LOCK('gitv_migrations')"))
            await conn.commit()


async def _apply_migration(engine: AsyncEngine, name: str, sql: str, dialect: str) -> None:
    """Execute a single migration, splitting on semicolons into per-statement transactions.

    Each statement runs in its own transaction.  This is required because
    PostgreSQL poisons the entire transaction when any statement errors, making
    per-statement error tolerance impossible inside a shared transaction.
    """
    statements = [s.strip() for s in sql.split(";") if s.strip()]
    for stmt in statements:
        try:
            async with engine.begin() as conn:
                await conn.execute(text(stmt))
        except Exception as exc:
            if _is_tolerable_error(exc):
                logger.debug("Migration %s: tolerable error, skipping: %s", name, stmt[:80])
            else:
                raise


async def run_migrations(engine: AsyncEngine) -> None:
    dialect = engine.dialect.name
    await _ensure_migrations_table(engine, dialect)

    await _acquire_lock(engine, dialect)
    try:
        applied = await _get_applied_migrations(engine)

        for name, sql_def in MIGRATIONS:
            if name in applied:
                continue

            sql = _resolve_sql(sql_def, dialect)
            if not sql:
                logger.debug("Migration %s: no SQL for dialect %s, marking applied", name, dialect)
                await _mark_migration_applied(engine, name)
                continue

            try:
                await _apply_migration(engine, name, sql, dialect)
                await _mark_migration_applied(engine, name)
                logger.info("Migration applied: %s", name)
            except Exception:
                logger.exception("Migration failed: %s", name)
                raise
    finally:
        await _release_lock(engine, dialect)
