from __future__ import annotations

import hashlib
import logging
from typing import Any

import httpx
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import async_session
from app.models.conversation_summary import ConversationSummary
from app.models.endpoint import Endpoint
from app.models.memory_rule import MemoryRule
from app.models.user_settings import UserSettings
from app.services.budget import estimate_messages_tokens
from app.services.llm_params import parse_params, resolve

logger = logging.getLogger(__name__)

MAX_TRANSCRIPT_CHARS = 24000

DEFAULT_PROMPT = (
    "Summarize the following roleplay conversation excerpt. Preserve key facts, "
    "character development, important plot points, established relationships, locations, "
    "items, and any commitments or promises made. Write in concise bullet points. "
    "Do not add new information. Output only the summary."
)

SUMMARY_OPEN_TAG = "[CONVERSATION SUMMARY]"
SUMMARY_CLOSE_TAG = "[/CONVERSATION SUMMARY]"


def _extract_text(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for item in content:
            if isinstance(item, dict):
                text = item.get("text", "")
                if text:
                    parts.append(str(text))
        return " ".join(parts)
    return str(content) if content else ""


def estimate_tokens(messages: list[dict[str, Any]]) -> int:
    # Delegates to the app-wide estimator (budget.py). One chars/4 formula for
    # everything; the old per-message overhead (+3, +1 for role) existed only
    # here and made the summary threshold disagree with every other estimate.
    return estimate_messages_tokens(messages)


def compute_boundary_hash(messages: list[dict[str, Any]]) -> str:
    parts = []
    for msg in messages:
        role = msg.get("role", "")
        content = _extract_text(msg.get("content", ""))[:2000]
        parts.append(f"{role}|{content}")
    raw = "\n".join(parts)
    return hashlib.md5(raw.encode("utf-8")).hexdigest()


async def load_summarization_config(
    db: AsyncSession, user_id: str
) -> tuple[UserSettings | None, Endpoint | None]:
    settings_result = await db.execute(
        select(UserSettings).where(UserSettings.user_id == user_id)
    )
    user_settings = settings_result.scalar_one_or_none()
    if not user_settings or not user_settings.summarization_enabled:
        return None, None

    endpoint = None
    if user_settings.summarization_endpoint_id:
        ep_result = await db.execute(
            select(Endpoint).where(
                Endpoint.id == user_settings.summarization_endpoint_id,
                Endpoint.user_id == user_id,
                Endpoint.enabled.is_(True),
            )
        )
        endpoint = ep_result.scalar_one_or_none()

    return user_settings, endpoint


async def load_summary(
    db: AsyncSession, user_id: str, internal_chat_id: str
) -> ConversationSummary | None:
    if not internal_chat_id:
        return None
    result = await db.execute(
        select(ConversationSummary).where(
            ConversationSummary.user_id == user_id,
            ConversationSummary.internal_chat_id == internal_chat_id,
        )
    )
    return result.scalar_one_or_none()


async def save_summary(
    db: AsyncSession,
    user_id: str,
    internal_chat_id: str,
    summary: str,
    boundary_hash: str,
    message_count: int,
    token_estimate: int,
) -> ConversationSummary:
    existing = await load_summary(db, user_id, internal_chat_id)
    if existing:
        existing.summary = summary
        existing.boundary_hash = boundary_hash
        existing.message_count = message_count
        existing.token_estimate = token_estimate
    else:
        existing = ConversationSummary(
            user_id=user_id,
            internal_chat_id=internal_chat_id,
            summary=summary,
            boundary_hash=boundary_hash,
            message_count=message_count,
            token_estimate=token_estimate,
        )
        db.add(existing)
    await db.commit()
    await db.refresh(existing)
    return existing


def _format_transcript(messages: list[dict[str, Any]]) -> str:
    name_labels = {"user": "User", "assistant": "Character", "system": "System"}
    lines = []
    total = 0
    for msg in messages:
        role = msg.get("role", "unknown")
        label = name_labels.get(role, role.capitalize())
        text = _extract_text(msg.get("content", ""))
        if not text:
            continue
        line = f"{label}: {text}"
        if total + len(line) > MAX_TRANSCRIPT_CHARS:
            remaining = MAX_TRANSCRIPT_CHARS - total
            if remaining > 0:
                lines.append(line[:remaining] + " [...truncated]")
            break
        lines.append(line)
        total += len(line) + 1
    return "\n".join(lines)


def summarizer_parameters(
    user_settings: UserSettings | None, endpoint: Endpoint | None, model: str
) -> dict[str, Any]:
    """Resolve the conversation summarizer's parameters.

    The summarizer has no rule-level scope of its own, so the endpoint and its
    curated model entry are the closest layers to the call.
    """
    from app.services.routing import endpoint_parameters, model_parameter_map

    layers = [
        (
            "user settings (summarization)",
            parse_params(user_settings.summarization_parameters_json, "user settings")
            if user_settings else [],
        ),
    ]
    if endpoint is not None:
        layers.append((f"endpoint '{endpoint.name}'", endpoint_parameters(endpoint)))
        layers.append((f"model '{model}'", model_parameter_map(endpoint).get(model, [])))
    return dict(resolve(layers).values)


async def summarize_messages(
    messages: list[dict[str, Any]],
    endpoint: Endpoint,
    model: str,
    prompt: str,
    existing_summary: str = "",
    timeout: int = 120,
    configured: dict[str, Any] | None = None,
    body_json: dict[str, Any] | None = None,
    user_id: str | None = None,
) -> str:
    """Summarize `messages` on the summarization endpoint.

    Goes through `proxy._do_forward`, so a summarizer on a provider endpoint
    routes through LiteLLM exactly as the driver does, and the call gets what
    the endpoint allows on failure: its Default Model, then the endpoint
    linked as its failover. With `user_id` those links are read; without it
    the call stays on this endpoint. `configured` is the layer the caller
    owns, the user's summarization parameters; the endpoint's and the model's
    are resolved for each attempt.

    Every failure returns `existing_summary` and lets the request through
    unsummarized -- summarization must never block a reply. `body_json` carries
    the debug trace so that degradation is recorded rather than silent, and
    takes the note that tells the player.
    """
    from app.services.debug import debug_capture
    from app.services.debug_metrics import PURPOSE_SUMMARIZER
    from app.services.routing import _endpoint_to_candidate, with_failover_links
    from app.services.upstream import extract_response_text, side_call

    def _degraded(detail: str) -> str:
        logger.warning("Summarization did not run: %s", detail)
        if body_json is not None:
            body_json["_gitv_summarizer_degraded"] = True
            debug_capture(
                body_json, "summarization_error", "Summarization",
                detail=f"Did not run: {detail}. Conversation forwarded unsummarized.",
                metadata={"error": detail, "endpoint": endpoint.name},
            )
        return existing_summary

    transcript = _format_transcript(messages)
    if not transcript:
        if body_json is not None:
            body_json["_gitv_summarizer_empty_delta"] = True
        return existing_summary

    if existing_summary:
        user_content = (
            f"Previous summary:\n{existing_summary}\n\n"
            f"New conversation excerpt to incorporate into the summary:\n{transcript}\n\n"
            f"Produce an updated, consolidated summary."
        )
    else:
        user_content = f"Conversation excerpt to summarize:\n{transcript}"

    if user_id is None:
        chain = [_endpoint_to_candidate(endpoint)]
    else:
        async with async_session() as db:
            linked = await with_failover_links(db, [endpoint], user_id)
            chain = [_endpoint_to_candidate(ep) for ep in linked]

    def build(candidate: Any, call_model: str) -> dict[str, Any]:
        # `temperature` is a default here, not a fixed value -- a configured
        # parameter at any layer overrides it.
        return {
            "model": call_model,
            "messages": [
                {"role": "system", "content": prompt or DEFAULT_PROMPT},
                {"role": "user", "content": user_content},
            ],
            "temperature": 0.2,
            "stream": False,
        }

    def params(candidate: Any, call_model: str) -> dict[str, Any]:
        return {
            **(configured or {}),
            **dict(resolve([
                (f"endpoint '{candidate.endpoint_name}'", list(candidate.parameters)),
                (f"model '{call_model}'", list(candidate.params_for_model(call_model))),
            ]).values),
        }

    def unusable(data: dict[str, Any]) -> str | None:
        if not data.get("choices"):
            return "no choices"
        return None if extract_response_text(data).strip() else "empty content"

    outcome = await side_call(
        body_json, chain, model, build, params,
        purpose=PURPOSE_SUMMARIZER, timeout=httpx.Timeout(timeout, connect=15.0),
        section="the summary", consequence="The conversation went on without a new summary.",
        accept=unusable,
    )
    if outcome.data is None:
        return _degraded(f"the endpoint returned {outcome.last_error}")
    return extract_response_text(outcome.data).strip()


def build_summary_context_block(summary: str) -> str:
    summary = summary.strip()
    if not summary:
        return ""
    return f"{SUMMARY_OPEN_TAG}\n{summary}\n{SUMMARY_CLOSE_TAG}"


def _split_dialogue(messages: list[dict[str, Any]]) -> list[int]:
    return [i for i, m in enumerate(messages) if m.get("role") != "system"]


def _compress_messages(
    messages: list[dict[str, Any]],
    compress_indices: set[int],
    summary_block: str,
) -> list[dict[str, Any]]:
    if not compress_indices:
        return messages

    result: list[dict[str, Any]] = []
    inserted = False
    for i, msg in enumerate(messages):
        if i in compress_indices:
            if not inserted:
                result.append({"role": "system", "content": summary_block})
                inserted = True
            continue
        result.append(msg)

    if not inserted:
        result.insert(0, {"role": "system", "content": summary_block})

    return result


async def resolve_memory_rule(
    db: AsyncSession, user_id: str, tags: list | None
) -> MemoryRule | None:
    """Find the first matching memory rule for the given tags.

    Rules are evaluated in execution_order. Tagged rules are checked first,
    then untagged (default) rules. Returns None if no rules match.
    """
    # Candidates, not decisions: a tagged inactive rule must reach the tag check
    # for its tag to be able to select it.
    result = await db.execute(
        select(MemoryRule)
        .where(
            MemoryRule.user_id == user_id,
            or_(MemoryRule.is_active.is_(True), MemoryRule.tag != ""),
        )
        .order_by(MemoryRule.execution_order, MemoryRule.created_at)
    )
    all_rules = list(result.scalars().all())

    if not all_rules:
        return None

    from app.services.tagging import tag_matches_resource

    tagged_rule = None
    default_rule = None

    # Match-only for the tagged branch, as for maps: one rule wins, so the Active
    # flag cannot also mean "apply to everything" without the first active tagged
    # rule hijacking every request that carries any tag. The untagged active rule
    # is the blanket source here.
    for rule in all_rules:
        if rule.tag:
            if tagged_rule is None and tag_matches_resource(
                rule.tag, "memory-rule", False, rule.user_id, user_id, tags or []
            ):
                tagged_rule = rule
                break
        elif rule.is_active and not default_rule:
            default_rule = rule

    return tagged_rule or default_rule


async def maybe_summarize(
    body_json: dict[str, Any], user_id: str, internal_chat_id: str,
    tags: list | None = None,
) -> dict[str, Any]:
    if not internal_chat_id:
        return body_json

    messages = body_json.get("messages", [])
    if not messages:
        return body_json

    try:
        async with async_session() as db:
            user_settings, endpoint = await load_summarization_config(db, user_id)
            memory_rule = await resolve_memory_rule(db, user_id, tags)

        if not user_settings:
            return body_json

        if memory_rule and not memory_rule.summarization_enabled:
            logger.info("Memory rule '%s' disabled summarization for this request", memory_rule.name)
            return body_json

        threshold = max(1, user_settings.summarization_token_threshold)
        keep_recent = max(0, user_settings.summarization_keep_recent)
        prompt = user_settings.summarization_prompt or DEFAULT_PROMPT

        if memory_rule:
            if memory_rule.token_threshold > 0:
                threshold = max(1, memory_rule.token_threshold)
            if memory_rule.keep_recent > 0:
                keep_recent = max(0, memory_rule.keep_recent)
            if memory_rule.prompt:
                prompt = memory_rule.prompt
            logger.info("Memory rule '%s' applied to summarization", memory_rule.name)

        total_tokens = estimate_tokens(messages)
        if total_tokens < threshold:
            return body_json

        dialogue_indices = _split_dialogue(messages)
        if len(dialogue_indices) <= keep_recent:
            return body_json

        keep = keep_recent
        block_size = int(getattr(user_settings, "summarization_block_size", 0) or 0)
        eligible_indices = dialogue_indices[:-keep] if keep > 0 else list(dialogue_indices)
        if block_size > 1:
            aligned_count = (len(eligible_indices) // block_size) * block_size
            if aligned_count == 0:
                return body_json
            compress_indices = eligible_indices[:aligned_count]
        else:
            compress_indices = eligible_indices

        compress_indices_set = set(compress_indices)
        to_compress = [messages[i] for i in compress_indices]
        boundary = compute_boundary_hash(to_compress)

        async with async_session() as db:
            existing = await load_summary(db, user_id, internal_chat_id)

        summary_text = ""
        if existing and existing.boundary_hash == boundary and existing.summary:
            summary_text = existing.summary
            logger.info(
                "Summarization: reuse cached summary for chat %s (%d msgs compressed)",
                internal_chat_id[:12],
                len(to_compress),
            )
        else:
            if endpoint is None:
                # A summary is due, summarization is on, and nothing is picked
                # to make it. The player is told, as for a call that failed on
                # every attempt, and the conversation goes on as it is.
                from app.services.upstream import _note_did_not_run

                _note_did_not_run(
                    body_json, "The summary",
                    "the endpoint picked for it is missing or disabled"
                    if user_settings.summarization_endpoint_id
                    else "no endpoint is picked for it",
                    "The conversation went on without a new summary.",
                )
                return body_json
            body_json.pop("_gitv_summarizer_degraded", None)
            body_json.pop("_gitv_summarizer_empty_delta", None)
            messages_for_llm = to_compress
            prior_summary = ""
            is_incremental = False
            if (
                existing
                and existing.summary
                and 0 < existing.message_count < len(to_compress)
            ):
                prefix_hash = compute_boundary_hash(to_compress[: existing.message_count])
                if prefix_hash == existing.boundary_hash:
                    messages_for_llm = to_compress[existing.message_count :]
                    prior_summary = existing.summary
                    is_incremental = True
                    logger.info(
                        "Summarization: incremental delta for chat %s (%d -> %d msgs, delta=%d)",
                        internal_chat_id[:12],
                        existing.message_count,
                        len(to_compress),
                        len(messages_for_llm),
                    )
                else:
                    logger.info(
                        "Summarization: prefix diverged for chat %s; rebuilding full summary (%d msgs)",
                        internal_chat_id[:12],
                        len(to_compress),
                    )

            summary_text = await summarize_messages(
                messages_for_llm,
                endpoint,
                user_settings.summarization_model,
                prompt,
                existing_summary=prior_summary,
                # The user's layer only. The endpoint's and the model's are
                # resolved per attempt, because a failover carries its own.
                configured=summarizer_parameters(user_settings, None, ""),
                body_json=body_json,
                user_id=user_id,
            )
            degraded = bool(body_json.pop("_gitv_summarizer_degraded", False))
            empty_delta = bool(body_json.pop("_gitv_summarizer_empty_delta", False))
            if degraded or empty_delta:
                # Never compress newly-aged messages under a stale summary that
                # never incorporated them, and never promote the stored boundary
                # when the summarizer did not actually summarize the delta.
                if is_incremental and existing and existing.summary:
                    compress_indices_set = set(compress_indices[: existing.message_count])
                    summary_text = existing.summary
                else:
                    return body_json
            elif summary_text:
                async with async_session() as db:
                    await save_summary(
                        db, user_id, internal_chat_id, summary_text,
                        boundary, len(to_compress), total_tokens,
                    )
                logger.info(
                    "Summarization: generated summary for chat %s (%d msgs -> %d chars)",
                    internal_chat_id[:12],
                    len(to_compress),
                    len(summary_text),
                )

        if not summary_text:
            return body_json

        summary_block = build_summary_context_block(summary_text)
        body_json["messages"] = _compress_messages(messages, compress_indices_set, summary_block)
        return body_json
    except Exception:
        logger.exception("Summarization failed, forwarding original request")
        return body_json
