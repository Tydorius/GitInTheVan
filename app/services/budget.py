from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any

from sqlalchemy import or_, select

from app.database import async_session
from app.models.cantrip import Cantrip
from app.models.lorebook import Lorebook
from app.models.user_settings import UserSettings

if TYPE_CHECKING:
    from app.services.routing import FailoverEndpoint

logger = logging.getLogger(__name__)


def estimate_tokens(text: str) -> int:
    return max(1, len(text) // 4)


def estimate_messages_tokens(messages: list[dict[str, Any]]) -> int:
    total = 0
    for msg in messages:
        content = msg.get("content", "")
        if isinstance(content, str):
            total += estimate_tokens(content)
        elif isinstance(content, list):
            for part in content:
                if isinstance(part, dict) and "text" in part:
                    total += estimate_tokens(str(part["text"]))
    return total


async def load_budget_config(user_id: str) -> tuple[float, int]:
    """Load context budget settings for a user.

    Returns (budget_percent, context_window_override).
    """
    async with async_session() as db:
        result = await db.execute(
            select(UserSettings).where(UserSettings.user_id == user_id)
        )
        us = result.scalar_one_or_none()
        if not us:
            return 10.0, 0
        return us.context_budget_percent, us.context_window_override


# The window used when nothing else says: not the user, not the endpoint, not a
# curated model, not the model's name. Small on purpose -- too high and a
# provider rejects the request -- and never silent: at this size lore is starved,
# so every request that lands here is logged (`prepare_budget`).
DEFAULT_CONTEXT_WINDOW = 8192


def window_from_name(model: str) -> int | None:
    """The context window a model's name implies, or None when it implies nothing."""
    model_lower = (model or "").lower()

    if "gpt-4o" in model_lower or "gpt-4.1" in model_lower:
        return 128000
    if "gpt-4" in model_lower and "mini" not in model_lower:
        return 8192
    if "gpt-4-mini" in model_lower:
        return 128000
    if "gpt-3.5" in model_lower:
        return 16385
    if "claude-3-5" in model_lower or "claude-3.7" in model_lower or "claude-sonnet" in model_lower:
        return 200000
    if "claude-3" in model_lower or "claude-opus" in model_lower or "claude-haiku" in model_lower:
        return 200000
    if "gemini-4" in model_lower or "gemini-3" in model_lower or "gemini-2" in model_lower:
        return 1000000
    if "gemini-1.5" in model_lower:
        return 1000000
    if "llama-3.3" in model_lower or "llama-3.2" in model_lower:
        return 128000
    if "llama-3.1" in model_lower or "llama-3" in model_lower:
        return 8192
    if "mistral" in model_lower or "mixtral" in model_lower:
        return 32768
    if "qwen" in model_lower:
        return 32768

    return None


def context_window_and_source(
    body_json: dict[str, Any],
    context_window_override: int,
    endpoint_window: int = 0,
    model_windows: dict[str, int] | None = None,
    model: str | None = None,
) -> tuple[int, str]:
    """The context window for this request, and the rule that supplied it.

    First match wins. The user's override outranks everything; then the curated
    model's own window, matched by exact name; then the endpoint's; then the
    model's name; then the default. The last is the only source that is a guess.

    `model` is the name that will be sent, for a caller that knows it; the
    body's own is read otherwise. An endpoint's default model replaces what
    the client asked for at forward time, and the budget has to follow what
    is sent rather than what was asked for.
    """
    if context_window_override > 0:
        return context_window_override, "override"
    model = (body_json.get("model") or "") if model is None else model
    window = (model_windows or {}).get(model, 0)
    if window > 0:
        return window, "model"
    if endpoint_window > 0:
        return endpoint_window, "endpoint"
    named = window_from_name(model)
    if named is not None:
        return named, "name"
    return DEFAULT_CONTEXT_WINDOW, "fallback"


def estimate_context_window(
    body_json: dict[str, Any],
    context_window_override: int,
    *,
    endpoint_window: int = 0,
    model_windows: dict[str, int] | None = None,
) -> int:
    """The context window for this request. `context_window_and_source` also says which rule supplied it."""
    return context_window_and_source(body_json, context_window_override, endpoint_window, model_windows)[0]


def _fallback_warning(model: str, endpoint_name: str) -> str:
    """Why this request is budgeted for the default window, and what to set instead."""
    where = f"endpoint '{endpoint_name}'" if endpoint_name else "the endpoint"
    return (
        f"Context window for model '{model or '(none)'}' is unknown: {where} sets none and the name is "
        f"not recognised. Budgeting for {DEFAULT_CONTEXT_WINDOW} tokens. Set Context Window on the "
        "endpoint, or on this model's entry in its list."
    )


def compute_budget(
    body_json: dict[str, Any],
    user_id: str,
    budget_percent: float,
    context_window: int,
) -> dict[str, Any]:
    """Compute the injection budget for the current request.

    Returns a budget info dict stored on body_json for later reference.
    """
    messages = body_json.get("messages", [])
    current_tokens = estimate_messages_tokens(messages)
    max_tokens = body_json.get("max_tokens", 0)
    completion_reserve = max_tokens if max_tokens and max_tokens > 0 else 0

    available = context_window - completion_reserve - current_tokens
    if available < 0:
        available = 0

    injection_budget = int(context_window * budget_percent / 100.0)

    budget_info: dict[str, Any] = {
        "context_window": context_window,
        "current_tokens": current_tokens,
        "completion_reserve": completion_reserve,
        "available": available,
        "injection_budget": injection_budget,
    }

    body_json["_gitv_budget"] = budget_info
    return budget_info


async def load_weighted_resources(
    user_id: str,
    tags: list | None = None,
    endpoint_id: str = "",
    direct_member_ids: dict[str, set[str]] | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    """Load active cantrips, lorebooks, and skills with their budget weights.

    Returns (cantrips, lorebooks, skills) where each entry is a dict with
    id, name, weight, and position info.

    0.42.0 (B9a): with an endpoint id, only the skills/samples ATTACHED to
    that endpoint count. Every owned skill used to dilute the shares --
    including ones no request would ever inject.
    """
    from app.models.skill import EndpointSkill, Skill
    from app.services.tagging import should_activate_resource

    lore_direct = (direct_member_ids or {}).get("lore", set())
    cantrip_direct = (direct_member_ids or {}).get("cantrip", set())

    async with async_session() as db:
        lb_result = await db.execute(
            select(Lorebook).where(Lorebook.user_id == user_id)
        )
        lorebooks = lb_result.scalars().all()

        active_lorebooks = []
        for lb in lorebooks:
            if lb.id in lore_direct or should_activate_resource(
                lb.tag, "lore", lb.is_active, lb.is_public, lb.user_id, user_id, tags or []
            ):
                active_lorebooks.append(lb)

        # Candidates, not decisions: a tagged inactive cantrip has to reach
        # should_activate_resource for its tag to be able to switch it on.
        cantrip_filters = [Cantrip.is_active.is_(True), Cantrip.tag != ""]
        if cantrip_direct:
            cantrip_filters.append(Cantrip.id.in_(cantrip_direct))
        cantrip_result = await db.execute(
            select(Cantrip).where(
                Cantrip.user_id == user_id,
                or_(*cantrip_filters),
                Cantrip.run_pre_driver.is_(True),
            )
        )
        all_cantrips = cantrip_result.scalars().all()

        active_cantrips = []
        for c in all_cantrips:
            if c.id in cantrip_direct or should_activate_resource(
                c.tag, "cantrip", c.is_active, c.is_public, c.user_id, user_id, tags or []
            ):
                active_cantrips.append(c)

        if endpoint_id:
            skill_result = await db.execute(
                select(Skill)
                .join(EndpointSkill, EndpointSkill.skill_id == Skill.id)
                .where(
                    Skill.user_id == user_id,
                    EndpointSkill.endpoint_id == endpoint_id,
                )
            )
        else:
            skill_result = await db.execute(
                select(Skill).where(Skill.user_id == user_id)
            )
        all_skills = skill_result.scalars().all()

        lorebook_info = [
            {
                "id": lb.id,
                "name": lb.name,
                "weight": lb.budget_weight,
                "reserved_tokens": max(0, int(getattr(lb, "reserved_tokens", 0) or 0)),
            }
            for lb in active_lorebooks
        ]
        cantrip_info = [
            {
                "id": c.id,
                "name": c.name,
                "weight": c.budget_weight,
                "reserved_tokens": max(0, int(getattr(c, "reserved_tokens", 0) or 0)),
            }
            for c in active_cantrips
        ]
        skill_info = [
            {
                "id": s.id,
                "name": s.name,
                "weight": s.budget_weight,
                "reserved_tokens": max(0, int(getattr(s, "reserved_tokens", 0) or 0)),
            }
            for s in all_skills
        ]

    return cantrip_info, lorebook_info, skill_info


def _detail_level(share: int) -> str:
    if share >= 4000:
        return "full"
    if share >= 1500:
        return "summary"
    return "bullets"


def _reserved_amount(resource: dict[str, Any]) -> int:
    return max(0, int(resource.get("reserved_tokens", 0) or 0))


def allocate_budget(
    injection_budget: int,
    cantrip_info: list[dict[str, Any]],
    lorebook_info: list[dict[str, Any]],
    skill_info: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Allocate the injection budget across active resources.

    Resources with ``reserved_tokens > 0`` receive fixed token reservations
    first (scaled proportionally if total reservations exceed
    ``injection_budget``); any remaining pool is divided proportionally by
    ``weight`` across non-reserved resources.

    Returns a dict with per-resource token shares and detail levels.
    """
    all_resources = cantrip_info + lorebook_info + (skill_info or [])
    shares: list[int] = [0] * len(all_resources)

    reserved_indices = [i for i, r in enumerate(all_resources) if _reserved_amount(r) > 0]
    weighted_indices = [i for i, r in enumerate(all_resources) if _reserved_amount(r) <= 0]
    total_reserved = sum(_reserved_amount(all_resources[i]) for i in reserved_indices)

    if total_reserved == 0:
        # Case A: pure weighted allocation (identical to pre-reservation behavior).
        total_weight = sum(r["weight"] for r in all_resources)
        if total_weight > 0:
            remaining = injection_budget
            for i, resource in enumerate(all_resources):
                share = int(injection_budget * resource["weight"] / total_weight)
                shares[i] = share
                remaining -= share
            if remaining != 0 and all_resources:
                shares[0] += remaining
    elif total_reserved <= injection_budget:
        # Case B: honor fixed reservations; divide remaining pool by weight.
        for i in reserved_indices:
            shares[i] = _reserved_amount(all_resources[i])
        pool = injection_budget - total_reserved
        weighted_total = sum(all_resources[i]["weight"] for i in weighted_indices)
        if weighted_total > 0 and weighted_indices:
            remaining = pool
            for i in weighted_indices:
                share = int(pool * all_resources[i]["weight"] / weighted_total)
                shares[i] = share
                remaining -= share
            if remaining != 0:
                shares[weighted_indices[0]] += remaining
    else:
        # Case C: over-subscribed reservations scale proportionally; weighted get 0.
        remaining = injection_budget
        for i in reserved_indices:
            share = int(injection_budget * _reserved_amount(all_resources[i]) / total_reserved)
            shares[i] = share
            remaining -= share
        if remaining != 0 and reserved_indices:
            shares[reserved_indices[0]] += remaining

    allocations: dict[str, dict[str, Any]] = {}
    for i, resource in enumerate(all_resources):
        share = shares[i]
        allocations[f"{resource['id']}"] = {
            "name": resource["name"],
            "share": share,
            "weight": resource["weight"],
            "reserved_tokens": resource.get("reserved_tokens", 0),
            "detail_level": _detail_level(share),
        }

    return {
        "total": injection_budget,
        "remaining": injection_budget,
        "allocations": allocations,
    }


def build_cantrip_budget_context(
    budget_allocations: dict[str, Any],
    cantrip_id: str,
    cantrip_weight: float,
) -> dict[str, Any]:
    """Build the context.budget object for a specific cantrip.

    Updates remaining budget as cantrips consume their allocation.
    """
    alloc = budget_allocations.get("allocations", {}).get(cantrip_id, {})
    share = alloc.get("share", 0)
    detail_level = alloc.get("detail_level", "full")
    total = budget_allocations.get("total", 0)
    remaining = budget_allocations.get("remaining", total)

    if remaining <= 0:
        detail_level = "bullets"
        share = 0

    budget_allocations["remaining"] = max(0, remaining - share)

    return {
        "total": total,
        "remaining": remaining,
        "weight": cantrip_weight,
        "share": share,
        "detail_level": detail_level,
    }


async def prepare_budget(
    body_json: dict[str, Any],
    user_id: str,
    tags: list | None = None,
    endpoint_id: str = "",
    candidate: FailoverEndpoint | None = None,
) -> dict[str, Any] | None:
    """Full budget preparation: load settings, compute, allocate.

    `candidate` is the routing endpoint's chain entry. It carries the
    endpoint's context window and its curated models', read while the routing
    session was open, so the lookup costs no query of its own. Without one the
    window comes from the user's override, the model's name, or the default.

    Returns the budget allocations dict (also stored on body_json),
    or None if budgeting is disabled (percent <= 0).
    """
    budget_percent, window_override = await load_budget_config(user_id)
    if budget_percent <= 0:
        return None

    # The model that will be sent. An endpoint's default model takes the place
    # of whatever the client asked for (`forward_llm_chain`), so it is the one
    # to match: the client's name would size the budget for a model that
    # never runs.
    sent_model = candidate.model if candidate and candidate.model else body_json.get("model") or ""
    context_window, source = context_window_and_source(
        body_json,
        window_override,
        candidate.context_window if candidate else 0,
        candidate.model_context_windows if candidate else None,
        model=sent_model,
    )
    compute_budget(body_json, user_id, budget_percent, context_window)

    budget_info = body_json.get("_gitv_budget", {})
    # Which rule supplied the window, for the Debug timeline's Budget step.
    budget_info["window_source"] = source
    if source == "fallback":
        budget_info["window_warning"] = _fallback_warning(
            sent_model, candidate.endpoint_name if candidate else ""
        )
        logger.warning("%s", budget_info["window_warning"])
    injection_budget = budget_info.get("injection_budget", 0)
    if injection_budget <= 0:
        return None

    cantrip_info, lorebook_info, skill_info = await load_weighted_resources(
        user_id,
        tags,
        endpoint_id=endpoint_id,
        direct_member_ids=body_json.get("_gitv_group_member_ids"),
    )
    allocations = allocate_budget(injection_budget, cantrip_info, lorebook_info, skill_info)

    body_json["_gitv_budget_allocations"] = allocations

    logger.info(
        "Context budget: window=%d (%s), injection=%d tokens, "
        "%d cantrips + %d lorebooks + %d skills allocated",
        context_window, source, injection_budget,
        len(cantrip_info), len(lorebook_info), len(skill_info),
    )

    return allocations
