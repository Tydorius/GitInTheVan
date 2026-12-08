from __future__ import annotations

import logging
from typing import Any

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.audit_log import AuditLog
from app.services.timezones import iso_utc

logger = logging.getLogger(__name__)

MAX_LOGS = 1000


async def log_action(
    db: AsyncSession,
    user_id: str,
    action: str,
    target_type: str = "",
    target_id: str = "",
    details: str = "",
    ip_address: str = "",
) -> None:
    """Record an audit log entry."""
    entry = AuditLog(
        user_id=user_id,
        action=action,
        target_type=target_type,
        target_id=target_id,
        details=details,
        ip_address=ip_address,
    )
    db.add(entry)
    await db.flush()

    result = await db.execute(
        select(AuditLog.id)
        .where(AuditLog.user_id == user_id)
        .order_by(AuditLog.created_at.desc())
        .offset(MAX_LOGS)
    )
    old_ids = [row[0] for row in result.fetchall()]
    if old_ids:
        await db.execute(delete(AuditLog).where(AuditLog.id.in_(old_ids)))


async def list_logs(
    db: AsyncSession, user_id: str | None = None, limit: int = 100, offset: int = 0
) -> list[dict[str, Any]]:
    """List audit logs for a user, or all users when user_id is None."""
    from app.models.user import User

    stmt = select(AuditLog, User.username).outerjoin(
        User, AuditLog.user_id == User.id
    )
    if user_id is not None:
        stmt = stmt.where(AuditLog.user_id == user_id)
    result = await db.execute(
        stmt.order_by(AuditLog.created_at.desc()).limit(limit).offset(offset)
    )
    rows = result.all()
    return [
        {
            "id": log.id,
            "user_id": log.user_id,
            "username": username or "",
            "action": log.action,
            "target_type": log.target_type,
            "target_id": log.target_id,
            "details": log.details,
            "ip_address": log.ip_address,
            "created_at": iso_utc(log.created_at) if log.created_at else "",
        }
        for log, username in rows
    ]


async def count_logs(db: AsyncSession, user_id: str | None = None) -> int:
    """Count total audit logs for a user, or all users when user_id is None."""
    stmt = select(func.count()).select_from(AuditLog)
    if user_id is not None:
        stmt = stmt.where(AuditLog.user_id == user_id)
    return int((await db.execute(stmt)).scalar() or 0)
