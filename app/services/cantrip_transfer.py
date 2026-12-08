"""Cantrip file transfer: one definition of what a cantrip file contains.

Every writer (per-object Export, Create Pack, a map's export) and every
reader (the Import route, the pack installer, map import) goes through the
serializer and builder here. They used to keep separate field lists, and the
lists drifted: ``reserved_tokens``, ``user_data_prefixes`` and
``card_edits_standing`` reached the per-object export but not the pack
installer, so an exported cantrip came back through a pack without them --
``user_data_prefixes`` among them, where blank means every ``user_data`` key.

A file is untrusted input. Nothing here raises on a malformed field: each one
degrades to its default, the way lorebook import maps an unknown position.
"""

from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.cantrip import Cantrip
from app.services.timezones import iso_utc

# Integer columns are 32-bit signed on MySQL and PostgreSQL. SQLite accepts
# more, so an unclamped value is a 500 on two dialects and silent on the third.
_INT_MIN = -(2**31)
_INT_MAX = 2**31 - 1

DEFAULT_TIMEOUT_MS = 5000
DEFAULT_EXECUTION_ORDER = 10
FALLBACK_NAME = "Imported Cantrip"

SOURCE_JSON = "json"
SOURCE_SCRIPT = "script"

# A quoted `code` key is what separates a damaged cantrip file from a script
# that merely happens to open with a brace or bracket.
_JSON_CODE_KEY = re.compile(r'"code"\s*:')


def _to_items(value: Any) -> list[Any]:
    """A config list as a hand-edited file may carry it: a list, a JSON list in
    a string, or the editor's own comma-separated text."""
    if value is None:
        return []
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return []
        if text[0] in "[{":
            try:
                parsed = json.loads(text)
            except ValueError:
                return []
            return list(parsed) if isinstance(parsed, list) else []
        return text.split(",")
    if isinstance(value, (list, tuple)):
        return list(value)
    return []


def normalize_string_list(value: Any) -> list[str]:
    """Strip, deduplicate and cap a config string list (max 20 items, 128 chars each)."""
    out: list[str] = []
    for item in _to_items(value):
        cleaned = str(item).strip()[:128]
        if cleaned and cleaned not in out:
            out.append(cleaned)
    return out[:20]


def parse_prefixes(raw: str | None) -> list[str]:
    """Stored ``user_data_prefixes`` JSON as a list (NULL on MySQL -> [])."""
    return normalize_string_list(raw)


def coerce_bool(value: Any, default: bool) -> bool:
    """A flag from a file. Real booleans pass, the usual words and numbers are
    read, and anything else is the default."""
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    if isinstance(value, str):
        text = value.strip().lower()
        if text in ("true", "1", "yes", "on"):
            return True
        if text in ("false", "0", "no", "off"):
            return False
    return default


def coerce_int(value: Any, default: int, *, minimum: int | None = None) -> int:
    """An integer setting from a file. An unreadable value, or one below
    ``minimum``, is the default; a readable one is clamped to the range every
    supported database stores."""
    if value is None or isinstance(value, bool):
        return default
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return default
    if not math.isfinite(number):
        return default
    result = int(number)
    if minimum is not None and result < minimum:
        return default
    return max(_INT_MIN, min(_INT_MAX, result))


def _text(value: Any) -> str:
    if value is None:
        return ""
    return value if isinstance(value, str) else str(value)


def serialize_cantrip(c: Cantrip) -> dict[str, Any]:
    """A cantrip as a file: everything that travels between installs.

    Position flags, timeout and execution order travel because they are part
    of what the cantrip is -- a Pre-Navigator script that arrives as
    Pre-Driver only runs at the wrong time. Local wiring stays behind: the
    tag, Active and Public decide whether a cantrip runs *here* and must not
    be switched on by arriving, and ``response_tags`` / ``lorebook_reads``
    name objects that belong to the exporting user.
    """
    stamp = c.updated_at or c.created_at
    return {
        "name": c.name,
        "description": c.description or "",
        "llm_instructions": c.llm_instructions or "",
        "code": c.code or "",
        "timeout_ms": c.timeout_ms,
        "execution_order": c.execution_order,
        "reserved_tokens": c.reserved_tokens or 0,
        "user_data_prefixes": parse_prefixes(c.user_data_prefixes),
        "card_edits_standing": bool(c.card_edits_standing),
        "run_pre_driver": bool(c.run_pre_driver),
        "run_driver_callable": bool(c.run_driver_callable),
        "run_pre_navigator": bool(c.run_pre_navigator),
        "run_post_navigator": bool(c.run_post_navigator),
        "author": "",
        "version": "1.0.0",
        "updated": iso_utc(stamp) if stamp else "",
    }


class CantripFileError(ValueError):
    """The text cannot become a cantrip. The message is shown to the user."""


@dataclass
class ParsedCantrip:
    data: dict[str, Any]
    # SOURCE_JSON for a GitV cantrip file, SOURCE_SCRIPT for a bare script.
    source_format: str
    # The chosen file's name without its extension ("" when text was pasted).
    file_name: str = ""


def file_stem(filename: str) -> str:
    """`C:\\scripts\\Dice Roller.js` -> `Dice Roller`."""
    base = filename.replace("\\", "/").rsplit("/", 1)[-1].strip()
    if "." in base:
        base = base.rsplit(".", 1)[0]
    return base.strip()


def parse_cantrip_text(raw: Any, filename: str = "") -> ParsedCantrip:
    """Turn the text of a chosen file, or a pasted snippet, into cantrip data.

    Both inputs are told apart here rather than in the client, so one rule
    decides for every caller. A GitV cantrip file -- JSON whose top level is
    an object with a string ``code`` -- is used as it is. Everything else is
    a bare script (a JanitorAI ``.js`` file has no wrapper), kept byte for
    byte and named after its file.
    """
    text = "" if raw is None else str(raw)
    body = text.lstrip("\ufeff").strip()
    if not body:
        raise CantripFileError("The file is empty.")

    stem = file_stem(filename)
    try:
        data = json.loads(body)
    except ValueError:
        data = None

    if isinstance(data, dict):
        if not isinstance(data.get("code"), str):
            raise CantripFileError('This JSON has no "code" field, so it is not a cantrip file.')
        return ParsedCantrip(data=data, source_format=SOURCE_JSON, file_name=stem)
    # Valid JSON of any other kind (a lorebook export, an array) is the wrong
    # file, not a script; storing it as code would only hide the mistake.
    if data is not None:
        raise CantripFileError("This is valid JSON but not a cantrip file.")
    if body[0] in "{[" and _JSON_CODE_KEY.search(body):
        raise CantripFileError("This looks like a JSON cantrip file but is not valid JSON.")

    return ParsedCantrip(
        data={"name": stem, "code": text}, source_format=SOURCE_SCRIPT, file_name=stem,
    )


async def create_cantrip_from_data(
    db: AsyncSession, user_id: str, data: dict[str, Any], *, is_active: bool = False
) -> Cantrip:
    """Add a cantrip row built from pack-shaped data and flush it.

    Guards stay with the caller: the size cap and the scanner differ per route
    (a pack file is scanned before it is parsed, a map object by object).
    """
    cantrip = Cantrip(
        user_id=user_id,
        name=_text(data.get("name")).strip()[:128] or FALLBACK_NAME,
        description=_text(data.get("description")),
        llm_instructions=_text(data.get("llm_instructions")),
        code=_text(data.get("code")),
        timeout_ms=coerce_int(data.get("timeout_ms"), DEFAULT_TIMEOUT_MS, minimum=1),
        execution_order=coerce_int(data.get("execution_order"), DEFAULT_EXECUTION_ORDER),
        reserved_tokens=coerce_int(data.get("reserved_tokens"), 0, minimum=0),
        user_data_prefixes=json.dumps(normalize_string_list(data.get("user_data_prefixes"))),
        card_edits_standing=coerce_bool(data.get("card_edits_standing"), False),
        run_pre_driver=coerce_bool(data.get("run_pre_driver"), True),
        run_driver_callable=coerce_bool(data.get("run_driver_callable"), False),
        run_pre_navigator=coerce_bool(data.get("run_pre_navigator"), False),
        run_post_navigator=coerce_bool(data.get("run_post_navigator"), False),
        is_active=is_active,
        is_public=False,
    )
    db.add(cantrip)
    await db.flush()
    return cantrip
