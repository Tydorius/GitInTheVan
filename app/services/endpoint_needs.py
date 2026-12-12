"""What an imported cantrip or map expects of the user's endpoints.

An import brings scripts and stages but never endpoints, and both can name a
Role Tag: a map stage has `endpoint_tag`, a cantrip's script passes `tag` to
`context.passenger.call`. A tag none of the user's enabled endpoints carries
does not fail the call -- it goes to the default endpoint instead -- so
nothing tells the user that the setup the author built against is missing.
KoK Chronicle (2026-12-11) asked for Role Tag 'validation' on an Ollama
`gemma4:12b`; the user had neither, and learned of it only from a failed
call's note naming a tag they read as Verification.

The script check reads the code, it does not run it: a `tag` given as a
string, or as a name bound once to a string (`const TAG = "validation"`), is
found; a tag built at run time is not, and is not guessed at.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

# `passenger.call({ ... })` -- the object literal, up to a bounded length so
# a call that is not an object literal cannot swallow the rest of the file.
_CALL = re.compile(r"passenger\s*\.\s*call\s*\(\s*\{(?P<args>.{0,4000}?)\}\s*\)", re.S)
_STRING = r"""(?:"(?P<dq>[^"\\\n]*)"|'(?P<sq>[^'\\\n]*)'|`(?P<bq>[^`$\\]*)`|(?P<name>[A-Za-z_$][\w$]*))"""
_KEY = {
    key: re.compile(rf"(?<![\w$.]){key}\s*:\s*{_STRING}")
    for key in ("tag", "model")
}


@dataclass(frozen=True)
class EndpointNeed:
    """One thing an imported object will ask an endpoint for."""

    where: str  # as the user should read it: "Cantrip 'KoK Chronicle'"
    tag: str
    model: str = ""
    kind: str = "passenger"  # "passenger" | "stage"


def _binding(code: str, name: str) -> str:
    """The string a name is bound to (`const NAME = "..."`), or ""."""
    m = re.search(
        rf"(?:const|let|var)\s+{re.escape(name)}\s*=\s*(?:\"([^\"\\\n]*)\"|'([^'\\\n]*)'|`([^`$\\]*)`)",
        code,
    )
    if m is None:
        return ""
    return next((g for g in m.groups() if g is not None), "")


def _value(code: str, args: str, key: str) -> str:
    m = _KEY[key].search(args)
    if m is None:
        return ""
    for group in ("dq", "sq", "bq"):
        if m.group(group) is not None:
            return m.group(group).strip()
    return _binding(code, m.group("name")).strip()


def cantrip_needs(name: str, code: str) -> list[EndpointNeed]:
    """The Role Tags a cantrip's script hands to its Passenger calls."""
    needs: list[EndpointNeed] = []
    seen: set[tuple[str, str]] = set()
    for call in _CALL.finditer(code or ""):
        args = call.group("args")
        tag = _value(code, args, "tag")
        if not tag:
            continue
        model = _value(code, args, "model")
        if (tag, model) in seen:
            continue
        seen.add((tag, model))
        needs.append(EndpointNeed(where=f"Cantrip '{name}'", tag=tag, model=model))
    return needs


def map_needs(data: dict[str, Any], embedded: list[Any] = ()) -> list[EndpointNeed]:
    """The Role Tags a map's stages run on and its embedded cantrips call.

    `embedded` is the map's decomposed resources (`decompose_map`); a linked
    cantrip ships no code, so only the ones that carry it are read.
    """
    needs: list[EndpointNeed] = []
    for stage in data.get("stages", []) or []:
        if not isinstance(stage, dict):
            continue
        tag = str(stage.get("endpoint_tag") or "").strip()
        if tag:
            needs.append(EndpointNeed(
                where=f"Map stage '{stage.get('name') or 'Stage'}'", tag=tag,
                model=str(stage.get("model_override") or "").strip(), kind="stage",
            ))
    for res in embedded:
        content = getattr(res, "content", None)
        if getattr(res, "resource_type", "") == "cantrip" and isinstance(content, dict):
            needs.extend(cantrip_needs(
                str(content.get("name") or getattr(res, "name", "") or "cantrip"),
                str(content.get("code") or ""),
            ))
    return needs


def _listed(items: list[str]) -> str:
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1]


def _quoted(items: list[str]) -> str:
    return _listed([f"'{i}'" for i in items])


async def missing_endpoint_warnings(
    db: AsyncSession, user_id: str, needs: list[EndpointNeed]
) -> list[str]:
    """One warning per Role Tag that none of the user's enabled endpoints has.

    Matched the way a call is routed (`resolve_endpoints_by_tag`), so a tag
    this does not warn about is one a call would find.
    """
    from app.services.routing import resolve_endpoints_by_tag

    by_tag: dict[str, list[EndpointNeed]] = {}
    for need in needs:
        by_tag.setdefault(need.tag, []).append(need)

    warnings: list[str] = []
    for tag, uses in by_tag.items():
        if await resolve_endpoints_by_tag(db, user_id, tag):
            continue
        wheres = list(dict.fromkeys(u.where for u in uses))
        models = list(dict.fromkeys(u.model for u in uses if u.model))
        stage_only = all(u.kind == "stage" for u in uses)
        uses_text = "runs on" if stage_only else "uses"
        model_text = (
            f" and asks for model {_quoted(models)}" if models else ""
        )
        change = (
            "change the stage's Endpoint Tag" if stage_only
            else "change the tag in the cantrip's script" if all(u.kind == "passenger" for u in uses)
            else "change the tag where it is set"
        )
        serve = " that serves that model" if len(models) == 1 else " that serves those models" if models else ""
        warnings.append(
            f"{_listed(wheres)} {uses_text} Role Tag '{tag}'{model_text}, but none of your "
            f"enabled endpoints has that tag. Create an endpoint with Role Tag '{tag}' "
            f"(a Custom tag works){serve}, or {change} after import. Until then those "
            f"calls go to your default endpoint."
        )
    return warnings
