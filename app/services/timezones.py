from __future__ import annotations

from datetime import UTC, date, datetime
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

MAX_TIMEZONE_LENGTH = 64


def iso_utc(value: datetime | date | None) -> str | None:
    """Serialize a stored timestamp with its offset, as UTC.

    Every timestamp column is ``DateTime(timezone=True)`` and every writer
    stores UTC, but SQLite and MySQL read such a column back without a zone.
    An offset-less date-time is then read as *local* time by any client, which
    is how a correct zone selection still showed the wrong hour. A naive value
    is UTC here; an aware one is converted. Returns ``None`` for ``None``, so
    callers keep whatever empty-value convention their response already uses.
    """
    if value is None:
        return None
    if isinstance(value, datetime):
        if value.tzinfo is None:
            value = value.replace(tzinfo=UTC)
        return value.astimezone(UTC).isoformat()
    # A calendar date has no zone to lose.
    return value.isoformat()


def validate_timezone(tz: str | None) -> str:
    """Validate an IANA timezone identifier.

    Returns ``""`` when ``tz`` is ``None`` or blank (meaning default/inherit).
    Raises ``ValueError`` if ``tz`` exceeds 64 characters or is not a known
    IANA timezone.
    """
    cleaned = (tz or "").strip()
    if not cleaned:
        return ""
    if len(cleaned) > MAX_TIMEZONE_LENGTH:
        raise ValueError(f"Timezone name must be at most {MAX_TIMEZONE_LENGTH} characters")
    try:
        ZoneInfo(cleaned)
    except (ZoneInfoNotFoundError, KeyError, ValueError) as exc:
        raise ValueError(f"Unknown IANA timezone '{cleaned}'") from exc
    return cleaned


def get_zoneinfo(tz: str | None) -> ZoneInfo | None:
    """Return a ``ZoneInfo`` for ``tz`` if it is a valid non-empty IANA name, else ``None``."""
    cleaned = (tz or "").strip()
    if not cleaned or len(cleaned) > MAX_TIMEZONE_LENGTH:
        return None
    try:
        return ZoneInfo(cleaned)
    except (ZoneInfoNotFoundError, KeyError, ValueError):
        return None


def resolve_effective_timezone(user_tz: str | None, global_tz: str | None) -> str:
    """Resolve the effective timezone: user override -> global default -> ''."""
    return (user_tz or "").strip() or (global_tz or "").strip() or ""
