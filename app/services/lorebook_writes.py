"""Guarded lorebook-entry writes shared by the lorebook router and the
lexicon compiler (Phase 29a).

Rule 18: every create/update of user-authored text runs through these guards
no matter which path writes it. The router treats a refusal as an HTTP error
(413 for size, 422 for critical scan findings, both carrying the reason); the
lexicon pipeline catches the same exceptions and degrades to "forward
untouched, write nothing" -- a mid-request refusal must never fail the reply.
"""
from __future__ import annotations

import logging

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.lorebook_entry import LorebookEntry
from app.services.admin import get_admin_settings
from app.services.content_guard import SanitizeFlags, log_scan_findings, sanitize_text
from app.services.safety_scanner import ScanResult, scan_lorebook

logger = logging.getLogger(__name__)


async def enforce_lorebook_size(
    db: AsyncSession, lorebook_id: str, added_chars: int, exclude_entry_id: str | None = None
) -> None:
    """Enforce max_lorebook_size_kb against the total content across all entries
    in a lorebook (matches the original Phase 19b design: "total lorebook entry
    content per lorebook", not a per-entry cap). Raises HTTP 413 on breach.

    Reads admin caps on its own session, so callers must not hold flushed,
    uncommitted state (the snapshots.capture invariant).
    """
    admin_settings = await get_admin_settings()
    max_bytes = admin_settings.max_lorebook_size_kb * 1024

    q = select(LorebookEntry.content).where(LorebookEntry.lorebook_id == lorebook_id)
    if exclude_entry_id:
        q = q.where(LorebookEntry.id != exclude_entry_id)
    result = await db.execute(q)
    existing_total = sum(len(c or "") for c in result.scalars().all())

    total = existing_total + added_chars
    if total > max_bytes:
        from fastapi import HTTPException

        raise HTTPException(
            status_code=413,
            detail=f"Lorebook content exceeds size limit ({total} chars, max {max_bytes})",
        )


async def guard_entry_content(
    db: AsyncSession,
    user_id: str,
    lorebook_id: str,
    name: str,
    content: str,
    *,
    added_chars: int = 0,
    exclude_entry_id: str | None = None,
) -> tuple[str, ScanResult, SanitizeFlags]:
    """Sanitize, size-check and scan one lorebook entry's content.

    Returns ``(sanitized content, the scan, the sanitizer's findings)``.

    The order is forced by the database, not by preference. The scan has to
    read the sanitized text -- stripping control characters first is what
    makes ``<scr\\x00ipt>`` visible to it -- so sanitizing comes first. But
    the sanitizer's audit row is a write on the caller's session, and
    ``scan_entry`` logs on a session of its own; on a file-backed SQLite the
    first locks out the second (``content_guard.SanitizeFlags``). So the row
    is not written here. The caller writes the returned flags once no later
    guard will log on another session: right after its gate for a single
    write, at the start of the write phase for a batch.

    Raises 413 from the size check (the flags are then not returned and not
    written). What a critical finding does is the caller's decision.
    """
    cleaned, flags = await sanitize_text(content, "lorebook_entry", lorebook_id)
    await enforce_lorebook_size(
        db, lorebook_id, len(cleaned) + max(0, added_chars), exclude_entry_id=exclude_entry_id,
    )
    scan = await scan_entry(user_id, name, cleaned, lorebook_id)
    return cleaned, scan, flags


async def scan_entry(
    user_id: str, name: str, content: str, lorebook_id: str
) -> ScanResult:
    """Deterministic safety scan with findings logged to the audit trail.

    Does not block -- the caller gates (the router via gate_scan_findings so a
    user can override; the lexicon pipeline refuses outright, since nothing
    interactive can happen mid-request).
    """
    scan = scan_lorebook([{"name": name, "content": content}])
    await log_scan_findings(user_id, scan, "lorebook_entry", lorebook_id)
    return scan
