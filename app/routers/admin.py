import logging
from pathlib import Path
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field, field_validator
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.dependencies import require_admin
from app.models.admin_settings import AdminSettings
from app.models.user import User
from app.services.admin import (
    apply_runtime_log_level,
    get_admin_settings,
    update_admin_settings,
)
from app.services.audit import count_logs, list_logs
from app.services.timezones import iso_utc, validate_timezone

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/admin", tags=["admin"])


class AdminSettingsResponse(BaseModel):
    max_driver_callable_turns: int
    max_verification_retries: int
    max_map_stages: int
    rate_limit_proxy_per_min: int
    rate_limit_api_per_min: int
    max_memory_size_mb: int
    max_script_size_kb: int
    max_rule_size_kb: int
    max_lorebook_size_kb: int
    max_saved_debug_runs: int
    max_debug_exchange_kb: int
    url_blocklist: str
    runtime_log_level: str
    effective_log_level: str
    site_banner: str
    site_banner_level: str
    backup_schedule_enabled: bool
    backup_schedule_days: str
    backup_schedule_time: str
    backup_retention_count: int
    backup_dir: str
    assistant_enabled: bool
    assistant_admin_reads_enabled: bool
    assistant_packs_enabled: bool
    max_assistant_tool_calls_per_turn: int
    max_assistant_conversations: int
    max_assistant_tool_result_kb: int
    max_snapshots_per_object: int
    metrics_retention_days: int
    assistant_cantrip_auto_install_allowed: bool
    passenger_calling_enabled: bool
    max_passenger_calls_per_request: int
    passenger_timeout_seconds: int
    deno_pool_min_idle: int = 1
    deno_pool_max_idle: int = 4
    deno_pool_idle_ttl_seconds: int = 60
    deno_pool_status: dict[str, Any] | None = None
    log_timezone: str = ""


class AdminSettingsUpdate(BaseModel):
    max_driver_callable_turns: int | None = None
    max_verification_retries: int | None = None
    max_map_stages: int | None = None
    rate_limit_proxy_per_min: int | None = None
    rate_limit_api_per_min: int | None = None
    max_memory_size_mb: int | None = None
    max_script_size_kb: int | None = None
    max_rule_size_kb: int | None = None
    max_lorebook_size_kb: int | None = None
    max_saved_debug_runs: int | None = None
    max_debug_exchange_kb: int | None = None
    url_blocklist: str | None = None
    runtime_log_level: str | None = None
    site_banner: str | None = None
    site_banner_level: str | None = None
    backup_schedule_enabled: bool | None = None
    backup_schedule_days: str | None = None
    backup_schedule_time: str | None = None
    backup_retention_count: int | None = None
    backup_dir: str | None = None
    assistant_enabled: bool | None = None
    assistant_admin_reads_enabled: bool | None = None
    assistant_packs_enabled: bool | None = None
    max_assistant_tool_calls_per_turn: int | None = None
    max_assistant_conversations: int | None = None
    max_assistant_tool_result_kb: int | None = None
    max_snapshots_per_object: int | None = None
    metrics_retention_days: int | None = None
    assistant_cantrip_auto_install_allowed: bool | None = None
    passenger_calling_enabled: bool | None = None
    max_passenger_calls_per_request: int | None = None
    passenger_timeout_seconds: int | None = None
    deno_pool_min_idle: int | None = Field(default=None, ge=0, le=16)
    deno_pool_max_idle: int | None = Field(default=None, ge=0, le=32)
    deno_pool_idle_ttl_seconds: int | None = Field(default=None, ge=10, le=600)
    log_timezone: str | None = None

    @field_validator("log_timezone")
    @classmethod
    def _validate_log_timezone(cls, v: str | None) -> str | None:
        if v is None:
            return None
        return validate_timezone(v)


def _settings_response(s: AdminSettings, effective: str) -> AdminSettingsResponse:
    """Project an AdminSettings row onto the response model.

    Both the GET and the PUT return the full settings object. This was two
    identical 18-line constructions; a field added to one and not the other
    silently disappeared from that endpoint.
    """
    from app.services import deno_runner

    pool = getattr(deno_runner, "deno_pool", None)
    pool_status = pool.status() if pool is not None else None

    return AdminSettingsResponse(
        max_driver_callable_turns=s.max_driver_callable_turns,
        max_verification_retries=s.max_verification_retries,
        max_map_stages=s.max_map_stages,
        rate_limit_proxy_per_min=s.rate_limit_proxy_per_min,
        rate_limit_api_per_min=s.rate_limit_api_per_min,
        max_memory_size_mb=s.max_memory_size_mb,
        max_script_size_kb=s.max_script_size_kb,
        max_rule_size_kb=s.max_rule_size_kb,
        max_lorebook_size_kb=s.max_lorebook_size_kb,
        max_saved_debug_runs=s.max_saved_debug_runs,
        max_debug_exchange_kb=s.max_debug_exchange_kb,
        url_blocklist=s.url_blocklist,
        runtime_log_level=s.runtime_log_level,
        effective_log_level=effective,
        site_banner=s.site_banner,
        site_banner_level=s.site_banner_level,
        backup_schedule_enabled=s.backup_schedule_enabled,
        backup_schedule_days=s.backup_schedule_days,
        backup_schedule_time=s.backup_schedule_time,
        backup_retention_count=s.backup_retention_count,
        backup_dir=s.backup_dir,
        assistant_enabled=s.assistant_enabled,
        assistant_admin_reads_enabled=s.assistant_admin_reads_enabled,
        assistant_packs_enabled=s.assistant_packs_enabled,
        max_assistant_tool_calls_per_turn=s.max_assistant_tool_calls_per_turn,
        max_assistant_conversations=s.max_assistant_conversations,
        max_assistant_tool_result_kb=s.max_assistant_tool_result_kb,
        max_snapshots_per_object=s.max_snapshots_per_object,
        metrics_retention_days=s.metrics_retention_days,
        assistant_cantrip_auto_install_allowed=s.assistant_cantrip_auto_install_allowed,
        passenger_calling_enabled=s.passenger_calling_enabled,
        max_passenger_calls_per_request=s.max_passenger_calls_per_request,
        passenger_timeout_seconds=s.passenger_timeout_seconds,
        deno_pool_min_idle=s.deno_pool_min_idle,
        deno_pool_max_idle=s.deno_pool_max_idle,
        deno_pool_idle_ttl_seconds=s.deno_pool_idle_ttl_seconds,
        deno_pool_status=pool_status,
        log_timezone=s.log_timezone,
    )


class AuditLogItem(BaseModel):
    id: str
    user_id: str
    username: str = ""
    action: str
    target_type: str
    target_id: str
    details: str
    ip_address: str
    created_at: str


class AuditLogListResponse(BaseModel):
    logs: list[AuditLogItem]
    total: int


class ServerLogResponse(BaseModel):
    lines: list[str]
    total: int


@router.get("/settings", response_model=AdminSettingsResponse)
async def get_settings(
    admin: Annotated[User, Depends(require_admin)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    from app.services.admin import get_effective_log_level
    s = await get_admin_settings()
    effective = await get_effective_log_level()
    return _settings_response(s, effective)


@router.put("/settings", response_model=AdminSettingsResponse)
async def update_settings(
    req: AdminSettingsUpdate,
    admin: Annotated[User, Depends(require_admin)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    updates: dict = {}
    if req.max_driver_callable_turns is not None:
        updates["max_driver_callable_turns"] = max(0, req.max_driver_callable_turns)
    if req.max_verification_retries is not None:
        updates["max_verification_retries"] = max(0, req.max_verification_retries)
    if req.max_map_stages is not None:
        updates["max_map_stages"] = max(1, req.max_map_stages)
    if req.rate_limit_proxy_per_min is not None:
        updates["rate_limit_proxy_per_min"] = max(0, req.rate_limit_proxy_per_min)
    if req.rate_limit_api_per_min is not None:
        updates["rate_limit_api_per_min"] = max(0, req.rate_limit_api_per_min)
    if req.max_memory_size_mb is not None:
        updates["max_memory_size_mb"] = max(1, req.max_memory_size_mb)
    if req.max_script_size_kb is not None:
        updates["max_script_size_kb"] = max(1, req.max_script_size_kb)
    if req.max_rule_size_kb is not None:
        updates["max_rule_size_kb"] = max(1, req.max_rule_size_kb)
    if req.max_lorebook_size_kb is not None:
        updates["max_lorebook_size_kb"] = max(1, req.max_lorebook_size_kb)
    if req.max_saved_debug_runs is not None:
        updates["max_saved_debug_runs"] = max(0, req.max_saved_debug_runs)
    if req.max_debug_exchange_kb is not None:
        updates["max_debug_exchange_kb"] = max(1, req.max_debug_exchange_kb)
    if req.url_blocklist is not None:
        # Stored as the comma-separated string get_url_blocklist() parses.
        updates["url_blocklist"] = ",".join(
            d.strip() for d in req.url_blocklist.split(",") if d.strip()
        )
    if req.runtime_log_level is not None:
        level = req.runtime_log_level.strip().upper()
        if level and level not in ("DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"):
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid log level")
        updates["runtime_log_level"] = level
        if level:
            apply_runtime_log_level(level)
    if req.site_banner is not None:
        updates["site_banner"] = req.site_banner
    if req.site_banner_level is not None:
        level_name = req.site_banner_level.strip().lower()
        if level_name not in ("info", "warning", "danger"):
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid banner level")
        updates["site_banner_level"] = level_name
    if req.backup_schedule_enabled is not None:
        updates["backup_schedule_enabled"] = req.backup_schedule_enabled
    if req.backup_schedule_days is not None:
        updates["backup_schedule_days"] = req.backup_schedule_days
    if req.backup_schedule_time is not None:
        updates["backup_schedule_time"] = req.backup_schedule_time
    if req.backup_retention_count is not None:
        updates["backup_retention_count"] = max(0, req.backup_retention_count)
    if req.backup_dir is not None:
        updates["backup_dir"] = req.backup_dir
    if req.assistant_enabled is not None:
        updates["assistant_enabled"] = req.assistant_enabled
    if req.assistant_admin_reads_enabled is not None:
        updates["assistant_admin_reads_enabled"] = req.assistant_admin_reads_enabled
    if req.assistant_packs_enabled is not None:
        updates["assistant_packs_enabled"] = req.assistant_packs_enabled
    if req.max_assistant_tool_calls_per_turn is not None:
        updates["max_assistant_tool_calls_per_turn"] = max(1, req.max_assistant_tool_calls_per_turn)
    if req.max_assistant_conversations is not None:
        updates["max_assistant_conversations"] = max(1, req.max_assistant_conversations)
    if req.max_assistant_tool_result_kb is not None:
        updates["max_assistant_tool_result_kb"] = max(1, req.max_assistant_tool_result_kb)
    if req.max_snapshots_per_object is not None:
        updates["max_snapshots_per_object"] = max(1, req.max_snapshots_per_object)
    if req.metrics_retention_days is not None:
        updates["metrics_retention_days"] = max(1, req.metrics_retention_days)
    if req.assistant_cantrip_auto_install_allowed is not None:
        updates["assistant_cantrip_auto_install_allowed"] = req.assistant_cantrip_auto_install_allowed
    if req.passenger_calling_enabled is not None:
        updates["passenger_calling_enabled"] = req.passenger_calling_enabled
    if req.max_passenger_calls_per_request is not None:
        updates["max_passenger_calls_per_request"] = max(0, req.max_passenger_calls_per_request)
    if req.passenger_timeout_seconds is not None:
        updates["passenger_timeout_seconds"] = max(1, req.passenger_timeout_seconds)
    if req.deno_pool_min_idle is not None or req.deno_pool_max_idle is not None:
        current = await get_admin_settings()
        new_min = req.deno_pool_min_idle if req.deno_pool_min_idle is not None else current.deno_pool_min_idle
        new_max = req.deno_pool_max_idle if req.deno_pool_max_idle is not None else current.deno_pool_max_idle
        updates["deno_pool_min_idle"] = new_min
        updates["deno_pool_max_idle"] = max(new_max, new_min)
    if req.deno_pool_idle_ttl_seconds is not None:
        updates["deno_pool_idle_ttl_seconds"] = req.deno_pool_idle_ttl_seconds
    if req.log_timezone is not None:
        updates["log_timezone"] = req.log_timezone

    s = await update_admin_settings(updates)
    from app.services.admin import get_effective_log_level
    effective = await get_effective_log_level()
    return _settings_response(s, effective)


@router.get("/audit", response_model=AuditLogListResponse)
async def get_audit_logs(
    admin: Annotated[User, Depends(require_admin)],
    db: Annotated[AsyncSession, Depends(get_db)],
    limit: int = 100,
    offset: int = 0,
):
    logs = await list_logs(db, None, limit, offset)
    total = await count_logs(db, None)
    return AuditLogListResponse(
        logs=[AuditLogItem(**log) for log in logs],
        total=total,
    )


@router.get("/logs", response_model=ServerLogResponse)
async def get_server_logs(
    admin: Annotated[User, Depends(require_admin)],
    db: Annotated[AsyncSession, Depends(get_db)],
    lines: int = 200,
):
    """Read recent server log output."""
    from app.services.log_manager import read_recent_logs
    log_lines = read_recent_logs(max(1, min(lines, 1000)))

    return ServerLogResponse(lines=log_lines, total=len(log_lines))


class SSLStatusResponse(BaseModel):
    cert_configured: bool
    cert_exists: bool
    cert_path: str | None
    key_path: str | None
    ca_cert_path: str | None
    cert_info: dict | None
    is_active: bool


class SSLGenerateRequest(BaseModel):
    extra_ips: list[str] | None = None
    extra_dns: list[str] | None = None


@router.get("/ssl/status", response_model=SSLStatusResponse)
async def get_ssl_status(
    admin: Annotated[User, Depends(require_admin)],
):
    from app.services.ssl_manager import get_ssl_status as _get_status
    s = _get_status()
    return SSLStatusResponse(**s)


@router.post("/ssl/generate", response_model=SSLStatusResponse)
async def generate_ssl_cert(
    req: SSLGenerateRequest,
    admin: Annotated[User, Depends(require_admin)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    from app.services.audit import log_action
    from app.services.ssl_manager import (
        LEAF_CERT_PATH,
        LEAF_KEY_PATH,
        generate_self_signed_cert,
        get_ssl_status,
    )

    generate_self_signed_cert(
        extra_ips=req.extra_ips,
        extra_dns=req.extra_dns,
    )

    env_path = Path(__file__).resolve().parent.parent.parent / ".env"
    _update_env_ssl(env_path, str(LEAF_CERT_PATH), str(LEAF_KEY_PATH))

    await log_action(
        db, admin.id, "ssl.generate", "ssl", "ca-and-leaf",
        "Generated local CA and leaf SSL certificate",
    )

    s = get_ssl_status()
    return SSLStatusResponse(**s)


def _update_env_ssl(env_path: Path, cert_val: str, key_val: str):
    """Write SSL cert/key paths into .env file, replacing or appending safely."""
    lines = []
    found_cert = False
    found_key = False

    if env_path.exists():
        for line in env_path.read_text(encoding="utf-8").splitlines():
            if line.strip().startswith("GITV_SSL_CERTFILE="):
                lines.append(f"GITV_SSL_CERTFILE={cert_val}")
                found_cert = True
            elif line.strip().startswith("GITV_SSL_KEYFILE="):
                lines.append(f"GITV_SSL_KEYFILE={key_val}")
                found_key = True
            else:
                lines.append(line)

    if not found_cert or not found_key:
        if lines and lines[-1].strip():
            lines.append("")

    if not found_cert:
        lines.append(f"GITV_SSL_CERTFILE={cert_val}")
    if not found_key:
        lines.append(f"GITV_SSL_KEYFILE={key_val}")

    env_path.write_text("\n".join(lines) + "\n", encoding="utf-8")


class CertIPCheckResponse(BaseModel):
    mismatch: bool
    reason: str
    cert_ips: list[str]
    local_ips: list[str]
    fingerprint: str
    acknowledged: bool


class CertIPAcknowledgeRequest(BaseModel):
    fingerprint: str


@router.get("/ssl/ip-check", response_model=CertIPCheckResponse)
async def get_cert_ip_check(
    admin: Annotated[User, Depends(require_admin)],
):
    """Whether the running certificate still covers a live LAN address."""
    import asyncio

    from app.services.ssl_manager import check_cert_ip_mismatch

    # Offloaded: get_local_ips() does a blocking hostname lookup.
    return CertIPCheckResponse(**await asyncio.to_thread(check_cert_ip_mismatch))


@router.post("/ssl/ip-check/acknowledge", response_model=CertIPCheckResponse)
async def acknowledge_cert_ip_check(
    req: CertIPAcknowledgeRequest,
    admin: Annotated[User, Depends(require_admin)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    """Dismiss the mismatch banner until the server restarts."""
    import asyncio

    from app.services.audit import log_action
    from app.services.ssl_manager import acknowledge_cert_ip_mismatch

    status_dict = await asyncio.to_thread(acknowledge_cert_ip_mismatch, req.fingerprint)

    if status_dict["acknowledged"]:
        await log_action(
            db, admin.id, "ssl.ip_mismatch_acknowledge", "ssl", req.fingerprint,
            "Acknowledged certificate/LAN address mismatch "
            f"(certificate: {', '.join(status_dict['cert_ips']) or 'none'}; "
            f"current: {', '.join(status_dict['local_ips']) or 'none'})",
        )

    return CertIPCheckResponse(**status_dict)


@router.get("/ssl/ca-cert")
async def download_ca_cert(
    admin: Annotated[User, Depends(require_admin)],
):
    from fastapi.responses import Response

    from app.services.ssl_manager import CA_CERT_PATH

    if not CA_CERT_PATH.exists():
        raise HTTPException(status_code=404, detail="CA certificate not found")

    return Response(
        content=CA_CERT_PATH.read_bytes(),
        media_type="application/x-x509-ca-cert",
        headers={"Content-Disposition": "attachment; filename=gitinthevan-ca.pem"},
    )


class UpdateCheckResponse(BaseModel):
    current_version: str
    latest_version: str
    update_available: bool
    release_url: str = ""
    release_notes: str = ""
    zip_url: str = ""
    error: str = ""
    # Releases that must be installed in sequence to reach latest. Each release
    # only guarantees it can migrate from the one before it.
    step_count: int = 0


@router.get("/update/check", response_model=UpdateCheckResponse)
async def check_update(
    admin: Annotated[User, Depends(require_admin)],
):
    from app.services.updater import check_for_update
    result = await check_for_update()
    return UpdateCheckResponse(**result)


class UpdateDownloadResponse(BaseModel):
    zip_url: str
    current_version: str
    latest_version: str
    instructions: str


@router.get("/update/download-info", response_model=UpdateDownloadResponse)
async def get_update_download_info(
    admin: Annotated[User, Depends(require_admin)],
):
    from app.services.updater import check_for_update, get_current_version
    result = await check_for_update()
    current = get_current_version()
    latest = result.get("latest_version", current)
    return UpdateDownloadResponse(
        zip_url=result.get("zip_url", ""),
        current_version=current,
        latest_version=latest,
        instructions=(
            "Download the zip, stop the server, back up your database (data/gitinthevan.db), "
            "extract the zip over your existing installation, then run the deploy script for your platform. "
            "See the update scripts in the scripts/ directory."
        ),
    )


class UpdateExecuteRequest(BaseModel):
    auto_approve: bool | None = None


class UpdateExecuteResponse(BaseModel):
    success: bool
    message: str = ""
    error: str = ""


@router.post("/update/execute", response_model=UpdateExecuteResponse)
async def execute_update(
    admin: Annotated[User, Depends(require_admin)],
    req: UpdateExecuteRequest | None = None,
):
    from app.services.updater import execute_update
    auto_approve = True if (req is None or req.auto_approve is None) else req.auto_approve
    result = await execute_update(auto_approve=auto_approve)
    return UpdateExecuteResponse(**result)


class UpdateChainStep(BaseModel):
    version: str
    tag: str = ""
    status: str = "pending"
    attempts: int = 0
    error: str = ""
    release_url: str = ""


class UpdateChainResponse(BaseModel):
    active: bool
    status: str = ""
    auto_approve: bool = True
    from_version: str = ""
    target_version: str = ""
    current_step: int = 0
    total_steps: int = 0
    error: str = ""
    steps: list[UpdateChainStep] = []
    log_tail: list[str] = []


@router.get("/update/chain", response_model=UpdateChainResponse)
async def get_update_chain(
    admin: Annotated[User, Depends(require_admin)],
):
    """Progress of a multi-release upgrade, including a log tail for failures."""
    from app.services.updater import chain_status
    return UpdateChainResponse(**chain_status())


@router.delete("/update/chain", response_model=UpdateExecuteResponse)
async def abort_update_chain(
    admin: Annotated[User, Depends(require_admin)],
):
    """Discard a stuck chain so a fresh update can be planned."""
    from app.services.updater import abort_chain
    return UpdateExecuteResponse(**abort_chain())


@router.post("/update/chain/resume", response_model=UpdateExecuteResponse)
async def resume_update_chain(
    admin: Annotated[User, Depends(require_admin)],
    req: UpdateExecuteRequest | None = None,
):
    """Approve or retry the outstanding step of a paused, failed, stalled or expired chain.

    Reuses the frozen plan, so a retry still lands on the approved version.
    """
    from app.services.updater import resume_chain_now
    auto_approve = None if req is None else req.auto_approve
    return UpdateExecuteResponse(**await resume_chain_now(auto_approve=auto_approve))


class SchemaRepairResponse(BaseModel):
    ran: bool = False
    marker_set: bool = False
    backup_file: str = ""
    applied: list[str] = []
    reported: list[str] = []
    remaining: list[str] = []
    error: str = ""


@router.get("/schema-repair", response_model=SchemaRepairResponse)
async def get_schema_repair_status(
    admin: Annotated[User, Depends(require_admin)],
):
    """Report outstanding schema drift without repairing it.

    The repair itself runs once on startup; this is a read-only view so an admin
    can see why it did or did not complete.
    """
    from sqlalchemy import text as _text

    from app.database import engine
    from app.services.schema_repair import REPAIR_MARKER, _diff_schema

    async with engine.begin() as conn:
        result = await conn.execute(
            _text("SELECT 1 FROM _migrations WHERE name = :n;"), {"n": REPAIR_MARKER}
        )
        marker = result.first() is not None

    drifts = await _diff_schema(engine)
    return SchemaRepairResponse(
        marker_set=marker,
        remaining=[f"{d.table}.{d.column}" for d in drifts if d.kind == "missing_column"],
        reported=[f"{d.table}.{d.column or '*'}: {d.detail}" for d in drifts if d.kind != "missing_column"],
    )


class BackupRunResponse(BaseModel):
    id: str
    triggered_by: str
    status: str
    file_path: str
    size_bytes: int
    error_message: str
    started_at: str
    completed_at: str | None


class RestoreRequestResponse(BaseModel):
    token: str


class RestoreConfirmRequest(BaseModel):
    token: str


def _backup_run_to_response(run) -> "BackupRunResponse":
    return BackupRunResponse(
        id=run.id,
        triggered_by=run.triggered_by,
        status=run.status,
        file_path=run.file_path,
        size_bytes=run.size_bytes,
        error_message=run.error_message,
        started_at=iso_utc(run.started_at),
        completed_at=iso_utc(run.completed_at) if run.completed_at else None,
    )


@router.post("/backup/run", response_model=BackupRunResponse)
async def run_backup_now(
    admin: Annotated[User, Depends(require_admin)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    from app.services.audit import log_action
    from app.services.backup import create_backup

    run = await create_backup(triggered_by="manual")
    await log_action(db, admin.id, "backup_run", "backup", run.id, f"status={run.status}")
    return _backup_run_to_response(run)


@router.get("/backup/list", response_model=list[BackupRunResponse])
async def list_backups_endpoint(
    admin: Annotated[User, Depends(require_admin)],
):
    from app.services.backup import list_backups

    runs = await list_backups()
    return [_backup_run_to_response(run) for run in runs]


@router.get("/backup/download/{backup_id}")
async def download_backup(
    backup_id: str,
    admin: Annotated[User, Depends(require_admin)],
):
    from fastapi.responses import FileResponse

    from app.services.backup import list_backups

    runs = await list_backups()
    run = next((r for r in runs if r.id == backup_id), None)
    if run is None or run.status != "success":
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Backup not found")
    file_path = Path(run.file_path)
    if not file_path.exists():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Backup file no longer exists on disk")
    return FileResponse(file_path, filename=file_path.name)


@router.delete("/backup/{backup_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_backup_endpoint(
    backup_id: str,
    admin: Annotated[User, Depends(require_admin)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    from app.services.audit import log_action
    from app.services.backup import delete_backup

    deleted = await delete_backup(backup_id)
    if not deleted:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Backup not found")
    await log_action(db, admin.id, "backup_delete", "backup", backup_id, "")


@router.post("/backup/restore/{backup_id}/request", response_model=RestoreRequestResponse)
async def request_backup_restore(
    backup_id: str,
    admin: Annotated[User, Depends(require_admin)],
):
    from app.services.backup import request_restore

    token = request_restore(backup_id)
    return RestoreRequestResponse(token=token)


@router.post("/backup/restore/{backup_id}/confirm", response_model=UpdateExecuteResponse)
async def confirm_backup_restore(
    backup_id: str,
    req: RestoreConfirmRequest,
    admin: Annotated[User, Depends(require_admin)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    from app.services.audit import log_action
    from app.services.backup import confirm_restore

    try:
        await confirm_restore(backup_id, req.token)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    await log_action(db, admin.id, "backup_restore", "backup", backup_id, "")
    return UpdateExecuteResponse(
        success=True,
        message="Database restored. Restart the server for the restored data to take effect.",
    )
