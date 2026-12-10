from __future__ import annotations

import copy
import json
import logging
import time
from typing import Any

import httpx
from sqlalchemy import or_, select
from sqlalchemy.orm import selectinload

from app.database import async_session
from app.models.endpoint import Endpoint
from app.models.map import Map, MapStage
from app.services.budget import estimate_tokens
from app.services.llm_params import ParamDef, apply_to_body, parse_params, resolve
from app.services.routing import FailoverEndpoint, _endpoint_to_candidate, requested_model

logger = logging.getLogger(__name__)


async def resolve_map(user_id: str, tags: list | None) -> Map | None:
    """Find the first matching map for the given tags.

    Tagged maps are checked first, then untagged default maps.
    Returns None if no maps match.
    """
    async with async_session() as db:
        # Candidates, not decisions: a tagged inactive map must reach the tag
        # check for its tag to be able to select it.
        result = await db.execute(
            select(Map)
            .where(Map.user_id == user_id, or_(Map.is_active.is_(True), Map.tag != ""))
            .options(selectinload(Map.stages).selectinload(MapStage.resources))
            .order_by(Map.updated_at)
        )
        all_maps = list(result.scalars().all())

        if not all_maps:
            return None

        from app.services.tagging import tag_matches_resource

        # Match-only, deliberately. should_activate_resource falls back to the
        # Active flag when no tag matches, which here meant the first active
        # tagged map won on any request carrying any tag at all -- including an
        # unrelated cantrip tag. A map is selected by its own tag or by the
        # user's explicit default, never by accident.
        tagged_map = None
        for m in all_maps:
            if tag_matches_resource(
                m.tag, "map", m.is_public, m.user_id, user_id, tags or []
            ):
                tagged_map = m
                break

        if tagged_map:
            return tagged_map

        from app.models.user_settings import UserSettings
        us_result = await db.execute(
            select(UserSettings).where(UserSettings.user_id == user_id)
        )
        us = us_result.scalar_one_or_none()
        if us and us.default_map_id:
            default_map = next((m for m in all_maps if m.id == us.default_map_id), None)
            if default_map:
                logger.info("Using default map '%s' for user %s", default_map.name, user_id[:8])
                return default_map

        return None


def stage_bound_cantrip_ids(map_obj: Map) -> set[str]:
    """Cantrip ids attached to any stage of this map.

    A cantrip attached to a stage runs on that stage only, so the global
    pre-stage pass must exclude these. Without the split a cantrip with side
    effects -- dealing a card, moving a balance, incrementing a counter --
    fires once globally and again on every stage of the map.
    """
    return {
        r.resource_id
        for stage in map_obj.stages
        for r in stage.resources
        if r.resource_type == "cantrip"
    }


_CONDITION_OPS = {"exists", "not_exists", "==", "!=", ">", ">=", "<", "<="}


def _resolve_path(chat_data: dict, path: str):
    """Walk a dot-separated path through chat_data JSON. Missing -> None."""
    node = chat_data
    for part in path.split("."):
        if isinstance(node, dict) and part in node:
            node = node[part]
        else:
            return None
    return node


def evaluate_stage_condition(condition_json: str, chat_data: dict) -> tuple[bool, str]:
    """Decide whether a stage runs, from its stored condition and the chat's
    chat_data snapshot.

    The condition is a run-when: ``{"path": "world.day", "op": ">=", "value":
    30}`` runs the stage once world.day reaches 30. Deliberately tiny (repo
    rule 12 -- no general expression engine): one dot-path, one operator, one
    literal. Returns ``(run_stage, reason)`` and never raises -- a malformed
    condition runs the stage (fail-open to unconditional behaviour) with the
    reason saying what was wrong, so a typo can never silently disable a
    stage.
    """
    import json as _json

    try:
        cond = _json.loads(condition_json)
    except (ValueError, TypeError):
        return True, f"condition is not valid JSON ({condition_json[:60]!r}); running"
    if not isinstance(cond, dict):
        return True, "condition is not an object; running"

    path = cond.get("path")
    op = cond.get("op")
    expected = cond.get("value")
    if not isinstance(path, str) or not path:
        return True, "condition has no path; running"
    if op not in _CONDITION_OPS:
        return True, f"unknown op {op!r}; running"

    actual = _resolve_path(chat_data, path)

    if op == "exists":
        return (actual is not None), f"{path} exists" if actual is not None else f"{path} is missing"
    if op == "not_exists":
        return (actual is None), f"{path} is missing" if actual is None else f"{path} exists"

    # Numeric comparison when both sides parse as numbers; ordering ops are
    # numeric-only and politely fail (run) on anything else.
    def as_number(v):
        try:
            return float(v)
        except (TypeError, ValueError):
            return None

    a_num, e_num = as_number(actual), as_number(expected)
    if op in (">", ">=", "<", "<="):
        if a_num is None or e_num is None:
            return True, f"{path}={actual!r} vs {expected!r} not both numeric; running"
        ok = {
            ">": a_num > e_num, ">=": a_num >= e_num,
            "<": a_num < e_num, "<=": a_num <= e_num,
        }[op]
        return ok, f"{path}={actual} {op} {expected}: {'running' if ok else 'skipping'}"

    # == / !=: numbers compare numerically, strings as strings; a missing
    # path only ever equals another missing path, never the literal "None".
    if a_num is not None and e_num is not None:
        equal = a_num == e_num
    elif actual is None or expected is None:
        equal = actual is None and expected is None
    else:
        equal = str(actual) == str(expected)
    if op == "==":
        return equal, f"{path}={actual!r} == {expected!r}: {'running' if equal else 'skipping'}"
    return (not equal), f"{path}={actual!r} != {expected!r}: {'running' if not equal else 'skipping'}"


async def stage_parameter_layers(
    db, stage: MapStage, user_id: str
) -> tuple[list[tuple[str, list[ParamDef]]], list[tuple[str, list[ParamDef]]]]:
    """The layers of a map stage's generation parameters that no endpoint or
    model decides: the user's, and the stage's own.

    Returns (user_layer, stage_layer). The endpoint's and the model's layers
    are resolved for each attempt by `stage_parameter_values`, because an
    endpoint tried later carries its own parameters.
    """
    from app.models.user_settings import UserSettings

    us_result = await db.execute(select(UserSettings).where(UserSettings.user_id == user_id))
    us = us_result.scalar_one_or_none()
    return (
        [("user settings", parse_params(us.parameters_json, "user settings") if us else [])],
        [(f"map stage '{stage.name}'", parse_params(stage.parameters_json, "map stage"))],
    )


def stage_parameter_values(
    user_layer: list[tuple[str, list[ParamDef]]],
    stage_layer: list[tuple[str, list[ParamDef]]],
    candidate: FailoverEndpoint | None,
    model: str,
) -> tuple[dict[str, Any], dict[str, str]]:
    """A map stage's generation parameters for one endpoint and one model.

    A stage is the closest scope to the message that can name a model, so its
    own layer wins over the endpoint's and the model's. Returns the values plus
    the layer each came from, which the Debug timeline renders."""
    layers: list[tuple[str, list[ParamDef]]] = [*user_layer]
    if candidate is not None:
        layers.append((f"endpoint '{candidate.endpoint_name}'", list(candidate.parameters)))
        layers.append((f"model '{model}'", list(candidate.params_for_model(model))))
    layers.extend(stage_layer)
    resolved = resolve(layers)
    return dict(resolved.values), dict(resolved.sources)


def stage_sent_model(stage_model: str, body_json: dict[str, Any], endpoints: list[Endpoint]) -> str:
    """The model a stage's curated entry is looked up by.

    The stage's own model wins, then the one the request named -- the rule the
    forward path follows, so a request's model is not displaced by the
    endpoint's Default Model -- then that Default Model, which is what a
    request that names none is meant to get.
    """
    named = requested_model(body_json)
    if stage_model or named:
        return stage_model or named
    return endpoints[0].default_model if endpoints else ""


async def _resolve_stage_endpoint(
    db, stage: MapStage, user_id: str, body_json: dict[str, Any] | None = None
) -> tuple[list[Endpoint], str]:
    """Resolve endpoint candidates and model for a map stage.

    Returns an ordered list of endpoints plus the model. Each resolution
    level of `_resolve_stage_starts` returns as soon as it finds at least one
    match; every endpoint it names is then followed by the endpoint it links
    to as its failover, so a stage's call gets the same on-failure attempts
    on an endpoint that the main reply would."""
    endpoints, model = await _resolve_stage_starts(db, stage, user_id, body_json)
    from app.services.routing import with_failover_links

    return await with_failover_links(db, endpoints, user_id), model


async def _resolve_stage_starts(
    db, stage: MapStage, user_id: str, body_json: dict[str, Any] | None = None
) -> tuple[list[Endpoint], str]:
    """Resolve the endpoints a map stage starts from, and the model.

    Tag resolution takes priority (stage.endpoint_tag), then the specific
    endpoint_id pin, then the user default, then the first enabled endpoint.
    Each resolution level returns as soon as it finds at least one match."""
    from app.services.routing import resolve_endpoints_by_tag

    model = stage.model_override or ""

    # 1. Tag-based resolution (Phase 16): endpoints matching stage.endpoint_tag.
    if stage.endpoint_tag:
        tagged = await resolve_endpoints_by_tag(db, user_id, stage.endpoint_tag)
        if tagged:
            return tagged, model
        if body_json is not None:
            from app.services.debug import debug_capture

            debug_capture(
                body_json,
                "map_stage_tag_fallback",
                "Map Stage Tag Fallback",
                detail=(
                    f"Stage '{stage.name}' tag '{stage.endpoint_tag}' matched no enabled endpoint; falling back"
                ),
                metadata={"stage": stage.name, "requested_tag": stage.endpoint_tag},
            )

    # 2. Specific endpoint pin.
    if stage.endpoint_id:
        ep_result = await db.execute(
            select(Endpoint).where(
                Endpoint.id == stage.endpoint_id,
                Endpoint.user_id == user_id,
                Endpoint.enabled.is_(True),
            )
        )
        endpoint = ep_result.scalar_one_or_none()
        if endpoint:
            return [endpoint], model

    # 3. User default endpoint.
    from app.models.user_settings import UserSettings
    us_result = await db.execute(
        select(UserSettings).where(UserSettings.user_id == user_id)
    )
    us = us_result.scalar_one_or_none()
    if us and us.default_endpoint_id:
        ep_result = await db.execute(
            select(Endpoint).where(
                Endpoint.id == us.default_endpoint_id,
                Endpoint.user_id == user_id,
                Endpoint.enabled.is_(True),
            )
        )
        endpoint = ep_result.scalar_one_or_none()
        if endpoint:
            return [endpoint], model

    # 4. First enabled endpoint (lowest priority, then earliest).
    ep_result = await db.execute(
        select(Endpoint)
        .where(Endpoint.user_id == user_id, Endpoint.enabled.is_(True))
        .order_by(Endpoint.priority, Endpoint.created_at)
        .limit(1)
    )
    endpoint = ep_result.scalar_one_or_none()
    if endpoint:
        return [endpoint], model

    return [], model


async def _resolve_verification_endpoint(
    db, stage: MapStage, user_id: str
) -> tuple[Endpoint | None, str]:
    """Resolve the verification endpoint for a map stage."""
    endpoint = None
    if stage.verification_endpoint_id:
        ep_result = await db.execute(
            select(Endpoint).where(
                Endpoint.id == stage.verification_endpoint_id,
                Endpoint.user_id == user_id,
                Endpoint.enabled.is_(True),
            )
        )
        endpoint = ep_result.scalar_one_or_none()

    if endpoint is None:
        from app.models.user_settings import UserSettings
        us_result = await db.execute(
            select(UserSettings).where(UserSettings.user_id == user_id)
        )
        us = us_result.scalar_one_or_none()
        if us and us.verification_endpoint_id:
            ep_result = await db.execute(
                select(Endpoint).where(
                    Endpoint.id == us.verification_endpoint_id,
                    Endpoint.user_id == user_id,
                    Endpoint.enabled.is_(True),
                )
            )
            endpoint = ep_result.scalar_one_or_none()

    model = stage.verification_model or ""
    if not model:
        from app.models.user_settings import UserSettings
        us_result = await db.execute(
            select(UserSettings).where(UserSettings.user_id == user_id)
        )
        us = us_result.scalar_one_or_none()
        if us:
            model = us.verification_model or ""

    return endpoint, model


async def _inject_stage_instructions(
    body_json: dict[str, Any], stage: MapStage, map_obj: Map
) -> dict[str, Any]:
    """Inject stage and global system instructions into the messages."""
    messages = body_json.get("messages", [])

    instructions_parts = []
    if map_obj.global_llm_instructions:
        instructions_parts.append(map_obj.global_llm_instructions)
    if stage.system_instructions:
        instructions_parts.append(stage.system_instructions)

    if instructions_parts:
        combined = "\n\n".join(instructions_parts)
        block = f"[STAGE INSTRUCTIONS]\n{combined}\n[/STAGE INSTRUCTIONS]"

        from app.services.budget import estimate_tokens as _est_tokens
        from app.services.metrics import record_prompt_object
        record_prompt_object(
            body_json, "stage_instructions", stage.id,
            0, _est_tokens(block), parent_id=map_obj.id,
        )

        system_idx = None
        for i, msg in enumerate(messages):
            if msg.get("role") == "system":
                system_idx = i
                break

        if system_idx is not None:
            messages = list(messages)
            messages.insert(system_idx + 1, {"role": "system", "content": block})
        else:
            messages.insert(0, {"role": "system", "content": block})

        body_json["messages"] = messages

    return body_json


async def _inject_stage_lorebooks(
    body_json: dict[str, Any], resources: list, stage_name: str, user_id: str
) -> dict[str, Any]:
    """Inject lorebooks from this stage's resources plus any carried sticky ones."""

    stage_lorebook_ids = [
        r.resource_id for r in resources
        if r.resource_type == "lorebook" and r.position == "pre_driver"
    ]

    if not stage_lorebook_ids:
        return body_json

    async with async_session() as db:
        from app.models.lorebook import Lorebook
        result = await db.execute(
            select(Lorebook)
            .where(Lorebook.id.in_(stage_lorebook_ids), Lorebook.user_id == user_id)
            .options(selectinload(Lorebook.entries))
        )
        lorebooks = result.scalars().all()

        if not lorebooks:
            return body_json

        from app.services.lorebook import (
            book_entries_to_dicts,
            inject_entries,
            lorebook_budget_chars,
            match_book_entries,
        )
        messages = body_json.get("messages", [])
        allocs = body_json.get("_gitv_budget_allocations")
        cache_friendly = bool(body_json.get("_gitv_cache_friendly"))
        pre_matched: list = []
        deferred_matched: list = []
        for lb in lorebooks:
            book_entries = book_entries_to_dicts(lb.entries, book=lb)
            book_budget = lorebook_budget_chars(lb, allocs)
            # Per-book matching with the book's own scan depth, and the same
            # inject-after-cantrips split as the global pass (0.35.0).
            book_matched = match_book_entries(
                messages,
                book_entries,
                lb.scan_depth,
                word_boundary=lb.word_boundary_keys,
                total_budget=book_budget,
            )
            if lb.inject_after_cantrips:
                deferred_matched.extend(book_matched)
            else:
                pre_matched.extend(book_matched)

        pre_matched.sort(key=lambda m: m.insertion_order)
        deferred_matched.sort(key=lambda m: m.insertion_order)

        if pre_matched:
            body_json["messages"] = inject_entries(
                messages, pre_matched, cache_friendly=cache_friendly
            )
            logger.info(
                "Map stage '%s': %d lorebook entries injected",
                stage_name, len(pre_matched),
            )
        if deferred_matched:
            # Applied after this stage's cantrip pass (see _run_stage).
            body_json["_gitv_stage_deferred_lorebook"] = deferred_matched

        # Per-entry prompt metrics, same granularity and parent (book id) as
        # the non-map lorebook injection in proxy.py. Deferred entries are
        # recorded here too -- they reach this stage's prompt a few steps
        # later, but they reach it.
        from app.services.metrics import record_prompt_object
        for e in pre_matched + deferred_matched:
            record_prompt_object(
                body_json, "lorebook_entry", e.entry_id,
                0, estimate_tokens(e.content),
                parent_id=e.lorebook_id,
            )

    return body_json


async def _inject_stage_skills(
    body_json: dict[str, Any], resources: list, stage_name: str, user_id: str
) -> dict[str, Any]:
    """Inject skills/samples from this stage's resources plus carried sticky ones."""

    stage_skill_ids = [
        r.resource_id for r in resources
        if r.resource_type in ("skill", "sample") and r.position == "pre_driver"
    ]

    if not stage_skill_ids:
        return body_json

    async with async_session() as db:
        from app.models.skill import Skill
        result = await db.execute(
            select(Skill)
            .where(Skill.id.in_(stage_skill_ids), Skill.user_id == user_id)
        )
        skills = result.scalars().all()

        if not skills:
            return body_json

        from app.services.skills import inject_samples, inject_skills

        skill_contents = [s.content for s in skills if s.type == "skill" and s.content]
        sample_contents = [s.content for s in skills if s.type == "sample" and s.content]

        from app.services.metrics import record_prompt_object
        for s in skills:
            if s.content:
                record_prompt_object(body_json, s.type, s.id, 0, estimate_tokens(s.content))

        messages = body_json.get("messages", [])
        if skill_contents:
            messages = inject_skills(messages, skill_contents)
        if sample_contents:
            messages = inject_samples(messages, sample_contents)

        body_json["messages"] = messages
        if skill_contents or sample_contents:
            logger.info(
                "Map stage '%s': %d skills + %d samples injected",
                stage_name, len(skill_contents), len(sample_contents),
            )

    return body_json


async def _build_stage_verification_body(
    content: str, stage: MapStage
) -> list[dict[str, str]]:
    """Build verification messages for a stage's response."""
    messages = [
        {
            "role": "system",
            "content": (
                "You are a response verification AI. Evaluate whether the following "
                "response meets the requirements. Respond with JSON: "
                '{"violation": false/true, "reason": "explanation"}'
            ),
        },
    ]

    if stage.verification_instructions:
        messages.append({
            "role": "system",
            "content": f"Verification rule:\n{stage.verification_instructions}",
        })

    messages.append({
        "role": "user",
        "content": f"Response to evaluate:\n\n{content[:4000]}",
    })

    return messages


async def _stage_verification_chain(
    db, stage: MapStage, endpoint: Endpoint | None, user_id: str
) -> tuple[list[FailoverEndpoint], list[ParamDef]]:
    """A map stage's judge: the endpoint it resolved to, then the ones linked to
    it as failovers, and the user's verification layer.

    Both are read while the session is open. The endpoint and model layers
    are resolved per attempt by the call itself, because a failover endpoint
    carries its own.
    """
    from app.services.routing import _endpoint_to_candidate, with_failover_links

    if endpoint is None:
        return [], []
    from app.models.user_settings import UserSettings

    us_result = await db.execute(select(UserSettings).where(UserSettings.user_id == user_id))
    us = us_result.scalar_one_or_none()
    user_layer = parse_params(us.verification_parameters_json, "user settings") if us else []
    linked = await with_failover_links(db, [endpoint], user_id)
    return [_endpoint_to_candidate(ep) for ep in linked], user_layer


def _stage_verification_error_note(stage_name: str, detail: str) -> str:
    """The sentence shown when a stage's judge did not run.

    A stage whose verification endpoint is unreachable is approved by default so
    the pipeline keeps moving, which without this note is indistinguishable from
    a stage that actually passed.
    """
    return (
        f"Verification resulted in {detail}, so stage '{stage_name}' was not checked. "
        "The stage output was kept unverified."
    )


def _stage_check_did_not_run(
    stage: MapStage, body_json: dict[str, Any] | None, detail: str, reason: str
) -> tuple[bool, str, bool]:
    """A stage's check that could not even start.

    The stage is approved so the pipeline keeps moving and marked errored, as
    for a judge that failed on every attempt, and the reply says so: nothing
    attempted it, so there is no attempt to name, only `reason`.
    """
    from app.services.upstream import _note_did_not_run

    _note_did_not_run(
        body_json, f"The check of stage '{stage.name}'", reason,
        "The stage's output was kept unchecked.",
    )
    return True, _stage_verification_error_note(stage.name, detail), True


async def _verify_stage(
    content: str,
    stage: MapStage,
    user_id: str,
    body_json: dict[str, Any] | None = None,
    regenerate=None,
) -> tuple[bool, str, bool]:
    """Run verification on a stage's response.

    Returns (approved, reason, errored). `errored` marks an approval that
    happened because the judge never ran, not because the output passed.
    """
    async with async_session() as db:
        v_endpoint, v_model = await _resolve_verification_endpoint(db, stage, user_id)
        chain, user_layer = await _stage_verification_chain(db, stage, v_endpoint, user_id)

    if not chain:
        logger.warning("Map stage '%s': verification enabled but no endpoint", stage.name)
        return _stage_check_did_not_run(stage, body_json, "no configured endpoint", "no endpoint is set for it")

    from app.services.debug_metrics import PURPOSE_VERIFICATION
    from app.services.metrics import set_metrics_retry
    from app.services.upstream import side_call

    max_retries = stage.verification_max_retries
    from app.services.admin import get_caps
    caps = await get_caps()
    max_retries = min(max_retries, caps["max_verification_retries"])

    stage_layer = parse_params(stage.verification_parameters_json, "map stage verification")

    def params(candidate: FailoverEndpoint, model: str) -> dict[str, Any]:
        return dict(resolve([
            ("user settings (verification)", list(user_layer)),
            (f"endpoint '{candidate.endpoint_name}'", list(candidate.parameters)),
            (f"model '{model}'", list(candidate.params_for_model(model))),
            (f"map stage '{stage.name}' verification", stage_layer),
        ]).values)

    current_content = content

    for attempt in range(max_retries + 1):
        # A re-judge inside the stage's own retry cycle is flagged, matching
        # the main verification loop's treatment of retries.
        set_metrics_retry(body_json or {}, attempt > 0)
        try:
            messages = await _build_stage_verification_body(current_content, stage)

            def build(candidate: FailoverEndpoint, model: str) -> dict[str, Any]:
                # Defaults, not fixed values: a configured parameter at any layer wins.
                return {
                    "model": model, "messages": messages,
                    "max_tokens": 200, "temperature": 0.1, "stream": False,
                }

            # The judge's call gets what its endpoint allows on failure, the
            # attempts the main reply gets, and the player is told when the
            # check could not run at all.
            outcome = await side_call(
                body_json, chain, v_model, build, params,
                purpose=PURPOSE_VERIFICATION, timeout=httpx.Timeout(120, connect=15.0),
                section=f"the check of stage '{stage.name}'",
                consequence="The stage's output was kept unchecked.",
            )
            if outcome.data is None:
                logger.warning(
                    "Map stage '%s' verification: the judge could not run (%s)",
                    stage.name, outcome.last_error,
                )
                detail = f"a {outcome.last_status} error" if outcome.last_status else "an exception"
                return True, _stage_verification_error_note(stage.name, detail), True

            from app.services.upstream import extract_response_text
            llm_content = extract_response_text(outcome.data)

            violation = False
            reason = ""
            try:
                parsed = json.loads(llm_content)
                violation = parsed.get("violation", False)
                reason = parsed.get("reason", "")
            except (json.JSONDecodeError, TypeError):
                if "violation" in llm_content.lower():
                    violation = True
                    reason = llm_content[:200]

            if not violation:
                logger.info("Map stage '%s' verification: approved (attempt %d)", stage.name, attempt + 1)
                return True, "", False

            if attempt >= max_retries:
                logger.warning(
                    "Map stage '%s' verification: failed after %d retries: %s",
                    stage.name, max_retries, reason,
                )
                return False, reason, False

            logger.info(
                "Map stage '%s' verification: violation on attempt %d, retrying: %s",
                stage.name, attempt + 1, reason,
            )
            if regenerate is not None:
                new_content = await regenerate(current_content, reason)
                if new_content is None:
                    return False, reason, False
                current_content = new_content

        except Exception:
            logger.exception("Map stage '%s' verification failed", stage.name)
            return _stage_check_did_not_run(stage, body_json, "an exception", "an exception interrupted it")

    return True, "", False


async def _scan_stage_forbidden(
    content: str, stage: MapStage, stage_idx: int, user_id: str
) -> str:
    """Scan a stage's output for forbidden words.

    Returns a system-message body naming what was found, or "" if clean. The
    findings are handed to *later* stages rather than used as a gate: an early
    stage should write to the prompt without also policing a word list, and a
    dedicated editing stage can act on the findings where a pass/fail verdict
    could only force a blind regeneration.
    """
    from app.services.forbidden_words import scan_response

    try:
        scan_result = await scan_response(content, user_id)
    except Exception:
        logger.exception("Map stage '%s': forbidden words scan failed", stage.name)
        return ""

    if not scan_result.has_matches:
        return ""

    logger.info(
        "Map stage '%s': %d forbidden phrase(s) found, flagging for later stages",
        stage.name, len(scan_result.matches),
    )
    header = f"[FORBIDDEN WORDS FLAGGED IN STAGE {stage_idx + 1} OUTPUT: {stage.name}]"
    return "\n".join([
        header,
        scan_result.summary,
        "Replace each of these phrases with wording that carries the same meaning. "
        "Do not comment on this notice or mention that words were flagged.",
        f"[/FORBIDDEN WORDS FLAGGED IN STAGE {stage_idx + 1} OUTPUT]",
    ])


def _stage_section(body_json: dict[str, Any], stage_index: int | None) -> str:
    """How the player reads the stage in a fallback notice or a failure reply."""
    info = body_json.get("_gitv_stage_info") or {}
    number = stage_index + 1 if stage_index is not None else ""
    name = info.get("name") or ""
    where = f"stage {number} '{name}'" if name else (f"stage {number}" if number != "" else "a stage")
    map_name = info.get("map") or ""
    return f"{where} of map '{map_name}'" if map_name else where


async def _forward_stage_llm(
    body_json: dict[str, Any],
    endpoints: list[Endpoint],
    model: str,
    timeout: httpx.Timeout,
    stage_index: int | None = None,
    user_layer: list[tuple[str, list[ParamDef]]] | None = None,
    stage_layer: list[tuple[str, list[ParamDef]]] | None = None,
) -> tuple[dict[str, Any], int]:
    """Forward a request to the stage's LLM endpoint(s) with failover.

    Every attempt the stage's endpoints allow, in order (`attempts_for`): the
    stage's model, else the request's, else the endpoint's Default Model; the
    Default Model again when the endpoint asks for it; then the endpoint
    linked as its failover. Each attempt is sent that endpoint's and that
    model's parameters; the user's and the stage's layers are the same for all
    of them (`stage_parameter_layers`).

    A reply that arrived after a failure carries a notice. When nothing is
    left to try, the failure is left on the body for the proxy to turn into
    the reply; `body_json` may be a copy, so the caller moves it across."""
    if not endpoints:
        return ({"error": {"message": "No endpoint configured for this stage"}}, 503)

    from app.services.debug_metrics import PURPOSE_MAP_STAGE, error_message, record_llm_call
    from app.services.proxy import _build_upstream_url, _do_forward, auth_headers
    from app.services.routing import _endpoint_to_candidate, attempts_for
    from app.services.upstream import _fallback_notice, _note_detail, _note_fallback

    forward_body = {k: v for k, v in body_json.items() if not k.startswith("_gitv_")}
    forward_body["stream"] = False

    named = model or requested_model(body_json)
    attempts = attempts_for([_endpoint_to_candidate(ep) for ep in endpoints], named)
    section = _stage_section(body_json, stage_index)
    # Every attempt that failed, as the notice and the failure reply name it.
    failed: list[dict[str, str]] = []

    for idx, attempt in enumerate(attempts):
        candidate = attempt.candidate
        trial_body = dict(forward_body)
        configured, _ = stage_parameter_values(user_layer or [], stage_layer or [], candidate, attempt.model)
        trial_body = apply_to_body(trial_body, configured)
        # Nobody named a model when this is blank -- not the stage, the request
        # or the endpoint handing over -- so the body's model, which is the
        # routing endpoint's Default Model, is not this endpoint's to send.
        if attempt.model:
            trial_body["model"] = attempt.model
        else:
            trial_body.pop("model", None)
        url = _build_upstream_url(
            candidate.base_url, "/v1/chat/completions", candidate.api_base_path
        )
        headers = auth_headers(candidate.api_key)
        body_bytes = json.dumps(trial_body).encode()

        started = time.monotonic()
        try:
            response_data, status_code = await _do_forward(
                "POST", url, headers, body_bytes, timeout,
                provider=candidate.provider,
                base_url=candidate.base_url,
                api_key=candidate.api_key,
                configured=configured,
            )

            # This forwarder bypasses every instrument in proxy.py, which is why
            # map stages were invisible to Debug entirely.
            record_llm_call(
                body_json,
                purpose=PURPOSE_MAP_STAGE,
                latency_ms=(time.monotonic() - started) * 1000.0,
                status_code=status_code,
                response_data=response_data,
                messages=trial_body.get("messages"),
                stage_index=stage_index,
                endpoint_id=candidate.endpoint_id,
                endpoint_name=candidate.endpoint_name,
                provider=candidate.provider,
                model_requested=trial_body.get("model", ""),
                failover_attempt=idx,
            )
        except Exception as exc:
            logger.exception(
                "Map stage failover: endpoint '%s' raised an exception, trying next",
                candidate.endpoint_name,
            )
            record_llm_call(
                body_json,
                purpose=PURPOSE_MAP_STAGE,
                latency_ms=(time.monotonic() - started) * 1000.0,
                status_code=0,
                response_data=None,
                messages=trial_body.get("messages"),
                stage_index=stage_index,
                endpoint_id=candidate.endpoint_id,
                endpoint_name=candidate.endpoint_name,
                provider=candidate.provider,
                model_requested=trial_body.get("model", ""),
                failover_attempt=idx,
                error=f"{type(exc).__name__}: {exc}"[:500],
            )
            failed.append({
                "endpoint": candidate.endpoint_name,
                "model": attempt.model,
                "error": _note_detail(f"{type(exc).__name__}: {exc}"),
            })
            continue

        if status_code == 200:
            if failed:
                _note_fallback(
                    body_json,
                    _fallback_notice(
                        failed, candidate.endpoint_name, attempt.model, attempt.default_retry, section, named
                    ),
                )
            return response_data, 200

        logger.info(
            "Map stage failover: endpoint '%s' returned %d, trying next",
            candidate.endpoint_name, status_code,
        )
        reason = _note_detail(error_message(response_data))
        failed.append({
            "endpoint": candidate.endpoint_name,
            "model": attempt.model,
            "error": f"HTTP {status_code}" + (f": {reason}" if reason else ""),
        })

    logger.warning(
        "Map stage failover: all %d attempt(s) on %d endpoint(s) exhausted", len(attempts), len(endpoints)
    )
    # Left on the body for the proxy, which turns it into the reply once the
    # response-side stages have been skipped. Returned as a reply from here,
    # the text would be verified and captured as though a model wrote it.
    body_json["_gitv_upstream_failure"] = {"section": section, "failed": list(failed)}
    return ({"error": {"message": "All stage endpoints failed"}}, 503)


class _MapVerificationResult:
    """Adapter presenting per-stage verification as a VerificationLoopResult.

    The map pipeline verifies each stage independently and has no retry loop, so
    there is no real loop result to hand over. Rather than teach
    _save_debug_exchange about a second shape, present the stage outcomes in the
    shape it already reads. ``check_history`` entries expose ``approved``,
    ``violations`` and ``judgments``, which is all it touches.
    """

    class _Check:
        def __init__(self, entry: dict[str, Any]) -> None:
            self.approved = entry["approved"]
            self.violations = (
                [] if entry["approved"]
                else [{
                    "stage": entry["stage_name"],
                    "stage_index": entry["stage_index"],
                    "detail": entry["reason"],
                }]
            )
            self.judgments: list[Any] = list(entry.get("judgments", []))

    def __init__(self, stage_results: list[dict[str, Any]]) -> None:
        self.approved = all(r["approved"] for r in stage_results)
        self.retries_used = 0
        self.check_history = [self._Check(r) for r in stage_results]


async def _run_final_map_verification(
    response_data: dict[str, Any],
    body_json: dict[str, Any],
    user_id: str,
    map_obj: Map,
    tags: list | None,
    debug_on: bool,
    conversation_id: str = "",
) -> dict[str, Any] | None:
    """Run a report-only Navigator check on the map's final output.

    Logs to VerificationLog and attaches rule-level judgments to the debug
    adapter, but never re-runs the map.
    """
    from app.services.debug import debug_capture_response
    from app.services.upstream import extract_response_text
    from app.services.verification import (
        _create_log_entry,
        check_response,
        prepare_verification_run,
    )

    async with async_session() as db:
        (
            rules,
            v_endpoint,
            v_model,
            _max_retries,
            user_verification_layer,
            rule_endpoints,
            rule_chains,
        ) = await prepare_verification_run(db, user_id, tags, body_json=body_json)

    has_regex_rules = any((getattr(r, "regex_pattern", "") or "").strip() for r in rules)
    if not rules or (not v_endpoint and not rule_chains and not has_regex_rules):
        return None

    final_content = extract_response_text(response_data)
    check_result = await check_response(
        final_content,
        rules,
        v_endpoint,
        v_model,
        rule_endpoints=rule_endpoints or None,
        rule_chains=rule_chains or None,
        user_param_layer=user_verification_layer,
        body_json=body_json,
    )

    # conversation_id comes from the caller (the client's x-conversation-id
    # header) -- the same identity the main verification loop logs under.
    async with async_session() as db:
        await _create_log_entry(
            db,
            user_id,
            rules[0].name,
            conversation_id,
            final_content,
            check_result,
            retries_used=0,
            approved=check_result.approved,
        )

    errored = bool(check_result.errors) and check_result.approved
    reason = check_result.combined_reason
    if check_result.errors:
        note = check_result.combined_error_note
        reason = f"{reason} {note}".strip() if reason else note

    if not check_result.approved:
        logger.warning(
            "Map '%s' final-output verification failed (report-only): %s",
            map_obj.name, reason,
        )
    elif errored:
        logger.warning("Map '%s' final-output verification: %s", map_obj.name, reason)

    if debug_on:
        debug_capture_response(
            body_json,
            "map_final_verification",
            "Map Final-Output Verification",
            content_after=final_content,
            detail=(
                f"Not checked: {reason}" if errored
                else "Approved" if check_result.approved
                else f"Rejected (report-only): {reason}"
            ),
            metadata={
                "map_id": map_obj.id,
                "map_name": map_obj.name,
                "approved": check_result.approved,
                "reason": reason,
                "report_only": True,
                "rule_count": len(rules),
                "violation_count": len(check_result.violations),
            },
        )

    return {
        "stage_index": -1,
        "stage_id": map_obj.id,
        "stage_name": f"{map_obj.name} (final)",
        "approved": check_result.approved,
        "reason": reason,
        "errored": errored,
        "judgments": check_result.judgments,
    }


def _apply_history_window(
    messages: list[dict[str, Any]], history_window: int
) -> list[dict[str, Any]]:
    """Trim non-system messages to the newest ``history_window`` entries.

    Preserves all ``role == "system"`` messages (at their original positions)
    and guarantees the newest ``role == "user"`` message is never dropped.
    Returns a new list; never mutates the input list or message dicts.
    """
    if history_window <= 0:
        return messages

    non_sys_indices = [i for i, m in enumerate(messages) if m.get("role") != "system"]
    if len(non_sys_indices) <= history_window:
        return messages

    kept_non_sys = set(non_sys_indices[-history_window:])
    last_user_idx = next(
        (i for i in reversed(non_sys_indices) if messages[i].get("role") == "user"),
        None,
    )
    if last_user_idx is not None and last_user_idx not in kept_non_sys:
        kept_non_sys.remove(min(kept_non_sys))
        kept_non_sys.add(last_user_idx)

    return [
        m for i, m in enumerate(messages)
        if m.get("role") == "system" or i in kept_non_sys
    ]


async def run_map_pipeline(
    body_json: dict[str, Any],
    user_id: str,
    request_headers: dict[str, str],
    map_obj: Map,
    timeout: httpx.Timeout,
) -> dict[str, Any]:
    """Execute the multi-stage map pipeline.

    Returns the final response_data from the last stage.
    """
    from app.services.admin import get_caps
    caps = await get_caps()
    max_stages = min(len(map_obj.stages), caps["max_map_stages"])

    if max_stages == 0:
        logger.warning("Map '%s' has no stages, returning empty response", map_obj.name)
        return {
            "choices": [{"message": {"role": "assistant", "content": ""}}],
            "error": "Map has no stages",
        }

    stages = sorted(map_obj.stages, key=lambda s: s.stage_order)[:max_stages]
    tags = body_json.get("_gitv_tags", [])

    # Honours the same <FORBIDDEN:off> command override as the non-map path;
    # scan_response() itself is a no-op when the user setting is disabled.
    forbidden_enabled = (
        body_json.get("_gitv_command_overrides", {}).get("forbidden") is not False
    )

    logger.info(
        "Map pipeline '%s': %d stages (cap=%d)",
        map_obj.name, len(stages), caps["max_map_stages"],
    )

    from app.services.debug import debug_capture, debug_capture_response
    debug_on = bool(body_json.get("_gitv_debug"))

    # Collected so the map branch can hand a real verification result to
    # _save_debug_exchange; without it every map run stored an empty
    # verification_data and reported has_verification=False.
    stage_verifications: list[dict[str, Any]] = []

    sticky_context: list[dict[str, str]] = []

    # Every stage builds its request from this pristine snapshot rather than from
    # the previous stage's mutated list. Stage injections are not all removable
    # after the fact -- inject_skills appends into messages[0]["content"] and
    # inject_samples inserts a free-standing system message -- so without a reset
    # each stage inherits every earlier stage's skills, samples and lorebooks, and
    # the sticky context (re-appended in full each pass) compounds on top of that.
    base_messages = copy.deepcopy(body_json.get("messages", []))

    # Resources flagged sticky carry forward into every later stage (README:
    # "Resource Attachments"). Everything else is stage-only.
    sticky_resources: list = []
    response_data: dict[str, Any] | None = None

    for stage_idx, stage in enumerate(stages):
        is_last_stage = stage_idx == len(stages) - 1
        logger.info("Map stage %d/%d: '%s'", stage_idx + 1, len(stages), stage.name)

        # Maps QoL: the optional run condition is checked before anything the
        # stage could spend -- endpoints, injections, cantrips, an LLM call.
        # A skipped stage contributes nothing: no sticky carry, no metrics
        # rows, no capture.
        if stage.condition_json:
            from app.services.cantrip import _load_chat_data

            conversation_id = body_json.get("_gitv_chat_id", "")
            async with async_session() as db:
                chat_data = await _load_chat_data(db, user_id, conversation_id)
            run_stage, reason = evaluate_stage_condition(stage.condition_json, chat_data)
            if not run_stage:
                logger.info("Map stage '%s' skipped: %s", stage.name, reason)
                if debug_on:
                    debug_capture(
                        body_json, "map_stage_skipped",
                        f"Map Stage {stage_idx + 1} Skipped: {stage.name}",
                        item_id=stage.id, item_name=stage.name,
                        detail=reason,
                        metadata={
                            "stage_index": stage_idx,
                            "condition": stage.condition_json,
                        },
                    )
                continue

        # Prompt-object rows recorded inside this iteration (stage cantrips)
        # attribute to this stage's map.
        from app.services.metrics import clear_metrics_stage_ref, set_metrics_stage_ref
        set_metrics_stage_ref(body_json, map_obj.id, stage_idx)

        body_json["messages"] = copy.deepcopy(base_messages)
        if stage.base_prompt_mode == "blank":
            # Prompt isolation for utility stages: drop every system-role
            # message from this stage's copy -- the client's persona block and
            # whatever was injected pre-map (memory, global lorebooks). The
            # stage instructions injected below become the system message, so
            # a blank stage is instructions + history, nothing else.
            body_json["messages"] = [
                m for m in body_json["messages"] if m.get("role") != "system"
            ]

        history_window = int(getattr(stage, "history_window", 0) or 0)
        if history_window > 0:
            before_count = len(body_json["messages"])
            before_non_sys = sum(
                1 for m in body_json["messages"] if m.get("role") != "system"
            )
            body_json["messages"] = _apply_history_window(
                body_json["messages"], history_window
            )
            after_count = len(body_json["messages"])
            after_non_sys = sum(
                1 for m in body_json["messages"] if m.get("role") != "system"
            )
            if debug_on:
                debug_capture(
                    body_json, "map_stage_history_window",
                    f"Stage {stage_idx + 1} History Window: {stage.name}",
                    item_id=stage.id, item_name=stage.name,
                    detail=(
                        f"Kept {after_non_sys} of {before_non_sys} non-system message(s) "
                        f"(window={history_window})"
                    ),
                    metadata={
                        "stage_index": stage_idx,
                        "history_window": history_window,
                        "before_messages": before_count,
                        "after_messages": after_count,
                        "dropped_messages": before_count - after_count,
                    },
                )

        async with async_session() as db:
            endpoints, model = await _resolve_stage_endpoint(db, stage, user_id, body_json=body_json)
            user_layer, stage_layer = await stage_parameter_layers(db, stage, user_id)
            # For the Debug timeline: resolved for the endpoint this stage
            # landed on, which tag-based resolution may make different from
            # the previous stage's. The forward resolves them again for each
            # attempt it makes.
            stage_params, stage_param_sources = stage_parameter_values(
                user_layer, stage_layer,
                _endpoint_to_candidate(endpoints[0]) if endpoints else None,
                stage_sent_model(model, body_json, endpoints),
            )

        # Read-only request facts for this stage's cantrips (Maps QoL item 5):
        # context.request tells a stage cantrip which map and stage it is in,
        # so scripts stop guessing by wall-clock timing.
        body_json["_gitv_stage_info"] = {
            "map": map_obj.name,
            "index": stage_idx,
            "name": stage.name,
            "endpoint": endpoints[0].name if endpoints else "",
        }

        if not endpoints:
            logger.error("Map stage '%s': no endpoint available", stage.name)
            return {
                "choices": [{"message": {"role": "assistant", "content": ""}}],
                "error": f"No endpoint configured for stage '{stage.name}'",
            }

        # A resource marked sticky on an earlier stage keeps being injected; a
        # stage-only one (the default) applies to its own stage and no other.
        # Deduplicated because a sticky resource re-attached to a later stage
        # would otherwise be injected twice into that stage.
        seen_ids: set[str] = set()
        active_resources = []
        for r in list(sticky_resources) + list(stage.resources):
            if r.resource_id in seen_ids:
                continue
            seen_ids.add(r.resource_id)
            active_resources.append(r)

        body_json = await _inject_stage_instructions(body_json, stage, map_obj)
        body_json = await _inject_stage_lorebooks(
            body_json, active_resources, stage.name, user_id
        )
        body_json = await _inject_stage_skills(
            body_json, active_resources, stage.name, user_id
        )

        for ctx in sticky_context:
            messages = body_json.get("messages", [])
            messages.append(ctx)
            body_json["messages"] = messages

        from app.services.cantrip import process_cantrips

        stage_cantrip_ids = {
            r.resource_id for r in active_resources if r.resource_type == "cantrip"
        }
        if stage_cantrip_ids:
            body_json = await process_cantrips(
                body_json, user_id, request_headers,
                tags=tags,
                internal_chat_id=body_json.get("_gitv_chat_id", ""),
                only_ids=stage_cantrip_ids,
                stage_index=stage_idx,
            )
            pending_strips = body_json.pop("_gitv_prompt_strips", None)
            if pending_strips:
                from app.services.cantrip import apply_prompt_strips

                apply_prompt_strips(body_json, pending_strips)
            if body_json.get("_gitv_history_ops"):
                from app.services.cantrip import apply_history_ops

                apply_history_ops(body_json)
            else:
                body_json.pop("_gitv_history_ops", None)
            if debug_on:
                ran = [
                    c for c in body_json.get("_gitv_debug", {}).get("run", {}).get("cantrips", [])
                    if c.get("id") in stage_cantrip_ids and c.get("triggered")
                ]
                debug_capture(
                    body_json, "map_stage_cantrips",
                    f"Stage {stage_idx + 1} Cantrips: {stage.name}",
                    item_id=stage.id, item_name=stage.name,
                    detail=f"{len(ran)} of {len(stage_cantrip_ids)} ran",
                    metadata={
                        "stage_index": stage_idx,
                        "ran": [{"id": c["id"], "name": c["name"]} for c in ran],
                    },
                )

        # 0.35.0: this stage's inject-after-cantrips lorebooks apply here,
        # after the stage cantrip pass -- stage cantrips read
        # context.chat.last_messages, so entries not yet injected at cantrip
        # time are invisible to them. Always popped, so a stage's stash can
        # never leak into the next stage iteration.
        stage_deferred = body_json.pop("_gitv_stage_deferred_lorebook", None)
        if stage_deferred:
            from app.services.lorebook import inject_entries as _inject_entries

            body_json["messages"] = _inject_entries(
                body_json["messages"],
                stage_deferred,
                cache_friendly=bool(body_json.get("_gitv_cache_friendly")),
            )
            logger.info(
                "Map stage '%s': %d lorebook entries injected after cantrips",
                stage.name, len(stage_deferred),
            )
            if debug_on:
                debug_capture(
                    body_json, "map_stage_lorebook_deferred",
                    f"Stage {stage_idx + 1} Lorebook Injection (Post-Cantrip): {stage.name}",
                    item_id=stage.id, item_name=stage.name,
                    detail=f"{len(stage_deferred)} deferred entries injected after stage cantrips",
                    metadata={
                        "stage_index": stage_idx,
                        "entries": [
                            {"lorebook_name": e.lorebook_name, "entry_name": e.name}
                            for e in stage_deferred
                        ],
                    },
                )

        # Phase 20 (0.37.0): entries this stage's cantrips just wrote inject
        # into this stage's forward. Popped always, so a stage's delta can
        # never leak into the next stage iteration.
        stage_dynamic_delta = body_json.pop("_gitv_dynamic_lorebook_delta", None)
        if stage_dynamic_delta:
            from app.services.lorebook import inject_entries as _inject_entries
            from app.services.metrics import record_prompt_object

            body_json["messages"] = _inject_entries(
                body_json["messages"],
                stage_dynamic_delta,
                cache_friendly=bool(body_json.get("_gitv_cache_friendly")),
            )
            logger.info(
                "Map stage '%s': %d dynamic lorebook entries injected (same-turn)",
                stage.name, len(stage_dynamic_delta),
            )
            for e in stage_dynamic_delta:
                record_prompt_object(
                    body_json, "lorebook_entry", e.entry_id,
                    0, estimate_tokens(e.content), parent_id=e.lorebook_id,
                )
            if debug_on:
                debug_capture(
                    body_json, "map_stage_dynamic_lorebook",
                    f"Stage {stage_idx + 1} Dynamic Lorebook Injection: {stage.name}",
                    item_id=stage.id, item_name=stage.name,
                    detail=(
                        f"{len(stage_dynamic_delta)} entr"
                        f"{'y' if len(stage_dynamic_delta) == 1 else 'ies'} "
                        "written by stage cantrips injected this stage"
                    ),
                    metadata={
                        "stage_index": stage_idx,
                        "entries": [
                            {
                                "lorebook_name": e.lorebook_name,
                                "entry_name": e.name,
                                "entry_id": e.entry_id,
                            }
                            for e in stage_dynamic_delta
                        ],
                    },
                )

        if debug_on:
            debug_capture(
                body_json, "map_stage_parameters",
                f"Stage {stage_idx + 1} LLM Parameters: {stage.name}",
                item_id=stage.id, item_name=stage.name,
                detail=(
                    ", ".join(
                        f"{k}={v} (from {stage_param_sources.get(k, '?')})"
                        for k, v in stage_params.items()
                    )
                    if stage_params else "No parameters configured"
                ),
                metadata={
                    "stage_index": stage_idx,
                    "resolved": stage_params,
                    "sources": stage_param_sources,
                },
            )
            debug_capture(
                body_json, "map_stage", f"Map Stage {stage_idx + 1}: {stage.name}",
                item_id=stage.id, item_name=stage.name,
                detail=f"{len(active_resources)} resource(s), output mode '{stage.output_mode}'",
                setting="endpoint", setting_value=endpoints[0].name if endpoints else "",
                metadata={
                    "stage_index": stage_idx,
                    "map_id": map_obj.id,
                    "map_name": map_obj.name,
                    "endpoint_tag": getattr(stage, "endpoint_tag", "") or "",
                    "endpoint_resolved": endpoints[0].name if endpoints else "",
                    "model_override": model or "",
                    "output_mode": stage.output_mode,
                    "base_prompt_mode": stage.base_prompt_mode,
                    "history_window": history_window,
                    "condition": stage.condition_json or None,
                    "verification_enabled": stage.verification_enabled,
                    "driver_callable_turns": stage.driver_callable_turns,
                    "resources": [
                        {
                            "id": r.resource_id,
                            "type": r.resource_type,
                            "sticky": bool(r.sticky),
                        }
                        for r in active_resources
                    ],
                },
            )

        if stage.driver_callable_turns > 0:
            # Offer the stage's own driver-callable cantrips as tools: the
            # model must be told they exist before the first forward (the
            # original no-op gap), and the tool loop runs on the stage's own
            # forwarder -- every round through the stage's failover chain and
            # parameters, recorded as map-stage LLM calls.
            from app.services.cantrip import _load_active_cantrips
            from app.services.driver_callable import build_tool_notification
            from app.services.group_resolver import group_direct_members
            from app.services.proxy import inject_tool_notification_safe
            from app.services.tagging import should_activate_resource

            direct_ids = group_direct_members(body_json)
            load_extra_ids = direct_ids | stage_cantrip_ids if stage_cantrip_ids else direct_ids
            async with async_session() as db:
                # Same rule as _run_driver_callable_loop: stage binding is
                # routing, not activation (rule 19). stage_cantrip_ids only
                # narrows which activated tools this stage offers.
                stage_tools = [
                    c for c in await _load_active_cantrips(
                        db, user_id, "pre_driver", direct_member_ids=load_extra_ids
                    )
                    if c.run_driver_callable
                    and (not stage_cantrip_ids or c.id in stage_cantrip_ids)
                    and (
                        c.id in direct_ids
                        or should_activate_resource(
                            c.tag, "cantrip", c.is_active, c.is_public, c.user_id, user_id, tags or []
                        )
                    )
                ]
            dc_turns = min(stage.driver_callable_turns, caps["max_driver_callable_turns"])
            if stage_tools and dc_turns > 0:
                notification = build_tool_notification(stage_tools, dc_turns)
                body_json["messages"] = inject_tool_notification_safe(
                    body_json.get("messages", []), notification
                )
                body_json["_gitv_driver_callable"] = True
                body_json["_gitv_driver_callable_turns"] = dc_turns

        if body_json.get("_gitv_driver_callable"):
            from app.services.proxy import _run_driver_callable_loop

            async def _stage_forward(loop_body_dict: dict[str, Any]):
                stage_body = {**body_json, "messages": loop_body_dict["messages"]}
                result = await _forward_stage_llm(
                    stage_body, endpoints, model, timeout,
                    stage_index=stage_idx, user_layer=user_layer, stage_layer=stage_layer,
                )
                # A tool round forwards a copy; a failure, and a note queued
                # on that copy, have to reach the body the proxy reads.
                for key in ("_gitv_upstream_failure", "_gitv_pending_notices"):
                    if stage_body.get(key):
                        body_json[key] = stage_body[key]
                return result

            loop_result = await _run_driver_callable_loop(
                body_json, "POST", "", {}, timeout, user_id, request_headers or {},
                forward=_stage_forward,
                tool_only_ids=stage_cantrip_ids or None,
                stage_index=stage_idx,
            )
            if loop_result is not None:
                response_data, status_code = loop_result
            else:
                response_data, status_code = await _forward_stage_llm(
                    body_json, endpoints, model, timeout, stage_index=stage_idx,
                    user_layer=user_layer, stage_layer=stage_layer,
                )
            body_json.pop("_gitv_driver_callable", None)
            body_json.pop("_gitv_driver_callable_turns", None)
        else:
            response_data, status_code = await _forward_stage_llm(
                body_json, endpoints, model, timeout, stage_index=stage_idx,
                user_layer=user_layer, stage_layer=stage_layer,
            )

        if status_code != 200:
            logger.warning("Map stage '%s': LLM returned %d", stage.name, status_code)
            body_json["_gitv_map_status_code"] = status_code
            return response_data

        content = (
            (response_data.get("choices") or [{}])[0].get("message") or {}
        ).get("content", "")

        if debug_on:
            message = (response_data.get("choices") or [{}])[0].get("message") or {}
            thinking = message.get("reasoning_content") or message.get("thinking") or ""
            debug_capture_response(
                body_json, "map_stage_output", f"Stage {stage_idx + 1} Output: {stage.name}",
                content_after=content,
                detail=f"{len(content)} chars",
                metadata={
                    "stage_index": stage_idx,
                    "stage_id": stage.id,
                    "output_mode": stage.output_mode,
                    **({"thinking": thinking} if thinking else {}),
                },
            )

        if stage.verification_enabled:
            async def _regenerate_stage(failed_content: str, violation_reason: str) -> str | None:
                nonlocal response_data, content
                retry_body = copy.deepcopy(body_json)
                retry_body.setdefault("messages", []).append({
                    "role": "system",
                    "content": (
                        f"[Verification Correction] The following issues were detected "
                        f"in the previous generation: {violation_reason}\n"
                        f"Regenerate the response addressing these issues. "
                        f"Do not repeat the same mistakes."
                    ),
                })
                retry_data, retry_status = await _forward_stage_llm(
                    retry_body, endpoints, model, timeout, stage_index=stage_idx,
                    user_layer=user_layer, stage_layer=stage_layer,
                )
                if retry_status != 200:
                    logger.warning(
                        "Map stage '%s': verification regeneration returned %d",
                        stage.name, retry_status,
                    )
                    return None
                from app.services.upstream import extract_response_text
                new_content = extract_response_text(retry_data)
                response_data = retry_data
                content = new_content
                if debug_on:
                    debug_capture_response(
                        body_json, "map_stage_regenerated",
                        f"Stage {stage_idx + 1} Regenerated: {stage.name}",
                        content_after=new_content,
                        detail=f"{len(new_content)} chars after correction",
                        metadata={
                            "stage_index": stage_idx,
                            "stage_id": stage.id,
                            "violation_reason": violation_reason,
                        },
                    )
                return new_content

            approved, reason, errored = await _verify_stage(
                content, stage, user_id, body_json, regenerate=_regenerate_stage
            )
            from app.services.metrics import set_metrics_retry
            set_metrics_retry(body_json, False)
            if not approved:
                logger.warning(
                    "Map stage '%s': verification failed after retries: %s. Continuing to next stage.",
                    stage.name, reason,
                )
            elif errored:
                logger.warning("Map stage '%s': %s", stage.name, reason)
            stage_verifications.append({
                "stage_index": stage_idx,
                "stage_id": stage.id,
                "stage_name": stage.name,
                "approved": approved,
                "reason": reason,
                "errored": errored,
            })
            if debug_on:
                debug_capture_response(
                    body_json, "map_stage_verification",
                    f"Stage {stage_idx + 1} Verification: {stage.name}",
                    detail=(
                        f"Not checked: {reason}" if errored
                        else "Approved" if approved
                        else f"Rejected: {reason}"
                    ),
                    metadata={
                        "stage_index": stage_idx,
                        "approved": approved,
                        "reason": reason,
                    },
                )

        if forbidden_enabled:
            notice = await _scan_stage_forbidden(content, stage, stage_idx, user_id)
            if notice:
                if is_last_stage:
                    # Nothing downstream can act on it, so say so rather than
                    # letting the finding disappear.
                    logger.warning(
                        "Map '%s': forbidden phrases in the FINAL stage '%s' reach "
                        "the client unedited -- no stage follows it. Move the "
                        "editing stage later, or add one.",
                        map_obj.name, stage.name,
                    )
                else:
                    sticky_context.append({"role": "system", "content": notice})

        # Capture mode (Maps QoL): the stage's output goes to its own cantrips
        # instead of into the prompt. They run post-driver -- context.response
        # holds the stage output -- and whatever they write to their stores is
        # the capture. The returned content is ignored: a capture stage's
        # output never re-enters the conversation (that is discard's job if
        # you also want it gone from sticky; capture implies it).
        if stage.output_mode == "capture" and stage_cantrip_ids:
            from app.services.cantrip import process_cantrips_post_driver

            try:
                await process_cantrips_post_driver(
                    content, body_json, user_id, request_headers or {},
                    tags=tags, position="pre_navigator",
                    only_ids=stage_cantrip_ids,
                    stage_index=stage_idx,
                )
            except Exception:
                logger.exception(
                    "Map stage '%s': capture pass failed; the stage output was "
                    "not captured", stage.name,
                )
            if debug_on:
                debug_capture_response(
                    body_json, "map_stage_capture",
                    f"Stage {stage_idx + 1} Capture: {stage.name}",
                    content_after=content,
                    detail=f"Stage output handed to {len(stage_cantrip_ids)} attached cantrip(s)",
                    metadata={"stage_index": stage_idx, "output_mode": "capture"},
                )

        if not is_last_stage:
            if stage.output_mode == "persist":
                sticky_context.append({"role": "assistant", "content": content})
            elif stage.output_mode == "sanitize":
                sticky_context.append({
                    "role": "system",
                    "content": f"[STAGE {stage_idx + 1} OUTPUT: {stage.name}]\n{content}\n[/STAGE OUTPUT]",
                })
            elif stage.output_mode in ("discard", "capture"):
                pass

            sticky_resources.extend(r for r in stage.resources if r.sticky)

        logger.info("Map stage '%s' completed: %d chars output", stage.name, len(content))
        clear_metrics_stage_ref(body_json)

    # Stage identity is per-stage; without this, response-side passes after
    # the loop (post-map cantrip positions) would still claim to be inside the
    # last stage.
    body_json.pop("_gitv_stage_info", None)

    if (
        response_data is not None
        and body_json.get("_gitv_map_status_code", 200) == 200
        and getattr(map_obj, "final_verification_enabled", False)
        and body_json.get("_gitv_command_overrides", {}).get("verify") is not False
    ):
        # Report-only must degrade, never fail the request: every stage has
        # already been paid for by this point, so an exception here (DB error,
        # logger failure) returns the response untouched with a log line --
        # the same containment the main verification loop gets.
        try:
            final_entry = await _run_final_map_verification(
                response_data, body_json, user_id, map_obj, tags, debug_on,
                conversation_id=request_headers.get("x-conversation-id", ""),
            )
        except Exception:
            logger.exception(
                "Map final-output verification failed for map '%s'; "
                "returning the response unverified",
                getattr(map_obj, "name", map_obj.id),
            )
            final_entry = None
        if final_entry is not None:
            stage_verifications.append(final_entry)

    # Handed to _save_debug_exchange by the map branch in proxy.py. Shaped like
    # VerificationLoopResult so the one consumer needs no special case: a map
    # "passes" only if every verified stage did.
    if stage_verifications:
        body_json["_gitv_map_vresult"] = _MapVerificationResult(stage_verifications)

    if response_data is None:
        return {
            "id": "gitv-map-empty",
            "object": "chat.completion",
            "model": body_json.get("model", ""),
            "choices": [
                {
                    "index": 0,
                    "message": {"role": "assistant", "content": ""},
                    "finish_reason": "stop",
                }
            ],
        }

    return response_data
