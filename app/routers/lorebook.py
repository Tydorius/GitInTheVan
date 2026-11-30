import json
import logging
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.database import get_db
from app.dependencies import get_current_user
from app.models.lorebook import Lorebook
from app.models.lorebook_entry import LorebookEntry
from app.models.user import User
from app.routers._helpers import check_tag_unique, get_owned_or_404
from app.services import snapshots
from app.services.admin import get_admin_settings
from app.services.content_guard import (
    SanitizeFlags,
    gate_scan_findings,
    log_sanitize_flags,
    log_scan_findings,
    sanitize_text,
)
from app.services.lorebook import INJECTION_POSITIONS
from app.services.lorebook_writes import guard_entry_content
from app.services.safety_scanner import scan_lorebook

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/lorebooks", tags=["lorebooks"])


class EntryInput(BaseModel):
    name: str = ""
    keys: list[str] = []
    secondary_keys: list[str] = []
    content: str = ""
    content_summary: str = ""
    content_bullets: str = ""
    position: str = "before_last_message"
    insertion_order: int = 10
    is_constant: bool = False
    is_selective: bool = False
    is_disabled: bool = False
    character_limit: int = 0
    # Set by a client that has already shown the scanner findings to the user
    # and been told to proceed anyway. Not a model column.
    override_scan: bool = False

    @field_validator("position")
    @classmethod
    def _validate_position(cls, value: str) -> str:
        if value not in INJECTION_POSITIONS:
            allowed = ", ".join(INJECTION_POSITIONS)
            raise ValueError(f"position must be one of: {allowed}")
        return value


class EntryResponse(BaseModel):
    id: str
    name: str
    keys: list[str]
    secondary_keys: list[str]
    content: str
    content_summary: str
    content_bullets: str
    position: str
    insertion_order: int
    is_constant: bool
    is_selective: bool
    is_disabled: bool
    character_limit: int


class LorebookCreate(BaseModel):
    name: str
    description: str = ""
    llm_instructions: str = ""
    is_public: bool = False
    is_active: bool = True
    tag: str = ""
    run_pre_driver: bool = True
    run_driver_callable: bool = False
    run_pre_navigator: bool = False
    run_post_navigator: bool = False
    inject_after_cantrips: bool = False
    scan_depth: int = 0
    word_boundary_keys: bool = False
    budget_weight: float = 1.0
    reserved_tokens: int = Field(default=0, ge=0)


class LorebookUpdate(BaseModel):
    name: str | None = None
    description: str | None = None
    llm_instructions: str | None = None
    is_public: bool | None = None
    is_active: bool | None = None
    tag: str | None = None
    run_pre_driver: bool | None = None
    run_driver_callable: bool | None = None
    run_pre_navigator: bool | None = None
    run_post_navigator: bool | None = None
    inject_after_cantrips: bool | None = None
    scan_depth: int | None = None
    word_boundary_keys: bool | None = None
    budget_weight: float | None = None
    reserved_tokens: int | None = Field(default=None, ge=0)


class LorebookResponse(BaseModel):
    id: str
    name: str
    description: str
    llm_instructions: str
    is_public: bool
    is_active: bool
    tag: str
    run_pre_driver: bool
    run_driver_callable: bool
    run_pre_navigator: bool
    run_post_navigator: bool
    inject_after_cantrips: bool
    scan_depth: int
    word_boundary_keys: bool
    budget_weight: float
    reserved_tokens: int = 0
    entries: list[EntryResponse]


class LorebookListItem(BaseModel):
    id: str
    name: str
    description: str
    llm_instructions: str
    is_public: bool
    is_active: bool
    tag: str
    run_pre_driver: bool
    run_driver_callable: bool
    run_pre_navigator: bool
    run_post_navigator: bool
    inject_after_cantrips: bool
    scan_depth: int
    word_boundary_keys: bool
    budget_weight: float
    reserved_tokens: int = 0
    entry_count: int


class LorebookListResponse(BaseModel):
    lorebooks: list[LorebookListItem]


class ExportData(BaseModel):
    name: str
    description: str
    reserved_tokens: int = 0
    entries: list[EntryInput]


class RawImport(BaseModel):
    name: str | None = None
    description: str | None = None
    reserved_tokens: int = Field(default=0, ge=0)
    entries: Any = None
    override_scan: bool = False


def _entry_to_response(entry: LorebookEntry) -> EntryResponse:
    return EntryResponse(
        id=entry.id,
        name=entry.name,
        keys=json.loads(entry.keys) if entry.keys else [],
        secondary_keys=json.loads(entry.secondary_keys) if entry.secondary_keys else [],
        content=entry.content,
        content_summary=entry.content_summary,
        content_bullets=entry.content_bullets,
        position=entry.position,
        insertion_order=entry.insertion_order,
        is_constant=entry.is_constant,
        is_selective=entry.is_selective,
        is_disabled=entry.is_disabled,
        character_limit=entry.character_limit,
    )


def _entry_input_to_dict(data: EntryInput) -> dict:
    return {
        "name": data.name,
        "keys": json.dumps(data.keys),
        "secondary_keys": json.dumps(data.secondary_keys),
        "content": data.content,
        "content_summary": data.content_summary,
        "content_bullets": data.content_bullets,
        "position": data.position,
        "insertion_order": data.insertion_order,
        "is_constant": data.is_constant,
        "is_selective": data.is_selective,
        "is_disabled": data.is_disabled,
        "character_limit": data.character_limit,
    }


@router.get("")
async def list_lorebooks(
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    result = await db.execute(
        select(Lorebook)
        .where(Lorebook.user_id == current_user.id)
        .options(selectinload(Lorebook.entries))
        .order_by(Lorebook.created_at)
    )
    lorebooks = result.scalars().all()
    return LorebookListResponse(
        lorebooks=[
            LorebookListItem(
                id=lb.id,
                name=lb.name,
                description=lb.description,
                llm_instructions=lb.llm_instructions,
                is_public=lb.is_public,
                is_active=lb.is_active,
                tag=lb.tag,
                run_pre_driver=lb.run_pre_driver,
                run_driver_callable=lb.run_driver_callable,
                run_pre_navigator=lb.run_pre_navigator,
                run_post_navigator=lb.run_post_navigator,
                budget_weight=lb.budget_weight,
                reserved_tokens=getattr(lb, "reserved_tokens", 0) or 0,
                inject_after_cantrips=lb.inject_after_cantrips,
                scan_depth=lb.scan_depth,
                word_boundary_keys=lb.word_boundary_keys,
                entry_count=len(lb.entries),
            )
            for lb in lorebooks
        ]
    )


@router.get("/public")
async def list_public_lorebooks(
    db: Annotated[AsyncSession, Depends(get_db)],
):
    result = await db.execute(
        select(Lorebook)
        .where(Lorebook.is_public.is_(True))
        .options(selectinload(Lorebook.entries))
        .order_by(Lorebook.updated_at.desc())
    )
    lorebooks = result.scalars().all()
    return LorebookListResponse(
        lorebooks=[
            LorebookListItem(
                id=lb.id,
                name=lb.name,
                description=lb.description,
                llm_instructions=lb.llm_instructions,
                is_public=lb.is_public,
                is_active=lb.is_active,
                tag=lb.tag,
                run_pre_driver=lb.run_pre_driver,
                run_driver_callable=lb.run_driver_callable,
                run_pre_navigator=lb.run_pre_navigator,
                run_post_navigator=lb.run_post_navigator,
                budget_weight=lb.budget_weight,
                reserved_tokens=getattr(lb, "reserved_tokens", 0) or 0,
                inject_after_cantrips=lb.inject_after_cantrips,
                scan_depth=lb.scan_depth,
                word_boundary_keys=lb.word_boundary_keys,
                entry_count=len(lb.entries),
            )
            for lb in lorebooks
        ]
    )


@router.get("/{lorebook_id}")
async def get_lorebook(
    lorebook_id: str,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    result = await db.execute(
        select(Lorebook)
        .where(Lorebook.id == lorebook_id)
        .options(selectinload(Lorebook.entries))
    )
    lorebook = result.scalar_one_or_none()
    if lorebook is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Lorebook not found")
    if lorebook.user_id != current_user.id and not lorebook.is_public:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied")

    return LorebookResponse(
        id=lorebook.id,
        name=lorebook.name,
        description=lorebook.description,
        llm_instructions=lorebook.llm_instructions,
        is_public=lorebook.is_public,
        is_active=lorebook.is_active,
        tag=lorebook.tag,
        run_pre_driver=lorebook.run_pre_driver,
        run_driver_callable=lorebook.run_driver_callable,
        run_pre_navigator=lorebook.run_pre_navigator,
        run_post_navigator=lorebook.run_post_navigator,
        budget_weight=lorebook.budget_weight,
        reserved_tokens=getattr(lorebook, "reserved_tokens", 0) or 0,
        inject_after_cantrips=lorebook.inject_after_cantrips,
        scan_depth=lorebook.scan_depth,
        word_boundary_keys=lorebook.word_boundary_keys,
        entries=[_entry_to_response(e) for e in lorebook.entries],
    )


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_lorebook(
    req: LorebookCreate,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    lorebook = Lorebook(
        user_id=current_user.id,
        name=req.name,
        description=req.description,
        llm_instructions=req.llm_instructions,
        is_public=req.is_public,
        is_active=req.is_active,
        tag=req.tag,
        run_pre_driver=req.run_pre_driver,
        run_driver_callable=req.run_driver_callable,
        run_pre_navigator=req.run_pre_navigator,
        run_post_navigator=req.run_post_navigator,
        budget_weight=req.budget_weight,
        reserved_tokens=req.reserved_tokens,
        inject_after_cantrips=req.inject_after_cantrips,
        scan_depth=max(0, req.scan_depth),
        word_boundary_keys=req.word_boundary_keys,
    )
    db.add(lorebook)
    await db.commit()
    await db.refresh(lorebook)
    return LorebookResponse(
        id=lorebook.id,
        name=lorebook.name,
        description=lorebook.description,
        llm_instructions=lorebook.llm_instructions,
        is_public=lorebook.is_public,
        is_active=lorebook.is_active,
        tag=lorebook.tag,
        run_pre_driver=lorebook.run_pre_driver,
        run_driver_callable=lorebook.run_driver_callable,
        run_pre_navigator=lorebook.run_pre_navigator,
        run_post_navigator=lorebook.run_post_navigator,
        budget_weight=lorebook.budget_weight,
        reserved_tokens=getattr(lorebook, "reserved_tokens", 0) or 0,
        inject_after_cantrips=lorebook.inject_after_cantrips,
        scan_depth=lorebook.scan_depth,
        word_boundary_keys=lorebook.word_boundary_keys,
        entries=[],
    )


@router.put("/{lorebook_id}")
async def update_lorebook(
    lorebook_id: str,
    req: LorebookUpdate,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    lorebook = await get_owned_or_404(db, Lorebook, lorebook_id, current_user.id, "Lorebook")

    await snapshots.capture(db, current_user.id, "lorebook", lorebook_id)

    if req.name is not None:
        lorebook.name = req.name
    if req.description is not None:
        lorebook.description = req.description
    if req.is_public is not None:
        lorebook.is_public = req.is_public
    if req.is_active is not None:
        lorebook.is_active = req.is_active
    if req.tag is not None and req.tag != lorebook.tag:
        await check_tag_unique(db, Lorebook, current_user.id, req.tag, exclude_id=lorebook_id)
        lorebook.tag = req.tag
    if req.run_pre_driver is not None:
        lorebook.run_pre_driver = req.run_pre_driver
    if req.run_driver_callable is not None:
        lorebook.run_driver_callable = req.run_driver_callable
    if req.run_pre_navigator is not None:
        lorebook.run_pre_navigator = req.run_pre_navigator
    if req.run_post_navigator is not None:
        lorebook.run_post_navigator = req.run_post_navigator
    if req.llm_instructions is not None:
        lorebook.llm_instructions = req.llm_instructions
    if req.inject_after_cantrips is not None:
        lorebook.inject_after_cantrips = req.inject_after_cantrips
    if req.scan_depth is not None:
        lorebook.scan_depth = max(0, req.scan_depth)
    if req.word_boundary_keys is not None:
        lorebook.word_boundary_keys = req.word_boundary_keys
    if req.budget_weight is not None:
        lorebook.budget_weight = req.budget_weight
    if req.reserved_tokens is not None:
        lorebook.reserved_tokens = req.reserved_tokens

    await db.commit()
    await db.refresh(lorebook)
    return LorebookResponse(
        id=lorebook.id,
        name=lorebook.name,
        description=lorebook.description,
        llm_instructions=lorebook.llm_instructions,
        is_public=lorebook.is_public,
        is_active=lorebook.is_active,
        tag=lorebook.tag,
        run_pre_driver=lorebook.run_pre_driver,
        run_driver_callable=lorebook.run_driver_callable,
        run_pre_navigator=lorebook.run_pre_navigator,
        run_post_navigator=lorebook.run_post_navigator,
        budget_weight=lorebook.budget_weight,
        reserved_tokens=getattr(lorebook, "reserved_tokens", 0) or 0,
        inject_after_cantrips=lorebook.inject_after_cantrips,
        scan_depth=lorebook.scan_depth,
        word_boundary_keys=lorebook.word_boundary_keys,
        entries=[],
    )


def _copy_name(name: str, max_len: int = 128) -> str:
    suffix = " (Copy)"
    limit = max_len - len(suffix)
    return f"{name[:limit]}{suffix}" if len(name) > limit else f"{name}{suffix}"


@router.delete("/{lorebook_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_lorebook(
    lorebook_id: str,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    lorebook = await get_owned_or_404(db, Lorebook, lorebook_id, current_user.id, "Lorebook")

    await snapshots.capture(db, current_user.id, "lorebook", lorebook_id)
    await db.delete(lorebook)
    await db.commit()


@router.post("/{lorebook_id}/duplicate", response_model=LorebookResponse, status_code=status.HTTP_201_CREATED)
async def duplicate_lorebook(
    lorebook_id: str,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    source = await get_owned_or_404(
        db,
        Lorebook,
        lorebook_id,
        current_user.id,
        "Lorebook",
        options=(selectinload(Lorebook.entries),),
    )

    copy = Lorebook(
        user_id=current_user.id,
        name=_copy_name(source.name, 128),
        description=source.description,
        llm_instructions=source.llm_instructions,
        is_public=False,
        is_active=False,
        tag=source.tag,
        run_pre_driver=source.run_pre_driver,
        run_driver_callable=source.run_driver_callable,
        run_pre_navigator=source.run_pre_navigator,
        run_post_navigator=source.run_post_navigator,
        inject_after_cantrips=source.inject_after_cantrips,
        scan_depth=source.scan_depth,
        word_boundary_keys=source.word_boundary_keys,
        budget_weight=source.budget_weight,
        reserved_tokens=getattr(source, "reserved_tokens", 0) or 0,
    )
    db.add(copy)
    await db.flush()

    for entry in source.entries:
        db.add(
            LorebookEntry(
                lorebook_id=copy.id,
                name=entry.name,
                keys=entry.keys,
                secondary_keys=entry.secondary_keys,
                content=entry.content,
                content_summary=entry.content_summary,
                content_bullets=entry.content_bullets,
                position=entry.position,
                insertion_order=entry.insertion_order,
                is_constant=entry.is_constant,
                is_selective=entry.is_selective,
                is_disabled=entry.is_disabled,
                character_limit=entry.character_limit,
            )
        )

    await db.commit()

    refreshed = await db.execute(
        select(Lorebook)
        .where(Lorebook.id == copy.id)
        .options(selectinload(Lorebook.entries))
    )
    duplicated = refreshed.scalar_one()
    return LorebookResponse(
        id=duplicated.id,
        name=duplicated.name,
        description=duplicated.description,
        llm_instructions=duplicated.llm_instructions,
        is_public=duplicated.is_public,
        is_active=duplicated.is_active,
        tag=duplicated.tag,
        run_pre_driver=duplicated.run_pre_driver,
        run_driver_callable=duplicated.run_driver_callable,
        run_pre_navigator=duplicated.run_pre_navigator,
        run_post_navigator=duplicated.run_post_navigator,
        budget_weight=duplicated.budget_weight,
        reserved_tokens=getattr(duplicated, "reserved_tokens", 0) or 0,
        inject_after_cantrips=duplicated.inject_after_cantrips,
        scan_depth=duplicated.scan_depth,
        word_boundary_keys=duplicated.word_boundary_keys,
        entries=[_entry_to_response(e) for e in duplicated.entries],
    )


@router.post("/{lorebook_id}/entries", status_code=status.HTTP_201_CREATED)
async def add_entry(
    lorebook_id: str,
    req: EntryInput,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    await get_owned_or_404(db, Lorebook, lorebook_id, current_user.id, "Lorebook")

    content, scan, flags = await guard_entry_content(
        db, current_user.id, lorebook_id, req.name, req.content,
    )
    gate_scan_findings(scan, req.override_scan, "Lorebook entry")
    await log_sanitize_flags(db, current_user.id, flags)
    req.content = content

    entry = LorebookEntry(lorebook_id=lorebook_id, **_entry_input_to_dict(req))
    db.add(entry)
    await db.commit()
    await db.refresh(entry)
    return _entry_to_response(entry)


@router.put("/{lorebook_id}/entries/{entry_id}")
async def update_entry(
    lorebook_id: str,
    entry_id: str,
    req: EntryInput,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    await get_owned_or_404(db, Lorebook, lorebook_id, current_user.id, "Lorebook")

    result = await db.execute(
        select(LorebookEntry).where(LorebookEntry.id == entry_id, LorebookEntry.lorebook_id == lorebook_id)
    )
    entry = result.scalar_one_or_none()
    if entry is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Entry not found")

    content, scan, flags = await guard_entry_content(
        db, current_user.id, lorebook_id, req.name, req.content, exclude_entry_id=entry_id,
    )
    gate_scan_findings(scan, req.override_scan, "Lorebook entry")
    await log_sanitize_flags(db, current_user.id, flags)
    req.content = content

    await snapshots.capture(db, current_user.id, "lorebook", lorebook_id)

    for key, value in _entry_input_to_dict(req).items():
        setattr(entry, key, value)

    await db.commit()
    await db.refresh(entry)
    return _entry_to_response(entry)


@router.delete("/{lorebook_id}/entries/{entry_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_entry(
    lorebook_id: str,
    entry_id: str,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    await get_owned_or_404(db, Lorebook, lorebook_id, current_user.id, "Lorebook")

    result = await db.execute(
        select(LorebookEntry).where(LorebookEntry.id == entry_id, LorebookEntry.lorebook_id == lorebook_id)
    )
    entry = result.scalar_one_or_none()
    if entry is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Entry not found")

    await snapshots.capture(db, current_user.id, "lorebook", lorebook_id)

    await db.delete(entry)
    await db.commit()


@router.get("/{lorebook_id}/export")
async def export_lorebook(
    lorebook_id: str,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    result = await db.execute(
        select(Lorebook)
        .where(Lorebook.id == lorebook_id)
        .options(selectinload(Lorebook.entries))
    )
    lorebook = result.scalar_one_or_none()
    if lorebook is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Lorebook not found")
    if lorebook.user_id != current_user.id and not lorebook.is_public:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied")

    entries = []
    for e in lorebook.entries:
        entries.append(
            EntryInput(
                name=e.name,
                keys=json.loads(e.keys) if e.keys else [],
                secondary_keys=json.loads(e.secondary_keys) if e.secondary_keys else [],
                content=e.content,
                content_summary=e.content_summary,
                content_bullets=e.content_bullets,
                position=e.position,
                insertion_order=e.insertion_order,
                is_constant=e.is_constant,
                is_selective=e.is_selective,
                is_disabled=e.is_disabled,
                character_limit=e.character_limit,
            )
        )

    return ExportData(
        name=lorebook.name,
        description=lorebook.description,
        reserved_tokens=getattr(lorebook, "reserved_tokens", 0) or 0,
        entries=entries,
    )


def _normalize_entry(raw: Any) -> dict:
    if not isinstance(raw, dict):
        return _entry_input_to_dict(EntryInput())

    keys = raw.get("keys") or raw.get("key") or []
    if not isinstance(keys, list):
        keys = [keys] if keys else []
    keys = [str(k).strip() for k in keys if str(k).strip()]

    sec_keys = raw.get("secondary_keys") or raw.get("keysecondary") or []
    if not isinstance(sec_keys, list):
        sec_keys = [sec_keys] if sec_keys else []
    sec_keys = [str(k).strip() for k in sec_keys if str(k).strip()]

    position = raw.get("position", "before_last_message")
    if position == 1 or position == "1":
        position = "before_last_message"
    elif position == 0 or position == "0":
        position = "system_start"
    elif position not in INJECTION_POSITIONS:
        position = "before_last_message"

    return {
        "name": str(raw.get("name") or raw.get("comment") or ""),
        "keys": json.dumps(keys),
        "secondary_keys": json.dumps(sec_keys),
        "content": str(raw.get("content") or ""),
        "content_summary": "",
        "content_bullets": "",
        "position": position,
        "insertion_order": int(raw.get("insertion_order") or raw.get("order") or raw.get("priority") or 10),
        "is_constant": bool(raw.get("constant") or raw.get("is_constant") or False),
        "is_selective": bool(raw.get("selective") or raw.get("is_selective") or False),
        "is_disabled": bool(raw.get("disable") or raw.get("is_disabled") or not (raw.get("enabled", True))),
        "character_limit": int(raw.get("character_limit") or 0),
    }


@router.post("/import", status_code=status.HTTP_201_CREATED)
async def import_lorebook(
    req: RawImport,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    raw_entries = req.entries
    if isinstance(raw_entries, dict):
        raw_entries = list(raw_entries.values())
    if not isinstance(raw_entries, list):
        raw_entries = []

    normalized = [_normalize_entry(e) for e in raw_entries if isinstance(e, dict)]

    # Sanitize first -- the scan must read the stripped text -- but hold the
    # sanitizer's audit rows until the scanner has logged on its own session
    # (content_guard.SanitizeFlags).
    flags = SanitizeFlags()
    for entry_dict in normalized:
        entry_dict["content"], entry_flags = await sanitize_text(
            entry_dict["content"], "lorebook_import",
        )
        flags.extend(entry_flags)

    admin_settings = await get_admin_settings()
    total_chars = sum(len(e["content"]) for e in normalized)
    if total_chars > admin_settings.max_lorebook_size_kb * 1024:
        raise HTTPException(
            status_code=413,
            detail=f"Imported lorebook content exceeds size limit "
                   f"({total_chars} chars, max {admin_settings.max_lorebook_size_kb * 1024})",
        )

    scan = scan_lorebook([{"name": e["name"], "content": e["content"]} for e in normalized])
    await log_scan_findings(current_user.id, scan, "lorebook_import")
    gate_scan_findings(scan, req.override_scan, "Imported lorebook")
    await log_sanitize_flags(db, current_user.id, flags)

    lorebook = Lorebook(
        user_id=current_user.id,
        name=req.name or "Imported Lorebook",
        description=req.description or "",
        reserved_tokens=req.reserved_tokens,
    )
    db.add(lorebook)
    await db.flush()

    for entry_dict in normalized:
        entry = LorebookEntry(lorebook_id=lorebook.id, **entry_dict)
        db.add(entry)

    await db.commit()
    await db.refresh(lorebook)

    result = await db.execute(
        select(Lorebook)
        .where(Lorebook.id == lorebook.id)
        .options(selectinload(Lorebook.entries))
    )
    lorebook = result.scalar_one()
    return LorebookResponse(
        id=lorebook.id,
        name=lorebook.name,
        description=lorebook.description,
        llm_instructions=lorebook.llm_instructions,
        is_public=lorebook.is_public,
        is_active=lorebook.is_active,
        tag=lorebook.tag,
        run_pre_driver=lorebook.run_pre_driver,
        run_driver_callable=lorebook.run_driver_callable,
        run_pre_navigator=lorebook.run_pre_navigator,
        run_post_navigator=lorebook.run_post_navigator,
        budget_weight=lorebook.budget_weight,
        reserved_tokens=getattr(lorebook, "reserved_tokens", 0) or 0,
        inject_after_cantrips=lorebook.inject_after_cantrips,
        scan_depth=lorebook.scan_depth,
        word_boundary_keys=lorebook.word_boundary_keys,
        entries=[_entry_to_response(e) for e in lorebook.entries],
    )

