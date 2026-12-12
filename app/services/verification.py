from __future__ import annotations

import json
import logging
import re
import time
from dataclasses import dataclass, field
from typing import Any

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import async_session
from app.models.endpoint import Endpoint
from app.models.user_settings import UserSettings
from app.models.verification import VerificationLog, VerificationRule
from app.services.llm_params import ParamDef, apply_to_body, parse_params, resolve
from app.services.routing import FailoverEndpoint

logger = logging.getLogger(__name__)

# Seeded defaults for the judge call. These were hard-coded literals until Phase
# 23; they are still the defaults, but a configured parameter at any layer now
# overrides them.
JUDGE_DEFAULTS: dict[str, Any] = {"max_tokens": 200, "temperature": 0.1}

VERIFICATION_SYSTEM_PROMPT = """You are a response verification system for an AI roleplay proxy.
Evaluate the given AI response against the provided rules.

Respond ONLY with a JSON object. No other text. Use this exact format:
{"violation": false, "reason": "", "severity": "none"}
{"violation": true, "reason": "Brief explanation of what rule was violated", "severity": "low|medium|high"}

Severity levels:
- none: No issue
- low: Minor issue that doesn't significantly impact quality
- medium: Noticeable problem that should be corrected
- high: Serious violation that breaks character, ignores instructions, or ruins the scene"""


@dataclass
class VerificationJudgment:
    violation: bool
    reason: str
    severity: str
    rule_name: str = ""
    raw_response: str = ""
    thinking: str = ""
    # True when this judgment is `violation=False` because the judge never ran,
    # not because the response passed. Without it a dead verification endpoint is
    # indistinguishable from a clean pass at every surface -- which is exactly
    # how the LiteLLM transport gap stayed invisible.
    errored: bool = False
    rule_id: str = ""

    @property
    def passed(self) -> bool:
        return not self.violation


@dataclass
class VerificationCheckResult:
    approved: bool
    judgments: list[VerificationJudgment] = field(default_factory=list)
    violations: list[VerificationJudgment] = field(default_factory=list)

    @property
    def has_violations(self) -> bool:
        return len(self.violations) > 0

    @property
    def errors(self) -> list[VerificationJudgment]:
        """Judgments that approved by default because the judge did not run."""
        return [j for j in self.judgments if j.errored]

    @property
    def combined_reason(self) -> str:
        return "; ".join(v.reason for v in self.violations if v.reason)

    @property
    def combined_error_note(self) -> str:
        return " ".join(j.thinking for j in self.errors if j.thinking)


def judge_error_note(detail: str, rule_name: str) -> str:
    """The sentence a user reads when a rule was skipped rather than passed.

    `detail` is the HTTP status ("a 404 error") or the failure kind ("an
    exception"), phrased to slot into the sentence.
    """
    return (
        f"Verification resulted in {detail}, so rule '{rule_name}' did not process. "
        "The response was returned unchecked."
    )


@dataclass
class VerificationLoopResult:
    approved: bool
    final_content: str
    final_response_data: dict[str, Any]
    retries_used: int
    check_history: list[VerificationCheckResult]
    logs: list[VerificationLog]


def _build_verification_messages(
    content: str, rule_prompt: str, forbidden_context: str = ""
) -> list[dict[str, str]]:
    user_content = (
        f"Rules to check:\n{rule_prompt}\n\n"
        f"---\nResponse to evaluate:\n{content[:4000]}\n---\n\n"
    )
    if forbidden_context:
        user_content += f"{forbidden_context}\n\n"
    user_content += "Return JSON only."

    return [
        {"role": "system", "content": VERIFICATION_SYSTEM_PROMPT},
        {
            "role": "user",
            "content": user_content,
        },
    ]


def _parse_judgment(text: str, rule_name: str = "") -> VerificationJudgment:
    raw = text
    text = text.strip()

    start = text.find("{")
    end = text.rfind("}")
    if start != -1 and end != -1 and end > start:
        text = text[start : end + 1]

    try:
        data = json.loads(text)
        return VerificationJudgment(
            violation=bool(data.get("violation", False)),
            reason=str(data.get("reason", "")),
            severity=str(data.get("severity", "none")),
            rule_name=rule_name,
            raw_response=raw,
        )
    except (json.JSONDecodeError, TypeError):
        logger.warning("Could not parse verification response: %s", text[:200])
        return VerificationJudgment(
            violation=False,
            reason="Verification LLM returned unparseable response",
            severity="none",
            rule_name=rule_name,
            raw_response=raw,
        )


def resolve_judge_params_for_candidate(
    user_layer: list[ParamDef],
    candidate: FailoverEndpoint,
    model: str,
    rule: VerificationRule | None,
) -> dict[str, Any]:
    """Resolve one judge call's parameters from a failover candidate.

    Candidates may differ in endpoint and model, so the endpoint and per-model
    layers have to be re-resolved for each one rather than reusing the first
    candidate's set -- the same reasoning as `_forward_with_failover` in
    `proxy.py`. `FailoverEndpoint` carries both layers already, read while the
    session was open.
    """
    layers: list[tuple[str, list[ParamDef]]] = [("user settings (verification)", user_layer)]
    label = f"endpoint '{candidate.endpoint_name}'" if candidate.endpoint_name else "endpoint"
    layers.append((label, candidate.parameters))
    layers.append((f"model '{model}'", candidate.params_for_model(model)))
    if rule is not None:
        layers.append(
            (f"verification rule '{rule.name}'", parse_params(rule.parameters_json, "rule"))
        )
    return dict(resolve(layers).values)


def _judge_candidates(
    rule: VerificationRule,
    endpoint: Endpoint,
    model: str,
    rule_endpoints: dict[str, tuple[Endpoint, str]] | None,
    rule_chains: dict[str, list[FailoverEndpoint]] | None,
) -> list[FailoverEndpoint]:
    """The ordered endpoints this rule's judge may be tried on.

    `run_verification_loop` supplies real failover chains built while the DB
    session was open. Callers without one (the ad-hoc test endpoint, and the
    tests) get a single-candidate chain from the endpoint they passed, so there
    is one code path rather than two.
    """
    from app.services.routing import _endpoint_to_candidate

    if rule_chains and rule.id in rule_chains and rule_chains[rule.id]:
        return rule_chains[rule.id]

    rule_ep, rule_model = endpoint, model
    if rule_endpoints and rule.id in rule_endpoints:
        rule_ep, rule_model = rule_endpoints[rule.id]
    if rule_ep is None:
        return []
    return [_endpoint_to_candidate(rule_ep, rule_model)]


async def check_response(
    content: str,
    rules: list[VerificationRule],
    endpoint: Endpoint,
    model: str,
    timeout: int = 120,
    forbidden_context: str = "",
    rule_endpoints: dict[str, tuple[Endpoint, str]] | None = None,
    rule_chains: dict[str, list[FailoverEndpoint]] | None = None,
    user_param_layer: list[ParamDef] | None = None,
    body_json: dict[str, Any] | None = None,
) -> VerificationCheckResult:
    """Judge `content` against each rule, one upstream call per rule.

    Every call goes through `proxy._do_forward`, so a judge on a provider
    endpoint routes through LiteLLM exactly as the driver does. Each rule
    makes the attempts its judge endpoint allows on failure -- its Default
    Model, then the endpoint linked as its failover -- the same ones the
    main reply makes. Only when they are exhausted is the judgment marked
    errored, and then the reply carries a note saying the check did not run.

    A non-200 has always meant "no violation, continue" -- an unreachable judge
    must not block the user's response. That is preserved, but the judgment is
    now marked `errored` and carries a note saying the rule did not run.
    """
    from app.services.debug_metrics import PURPOSE_VERIFICATION, record_llm_call
    from app.services.proxy import _build_upstream_url, _do_forward, auth_headers

    judgments: list[VerificationJudgment] = []
    violations: list[VerificationJudgment] = []
    httpx_timeout = httpx.Timeout(timeout, connect=15.0)

    if not rules and forbidden_context:
        judgment = VerificationJudgment(
            violation=True,
            reason="Forbidden words/phrases detected in response",
            severity="high",
            rule_name="forbidden_words",
        )
        judgments.append(judgment)
        violations.append(judgment)
        return VerificationCheckResult(
            approved=False, judgments=judgments, violations=violations
        )

    # Hybrid verification: run per-rule regex pre-checks before any LLM judge
    # call. If any regex matches, short-circuit immediately with zero Navigator
    # API calls so the caller can retry or log at zero judge cost.
    regex_errored_rules: set[int] = set()
    for rule in rules:
        pattern = (getattr(rule, "regex_pattern", "") or "").strip()
        if not pattern:
            continue
        try:
            if re.search(pattern, content):
                judgment = VerificationJudgment(
                    violation=True,
                    reason=f"Regex pre-check matched: {pattern}",
                    severity="high",
                    rule_name=rule.name,
                    rule_id=getattr(rule, "id", ""),
                )
                judgments.append(judgment)
                violations.append(judgment)
        except re.error as exc:
            regex_errored_rules.add(id(rule))
            logger.warning(
                "Invalid regex pattern on verification rule '%s': %s",
                rule.name, exc,
            )

    if violations:
        if body_json is not None:
            from app.services.debug import debug_capture_response

            debug_capture_response(
                body_json,
                "verification_regex_precheck",
                "Verification Regex Pre-Check",
                content_after=content,
                detail="; ".join(v.reason for v in violations),
                metadata={
                    "matched_rules": [v.rule_name for v in violations],
                    "violation_count": len(violations),
                },
            )
        return VerificationCheckResult(
            approved=False,
            judgments=judgments,
            violations=violations,
        )

    for rule in rules:
        candidates = _judge_candidates(rule, endpoint, model, rule_endpoints, rule_chains)
        if not candidates:
            has_regex = bool((getattr(rule, "regex_pattern", "") or "").strip())
            # Why the check could not run, when it could not. A regex that
            # passed did the checking on its own, so that rule leaves no note.
            not_run = ""
            if id(rule) in regex_errored_rules:
                not_run = "its regex does not compile and no endpoint is set for it"
                judgments.append(
                    VerificationJudgment(
                        violation=False,
                        reason=f"Invalid regex pattern on rule '{rule.name}' (no judge endpoint configured)",
                        severity="none",
                        rule_name=rule.name,
                        rule_id=getattr(rule, "id", ""),
                        thinking=judge_error_note(
                            "an invalid regex pattern and no available endpoint",
                            rule.name,
                        ),
                        errored=True,
                    )
                )
            elif has_regex:
                judgments.append(
                    VerificationJudgment(
                        violation=False,
                        reason="Regex pre-check passed (no judge endpoint configured)",
                        severity="none",
                        rule_name=rule.name,
                        rule_id=getattr(rule, "id", ""),
                        errored=False,
                    )
                )
            else:
                not_run = (
                    "the endpoint set for it is missing or disabled"
                    if getattr(rule, "verification_endpoint_id", None)
                    else "no endpoint is set for it"
                )
                judgments.append(
                    VerificationJudgment(
                        violation=False,
                        reason="No verification endpoint available",
                        severity="none",
                        rule_name=rule.name,
                        thinking=judge_error_note("no available endpoint", rule.name),
                        errored=True,
                    )
                )
            if not_run:
                from app.services.upstream import _note_did_not_run

                # The reply goes on unchecked by this rule; the player is told.
                _note_did_not_run(
                    body_json, f"The '{rule.name}' check", not_run, "The reply was not checked."
                )
            continue

        messages = _build_verification_messages(content, rule.prompt, forbidden_context)
        judged = False
        last_detail = "an unknown error"
        # Every attempt that failed, as the fallback notice names it.
        failed: list[dict[str, str]] = []

        from app.services.debug_metrics import error_message
        from app.services.routing import NO_MODEL_REASON, attempts_for, side_call_model
        from app.services.upstream import _fallback_notice, _note_detail, _note_failed_call, _note_fallback

        # The judge model on the configured endpoint, then what that endpoint
        # allows on failure -- its Default Model, the endpoint it links to --
        # the same attempts the main reply would make.
        for attempt_no, attempt in enumerate(attempts_for(candidates)):
            candidate = attempt.candidate
            judge_model = side_call_model(attempt.model or model, body_json)
            if not judge_model:
                last_detail = "no model"
                failed.append({
                    "endpoint": candidate.endpoint_name, "model": "", "error": NO_MODEL_REASON,
                })
                continue
            params = resolve_judge_params_for_candidate(
                user_param_layer or [], candidate, judge_model, rule
            )

            body: dict[str, Any] = {
                "model": judge_model,
                "messages": messages,
                **JUDGE_DEFAULTS,
                "stream": False,
            }
            body = apply_to_body(body, params)

            url = _build_upstream_url(
                candidate.base_url, "/v1/chat/completions", candidate.api_base_path
            )
            headers = auth_headers(candidate.api_key)

            started = time.monotonic()
            try:
                data, status_code = await _do_forward(
                    "POST", url, headers, json.dumps(body).encode(), httpx_timeout,
                    provider=candidate.provider,
                    base_url=candidate.base_url,
                    api_key=candidate.api_key,
                    configured=params,
                )
            except Exception as exc:
                logger.exception("Verification check failed for rule '%s'", rule.name)
                record_llm_call(
                    body_json or {},
                    purpose=PURPOSE_VERIFICATION,
                    latency_ms=(time.monotonic() - started) * 1000.0,
                    status_code=0,
                    response_data=None,
                    messages=messages,
                    endpoint_id=candidate.endpoint_id,
                    endpoint_name=candidate.endpoint_name,
                    provider=candidate.provider,
                    model_requested=judge_model,
                    failover_attempt=attempt_no,
                    error=f"{type(exc).__name__}: {exc}"[:500],
                    rule_id=rule.id,
                )
                last_detail = "an exception"
                failed.append({
                    "endpoint": candidate.endpoint_name,
                    "model": judge_model,
                    "error": _note_detail(f"{type(exc).__name__}: {exc}"),
                })
                continue

            record_llm_call(
                body_json or {},
                purpose=PURPOSE_VERIFICATION,
                latency_ms=(time.monotonic() - started) * 1000.0,
                status_code=status_code,
                response_data=data,
                messages=messages,
                endpoint_id=candidate.endpoint_id,
                endpoint_name=candidate.endpoint_name,
                provider=candidate.provider,
                model_requested=judge_model,
                failover_attempt=attempt_no,
                rule_id=rule.id,
            )

            if status_code != 200:
                logger.warning(
                    "Verification LLM returned %d for rule '%s' on endpoint '%s': %s",
                    status_code, rule.name, candidate.endpoint_name, str(data)[:200],
                )
                last_detail = f"a {status_code} error"
                reason = _note_detail(error_message(data))
                failed.append({
                    "endpoint": candidate.endpoint_name,
                    "model": judge_model,
                    "error": f"HTTP {status_code}" + (f": {reason}" if reason else ""),
                })
                continue

            choices = data.get("choices") or []
            if not choices:
                logger.warning(
                    "Verification LLM returned empty choices for rule '%s' on endpoint '%s'",
                    rule.name, candidate.endpoint_name,
                )
                last_detail = "empty choices"
                failed.append({
                    "endpoint": candidate.endpoint_name,
                    "model": judge_model,
                    "error": "empty choices",
                })
                continue

            from app.services.upstream import extract_response_text
            llm_content = extract_response_text(data)
            message = choices[0].get("message", {}) if isinstance(choices[0], dict) else {}
            thinking = (message.get("reasoning_content", "") or message.get("thinking", "")) if isinstance(message, dict) else ""

            if failed and body_json is not None:
                _note_fallback(
                    body_json,
                    _fallback_notice(
                        failed, candidate.endpoint_name, judge_model, attempt.default_retry,
                        f"the '{rule.name}' check", named=candidates[0].model or model,
                    ),
                )

            judgment = _parse_judgment(llm_content, rule.name)
            judgment.thinking = thinking
            judgments.append(judgment)
            if judgment.violation:
                violations.append(judgment)
            judged = True
            break

        if not judged:
            # The reply goes on unchecked; the player is told it was.
            _note_failed_call(
                body_json, f"The '{rule.name}' check", failed, "The reply was not checked."
            )
            judgments.append(
                VerificationJudgment(
                    violation=False,
                    reason=f"Verification endpoint error ({last_detail})",
                    severity="none",
                    rule_name=rule.name,
                    thinking=judge_error_note(last_detail, rule.name),
                    errored=True,
                )
            )

    return VerificationCheckResult(
        approved=len(violations) == 0,
        judgments=judgments,
        violations=violations,
    )


def _apply_resubmission_strategy(
    body_json: dict[str, Any],
    violations: list[VerificationJudgment],
    strategy: str,
    current_content: str = "",
) -> dict[str, Any]:
    # Deep-copy only the upstream-facing keys; _gitv_* internals (including the
    # failover chain, which holds non-serializable FailoverEndpoint objects) are
    # excluded so the retry body is clean JSON.
    result = json.loads(json.dumps(
        {k: v for k, v in body_json.items() if not k.startswith("_gitv")}
    ))
    combined_reason = "; ".join(v.reason for v in violations if v.reason)

    if strategy == "rewrite":
        violating_content = current_content
        if not violating_content:
            for msg in reversed(result.get("messages", [])):
                if msg.get("role") == "assistant":
                    violating_content = msg.get("content", "")
                    break

        if violating_content:
            result.setdefault("messages", []).append(
                {"role": "assistant", "content": violating_content}
            )
        result["messages"].append(
            {
                "role": "user",
                "content": (
                    f"[Correction Required] The previous response had issues: "
                    f"{combined_reason}\nPlease rewrite the response fixing these problems."
                ),
            }
        )
    else:
        result.setdefault("messages", []).append(
            {
                "role": "system",
                "content": (
                    f"[Verification Correction] The following issues were detected "
                    f"in the previous generation: {combined_reason}\n"
                    f"Regenerate the response addressing these issues. "
                    f"Do not repeat the same mistakes."
                ),
            }
        )

    return result


async def _create_log_entry(
    db: AsyncSession,
    user_id: str,
    rule_name: str,
    conversation_id: str,
    response_snippet: str,
    check_result: VerificationCheckResult,
    retries_used: int,
    approved: bool,
) -> VerificationLog:
    # A check that errored approved by default, so it has no violation reason. It
    # used to write a blank one, which read on the Logs page as a clean pass --
    # the note goes in the same column so a skipped rule is visible there.
    reason = check_result.combined_reason
    if check_result.errors:
        note = check_result.combined_error_note
        reason = f"{reason} {note}".strip() if reason else note

    log = VerificationLog(
        user_id=user_id,
        rule_name=rule_name,
        conversation_id=conversation_id,
        response_snippet=response_snippet[:500],
        violation_detected=check_result.has_violations,
        violation_reason=reason,
        severity=check_result.violations[0].severity if check_result.violations else "none",
        retries_used=retries_used,
        approved=approved,
    )
    db.add(log)
    await db.commit()
    return log


async def _load_verification_param_layer(db: AsyncSession, user_id: str) -> list[ParamDef]:
    """The user's verification-role parameter layer."""
    result = await db.execute(select(UserSettings).where(UserSettings.user_id == user_id))
    s = result.scalar_one_or_none()
    if s is None:
        return []
    return parse_params(s.verification_parameters_json, "user settings (verification)")


def _has_regex_rule(rules: list[VerificationRule]) -> bool:
    return any((getattr(r, "regex_pattern", "") or "").strip() for r in rules)


def _has_rule_endpoint(rules: list[VerificationRule]) -> bool:
    return any(getattr(r, "verification_endpoint_id", None) for r in rules)


async def load_verification_config(
    db: AsyncSession, user_id: str, tags: list | None = None, *,
    body_json: dict[str, Any] | None = None,
) -> tuple[list[VerificationRule], Endpoint | None, str, int]:
    """The rules this request checks with, the judge endpoint and model, the cap.

    Verification is on and rules are active, but not one of them can run --
    no regex, no endpoint -- is not the same as verification off, and with
    `body_json` the reply is told.
    """
    settings_result = await db.execute(
        select(UserSettings).where(UserSettings.user_id == user_id)
    )
    user_settings = settings_result.scalar_one_or_none()

    if not user_settings or not user_settings.verification_enabled:
        return [], None, "", 0

    rules_result = await db.execute(
        select(VerificationRule)
        .where(VerificationRule.user_id == user_id)
        .order_by(VerificationRule.execution_order, VerificationRule.created_at)
    )
    candidate_rules = list(rules_result.scalars().all())

    from app.services.tagging import should_activate_resource
    rules = [
        r for r in candidate_rules
        if should_activate_resource(r.tag, "verify", r.is_active, False, r.user_id, user_id, tags or [])
    ]

    if not rules:
        return [], None, "", 0

    endpoint = None
    if user_settings.verification_endpoint_id:
        ep_result = await db.execute(
            select(Endpoint).where(
                Endpoint.id == user_settings.verification_endpoint_id,
                Endpoint.user_id == user_id,
                Endpoint.enabled.is_(True),
            )
        )
        endpoint = ep_result.scalar_one_or_none()

    if endpoint is None and not _has_regex_rule(rules) and not _has_rule_endpoint(rules):
        if body_json is not None:
            from app.services.upstream import _note_did_not_run

            # Until 0.55.0 this read as verification off, and nothing said so.
            _note_did_not_run(
                body_json, "Verification",
                "the endpoint picked for it is missing or disabled"
                if user_settings.verification_endpoint_id
                else "it is on, but no endpoint is set for any of its rules",
                "No rule checked the reply.",
            )
        return [], None, "", 0

    max_retries = max(r.max_retries for r in rules)

    from app.services.admin import get_caps
    caps = await get_caps()
    max_retries = min(max_retries, caps["max_verification_retries"])

    return rules, endpoint, user_settings.verification_model, max_retries


async def is_verification_enabled(
    user_id: str, tags: list | None = None, *, body_json: dict[str, Any] | None = None
) -> bool:
    """Whether this request's reply is checked.

    With `body_json`, a verification that is on but cannot run on anything is
    said in the reply here. A streamed request that is not checked is never
    buffered and never reaches `run_verification_loop`, so this is its only
    chance to be told.
    """
    async with async_session() as db:
        rules, endpoint, _, _ = await load_verification_config(db, user_id, tags, body_json=body_json)
        return len(rules) > 0 and (
            endpoint is not None or _has_regex_rule(rules) or _has_rule_endpoint(rules)
        )


async def prepare_verification_run(
    db: AsyncSession,
    user_id: str,
    tags: list | None = None,
    *,
    body_json: dict[str, Any] | None = None,
) -> tuple[
    list[VerificationRule],
    Endpoint | None,
    str,
    int,
    list[ParamDef],
    dict[str, tuple[Endpoint, str]],
    dict[str, list[FailoverEndpoint]],
]:
    """Load active rules, judge endpoint/model, failover chains, and param layer."""
    from app.services.routing import _build_failover_chain, _endpoint_to_candidate

    rules, v_endpoint, v_model, max_retries = await load_verification_config(
        db, user_id, tags, body_json=body_json
    )
    user_verification_layer = await _load_verification_param_layer(db, user_id)

    rule_endpoints: dict[str, tuple[Endpoint, str]] = {}
    # A judge gets the same failover treatment as the driver: the configured
    # endpoint first, then the endpoint it links to as its failover. Built here
    # because `_build_failover_chain` needs the session, and every caller
    # closes it before any upstream call.
    rule_chains: dict[str, list[FailoverEndpoint]] = {}
    chain_cache: dict[str, list[FailoverEndpoint]] = {}
    for rule in rules:
        if rule.verification_endpoint_id:
            ep_result = await db.execute(
                select(Endpoint).where(
                    Endpoint.id == rule.verification_endpoint_id,
                    Endpoint.user_id == user_id,
                    Endpoint.enabled.is_(True),
                )
            )
            rule_ep = ep_result.scalar_one_or_none()
            if rule_ep:
                rule_endpoints[rule.id] = (rule_ep, rule.verification_model or v_model)
        elif rule.verification_model and rule.verification_model != v_model and v_endpoint is not None:
            rule_endpoints[rule.id] = (v_endpoint, rule.verification_model)

        judge_ep, judge_model = rule_endpoints.get(rule.id, (v_endpoint, v_model))
        if judge_ep is None:
            continue
        if judge_ep.id not in chain_cache:
            chain_cache[judge_ep.id] = await _build_failover_chain(db, judge_ep, user_id)
        # The chain's own candidates carry each endpoint's default model; the
        # judge model the user configured wins on the primary, and a fallback
        # keeps whatever model it was configured with.
        chain = list(chain_cache[judge_ep.id])
        if chain:
            chain[0] = _endpoint_to_candidate(judge_ep, judge_model)
        rule_chains[rule.id] = chain

    return (
        rules,
        v_endpoint,
        v_model,
        max_retries,
        user_verification_layer,
        rule_endpoints,
        rule_chains,
    )


async def run_verification_loop(
    response_data: dict[str, Any],
    body_json: dict[str, Any],
    method: str,
    url: str,
    headers: dict[str, str],
    timeout: httpx.Timeout,
    user_id: str,
    conversation_id: str = "",
    tags: list | None = None,
    path: str = "",
) -> tuple[dict[str, Any], VerificationLoopResult | None]:
    # Command override applies on every path that reaches the loop; the streaming
    # branch checks it earlier only to decide whether to buffer the request.
    if body_json.get("_gitv_command_overrides", {}).get("verify") is False:
        logger.info("Verification skipped by <VERIFY:off> command override")
        return response_data, None

    async with async_session() as db:
        (
            rules,
            v_endpoint,
            v_model,
            max_retries,
            user_verification_layer,
            rule_endpoints,
            rule_chains,
        ) = await prepare_verification_run(db, user_id, tags, body_json=body_json)

    forbidden_summary = response_data.pop("_gitv_forbidden_summary", "")

    if not rules and not forbidden_summary:
        return response_data, None

    if not v_endpoint and not rule_chains and not _has_regex_rule(rules):
        if forbidden_summary:
            response_data["_gitv_forbidden_summary"] = forbidden_summary
        return response_data, None

    strategy = rules[0].resubmission_strategy if rules else "add_instructions"

    check_history: list[VerificationCheckResult] = []
    logs: list[VerificationLog] = []
    retries = 0
    current_data = response_data
    current_content = _extract_content(current_data)

    from app.services.metrics import set_metrics_retry

    try:
        while True:
            # Rows recorded from here on belong to a retry cycle once one has
            # started: the re-judge and the regeneration are real cost, but they
            # must not inflate the first-pass stats of the objects that built the
            # original prompt.
            set_metrics_retry(body_json, retries > 0)

            check_result = await check_response(
                current_content, rules, v_endpoint, v_model,
                forbidden_context=forbidden_summary,
                rule_endpoints=rule_endpoints if rule_endpoints else None,
                rule_chains=rule_chains if rule_chains else None,
                user_param_layer=user_verification_layer,
                body_json=body_json,
            )
            check_history.append(check_result)

            if check_result.errors:
                logger.warning(
                    "Verification: %d of %d rule(s) did not run -- %s",
                    len(check_result.errors), len(check_result.judgments),
                    check_result.combined_error_note,
                )

            logger.info(
                "Verification check %d: approved=%s, violations=%d",
                retries + 1,
                check_result.approved,
                len(check_result.violations),
            )

            if check_result.approved:
                async with async_session() as db:
                    log = await _create_log_entry(
                        db, user_id, rules[0].name, conversation_id,
                        current_content, check_result, retries, approved=True,
                    )
                    logs.append(log)
                break

            if retries >= max_retries:
                async with async_session() as db:
                    log = await _create_log_entry(
                        db, user_id, rules[0].name, conversation_id,
                        current_content, check_result, retries, approved=False,
                    )
                    logs.append(log)
                logger.warning(
                    "Verification: max retries (%d) exceeded, returning unapproved response",
                    max_retries,
                )
                break

            async with async_session() as db:
                log = await _create_log_entry(
                    db, user_id, rules[0].name, conversation_id,
                    current_content, check_result, retries, approved=False,
                )
                logs.append(log)

            retry_body = _apply_resubmission_strategy(
                body_json, check_result.violations, strategy,
                current_content=current_content,
            )
            retry_body["stream"] = False
            retry_body_bytes = json.dumps(retry_body).encode()

            logger.info("Verification: retrying request (attempt %d)", retries + 1)
            # The regeneration is retry-cycle output from this point on, even on
            # the first cycle (the loop-top flag only sees it one iteration later).
            set_metrics_retry(body_json, True)
            # The retry re-sends the user's own request, so it takes the driver's
            # transport and the driver's failover chain -- including LiteLLM when the
            # endpoint has a provider. Sending it raw here was the same gap the judge
            # had, one layer up.
            from app.services.debug_metrics import PURPOSE_MAIN, record_llm_call
            from app.services.proxy import _do_forward, _forward_with_failover

            driver_chain = body_json.get("_gitv_failover_chain") or []
            try:
                if driver_chain and path:
                    retry_data, retry_status = await _forward_with_failover(
                        body_json, driver_chain, method, path, headers, timeout, retry_body_bytes,
                        section="the verification retry",
                    )
                else:
                    retry_started = time.monotonic()
                    retry_data, retry_status = await _do_forward(
                        method, url, headers, retry_body_bytes, timeout,
                        provider=body_json.get("_gitv_provider", ""),
                        base_url=body_json.get("_gitv_base_url", ""),
                        api_key=body_json.get("_gitv_api_key", ""),
                        configured=body_json.get("_gitv_llm_params"),
                    )
                    # The failover branch records through _record_call; this raw
                    # branch was the one unrecorded retry path left.
                    record_llm_call(
                        body_json,
                        purpose=PURPOSE_MAIN,
                        latency_ms=(time.monotonic() - retry_started) * 1000.0,
                        status_code=retry_status,
                        response_data=retry_data,
                        messages=retry_body.get("messages"),
                        endpoint_id=body_json.get("_gitv_endpoint_id", ""),
                        provider=body_json.get("_gitv_provider", ""),
                        model_requested=body_json.get("model", ""),
                    )
            except Exception:
                logger.exception("Verification retry request failed")
                break

            # A failed retry keeps the last good response, exactly as before -- the
            # error body must never become what the user is handed.
            if retry_status != 200:
                logger.warning("Verification retry returned status %d", retry_status)
                break

            current_data = retry_data
            current_content = _extract_content(current_data)

            # A retry is a fresh generation, not a re-judgement of the old one:
            # re-scan it, or a retry that swaps one forbidden phrase for another
            # passes against the first response's stale findings (and a clean
            # retry keeps being judged against findings it already fixed).
            # scan_response is a no-op when the user's forbidden-words check is
            # disabled; the command override is honoured here exactly as it was
            # for the original scan.
            if body_json.get("_gitv_command_overrides", {}).get("forbidden") is not False:
                try:
                    from app.services.forbidden_words import scan_response

                    rescan = await scan_response(current_content, user_id)
                    forbidden_summary = rescan.summary if rescan.has_matches else ""
                except Exception:
                    logger.exception("Forbidden words re-scan on retry failed")

            retries += 1
    finally:
        set_metrics_retry(body_json, False)

    loop_result = VerificationLoopResult(
        approved=check_history[-1].approved if check_history else True,
        final_content=current_content,
        final_response_data=current_data,
        retries_used=retries,
        check_history=check_history,
        logs=logs,
    )

    return current_data, loop_result


def _extract_content(response_data: dict[str, Any]) -> str:
    from app.services.upstream import extract_response_text
    return extract_response_text(response_data)
