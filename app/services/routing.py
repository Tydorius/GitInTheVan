import logging
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import and_, inspect, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.api_key import ApiKey
from app.models.endpoint import Endpoint, EndpointModel
from app.models.user import User
from app.models.user_settings import UserSettings
from app.services.auth import hash_api_key
from app.services.llm_params import ParamDef, parse_params

logger = logging.getLogger(__name__)


@dataclass
class FailoverEndpoint:
    """A single candidate in a failover chain. Each candidate is fully
    self-contained — different endpoints may carry different models, API keys,
    providers, or bypass methods (e.g. a free OpenRouter key failing over to a
    paid endpoint with a different model)."""

    base_url: str
    api_key: str = ""
    api_base_path: str = ""
    bypass_method: str = "none"
    provider: str = ""
    model: str = ""
    endpoint_id: str = ""
    endpoint_name: str = ""
    priority: int = 1
    # Parameter layers, read here while the session is open. Candidates are
    # allowed to differ in model and provider, so they are allowed to differ in
    # parameters too, and failing over must re-apply the new candidate's set
    # rather than the first one's.
    #
    # The model layer is a map rather than a resolved list because the model
    # actually sent is not always `self.model` -- the model the request named
    # is sent when it names one, and that is only known at apply time.
    parameters: list[ParamDef] = field(default_factory=list)
    model_parameters: dict[str, list[ParamDef]] = field(default_factory=dict)
    # The context window (tokens) the injection budget is sized against: the
    # endpoint's own, and each curated model's where it carries one. 0 = none.
    # A map for the same reason as `model_parameters`: what decides is the model
    # actually sent, which is only known when the budget is computed.
    context_window: int = 0
    model_context_windows: dict[str, int] = field(default_factory=dict)
    # What a failed call does on this endpoint. `retry_with_default_model`
    # tries it once more with `default_model`. `failover_endpoint_id` names the
    # endpoint that takes over, sent with `failover_model` when it names one;
    # the chain is already in link order, so `attempts_for` reads the model off
    # the endpoint that hands over.
    retry_with_default_model: bool = True
    failover_endpoint_id: str = ""
    failover_model: str = ""
    # The endpoint's Default Model, whatever `model` a caller passed: a judge
    # call overrides `model` with its own, and its Default Model retry still
    # means this one.
    default_model: str = ""

    def params_for_model(self, model: str) -> list[ParamDef]:
        """The curated model entry's parameters, or none if it is not listed.

        Model names are free text everywhere, so an unlisted model is normal
        rather than an error -- it simply contributes no layer."""
        return self.model_parameters.get(model or "", [])

    def window_for_model(self, model: str) -> int:
        """The curated model entry's context window, or 0 if it is not listed or carries none."""
        return self.model_context_windows.get(model or "", 0)


def requested_model(body_json: dict[str, Any]) -> str:
    """The model a request named, or "" when it named none.

    Read from the key the proxy sets when the request arrives, before any
    Default Model can fill the body in. A body without that key -- one built
    by a test, or by a caller that never went through the proxy -- is read as
    naming its own model.
    """
    named = body_json.get("_gitv_client_model")
    return named if named is not None else body_json.get("model") or ""


# Why an attempt with no model is not made. `attempts_for` leaves the model
# blank when nothing named one and the endpoint has no Default Model. A call
# GitInTheVan makes itself then takes the model the player's request named
# (`side_call_model`); with none there either, it is not sent. Such an attempt
# used to go out as `gpt-4`, a model nobody chose -- failing on z.ai with a
# note naming gpt-4, or answering on OpenAI at gpt-4's price.
NO_MODEL_REASON = (
    "no model was named for it, the request named none, and the endpoint has no Default Model"
)


def side_call_model(attempt_model: str, body_json: dict[str, Any] | None) -> str:
    """The model a call GitInTheVan makes itself sends: the attempt's, else the
    one the player's request named, else "" (and the attempt is not made)."""
    return attempt_model or (requested_model(body_json) if body_json else "")


@dataclass
class Attempt:
    """One try on one endpoint with one model, as `attempts_for` orders them."""

    candidate: FailoverEndpoint
    model: str
    # True when this try is the endpoint's Default Model standing in for a
    # model that failed, which the player is told about.
    default_retry: bool = False


def attempts_for(chain: list[FailoverEndpoint], named: str = "") -> list[Attempt]:
    """Every attempt a failed call on `chain` may make, in order.

    On each endpoint: the model the endpoint handing over to it specified,
    else the model the call named (`named`), else the endpoint's own Default
    Model. The Default Model follows once more when the endpoint asks for it
    and it is not the model just tried -- `retry_with_default_model`, the
    endpoint's own "on failure" setting. The endpoint linked as its failover
    comes next. `chain` is in link order with each endpoint once, as
    `_build_failover_chain` leaves it, or as `with_failover_links` leaves
    several starts, where one start follows another without a link between
    them. Every call walks this list: the main
    reply, the verification retry and the tool rounds through
    `forward_llm_chain`; the summarizers, a lexicon compile, a map stage's
    check and the Assistant through `side_call`; the judge, a map stage's
    generation and a Passenger call through walks of their own.
    """
    attempts: list[Attempt] = []
    for idx, candidate in enumerate(chain):
        # Only an endpoint that links to this one hands its model over. A chain
        # built from several starts (a map stage or a Passenger call picking by
        # tag) puts the next start after an endpoint whose link resolved to
        # nothing -- a disabled failover -- and that link's model is not this
        # endpoint's to send.
        previous = chain[idx - 1] if idx > 0 else None
        handed_over = (
            previous.failover_model
            if previous is not None and previous.failover_endpoint_id
            and previous.failover_endpoint_id == candidate.endpoint_id
            else ""
        )
        first = handed_over or named or candidate.model
        attempts.append(Attempt(candidate, first))
        if candidate.retry_with_default_model and candidate.default_model and candidate.default_model != first:
            attempts.append(Attempt(candidate, candidate.default_model, default_retry=True))
    return attempts


@dataclass
class RoutingResult:
    """Routing resolution for a single request. The scalar fields (base_url,
    api_key, etc.) hold the first candidate's values for backward compatibility;
    `failover_chain` holds the full ordered list (including the first candidate)
    for the proxy failover loop. A single-endpoint setup produces a chain of
    length 1 — byte-identical behavior to pre-failover routing."""

    base_url: str = ""
    api_key: str = ""
    model: str = ""
    user_id: str = ""
    api_base_path: str = ""
    bypass_method: str = "none"
    provider: str = ""
    endpoint_id: str = ""
    failover_chain: list[FailoverEndpoint] = field(default_factory=list)


def _routing_result_from_primary(
    primary: Endpoint,
    user_id: str,
    chain: list[FailoverEndpoint],
    model: str = "",
) -> RoutingResult:
    """Build a RoutingResult from the primary endpoint plus a pre-built chain.
    The scalar fields mirror `primary` so existing callers that read them
    directly are unaffected."""
    return RoutingResult(
        base_url=primary.base_url,
        api_key=primary.api_key,
        model=model,
        user_id=user_id,
        api_base_path=primary.api_base_path or "",
        bypass_method=primary.bypass_method or "none",
        provider=primary.provider or "",
        endpoint_id=primary.id,
        failover_chain=chain,
    )


async def with_failover_links(
    db: AsyncSession, endpoints: list[Endpoint], user_id: str
) -> list[Endpoint]:
    """`endpoints` in their order, each followed by the endpoint it links to as
    its failover, and so on, with every endpoint once.

    Nothing moves between endpoints unless the user linked them: one set up
    for writing must not answer for one set up for judging. A link to another
    user's endpoint, a disabled one or a deleted one resolves to nothing, and
    that link ends there."""
    ordered: list[Endpoint] = []
    seen: set[str] = set()
    for start in endpoints:
        current: Endpoint | None = start
        while current is not None and current.id not in seen:
            link = current.failover_endpoint_id or ""
            ordered.append(current)
            seen.add(current.id)
            current = None
            if link and link not in seen:
                result = await db.execute(
                    select(Endpoint).where(
                        Endpoint.id == link,
                        Endpoint.user_id == user_id,
                        Endpoint.enabled.is_(True),
                    )
                )
                current = result.scalar_one_or_none()
    return ordered


async def _build_failover_chain(
    db: AsyncSession, primary: Endpoint, user_id: str
) -> list[FailoverEndpoint]:
    """Build the ordered chain for a primary endpoint.

    The primary first, then each endpoint its failover link names. The DB
    session is used only here -- callers close it before any upstream call."""
    return [_endpoint_to_candidate(ep) for ep in await with_failover_links(db, [primary], user_id)]


def endpoint_parameters(ep: Endpoint) -> list[ParamDef]:
    """The endpoint's own parameter layer."""
    return parse_params(ep.parameters_json, f"endpoint '{ep.name}'")


def _curated_models(ep: Endpoint, what: str) -> list[EndpointModel]:
    """The endpoint's curated models, or none when the list cannot be read.

    `Endpoint.models` is `lazy="selectin"`, so any endpoint that came out of a
    query has it populated. An endpoint that was constructed in Python and
    detached does not, and touching the collection there would raise. This runs
    on the proxy hot path, so it degrades to "nothing per-model" with a warning
    rather than turning every request into a 500.
    """
    try:
        if "models" in inspect(ep).unloaded:
            logger.warning("Endpoint '%s' has an unloaded model list; %s skipped", ep.name, what)
            return []
        return list(ep.models)
    except Exception:
        logger.warning("Could not read the models of endpoint '%s'; %s skipped", ep.name, what, exc_info=True)
        return []


def model_parameter_map(ep: Endpoint) -> dict[str, list[ParamDef]]:
    """Every curated model's parameter layer, keyed by model name."""
    return {m.name: parse_params(m.parameters_json, f"model '{m.name}'") for m in _curated_models(ep, "per-model parameters")}


def model_context_windows(ep: Endpoint) -> dict[str, int]:
    """Every curated model that carries a context window, keyed by model name.

    Matched by exact name, like the parameters."""
    return {m.name: m.context_window for m in _curated_models(ep, "per-model context windows") if m.context_window}


def _endpoint_to_candidate(ep: Endpoint, model: str = "") -> FailoverEndpoint:
    return FailoverEndpoint(
        base_url=ep.base_url,
        api_key=ep.api_key,
        api_base_path=ep.api_base_path or "",
        bypass_method=ep.bypass_method or "none",
        provider=ep.provider or "",
        model=model or ep.default_model or "",
        endpoint_id=ep.id,
        endpoint_name=ep.name,
        priority=ep.priority,
        parameters=endpoint_parameters(ep),
        model_parameters=model_parameter_map(ep),
        context_window=ep.context_window or 0,
        model_context_windows=model_context_windows(ep),
        retry_with_default_model=bool(ep.retry_with_default_model),
        failover_endpoint_id=ep.failover_endpoint_id or "",
        failover_model=ep.failover_model or "",
        default_model=ep.default_model or "",
    )


async def resolve_routing(bearer_token: str, db: AsyncSession) -> RoutingResult | None:
    key_hash = hash_api_key(bearer_token)

    api_key_row = await db.execute(
        select(ApiKey).where(ApiKey.key_hash == key_hash, ApiKey.is_active.is_(True))
    )
    api_key = api_key_row.scalar_one_or_none()

    if api_key is not None:
        user_result = await db.execute(select(User).where(User.id == api_key.user_id))
        user = user_result.scalar_one_or_none()
        if user is None or user.is_disabled:
            logger.warning("Routing blocked: api key %s...%s user invalid or disabled", key_hash[:8], key_hash[-4:])
            return None

        api_key.last_used_at = datetime.now(UTC)

        endpoint: Endpoint | None = None
        if api_key.endpoint_id:
            ep_result = await db.execute(
                select(Endpoint).where(
                    Endpoint.id == api_key.endpoint_id,
                    Endpoint.user_id == user.id,
                    Endpoint.enabled.is_(True),
                )
            )
            endpoint = ep_result.scalar_one_or_none()

        if endpoint is None:
            endpoint = await _resolve_user_default_endpoint(db, user.id)

        if endpoint is None:
            logger.warning("Routing failed: no enabled endpoint for user %s", user.username)
            return None

        chain = await _build_failover_chain(db, endpoint, user.id)

        logger.info(
            "Routing resolved via api_keys table: user=%s endpoint=%s (%s) chain=%d",
            user.username, endpoint.name, endpoint.base_url, len(chain),
        )
        return _routing_result_from_primary(endpoint, user.id, chain)

    result = await db.execute(select(User).where(User.gitv_api_key == key_hash))
    user = result.scalar_one_or_none()
    if user is None:
        logger.warning("Routing failed: no user for API key hash %s...%s", key_hash[:8], key_hash[-4:])
        return None

    if user.is_disabled:
        logger.warning("Routing blocked: user %s is disabled", user.username)
        return None

    settings_result = await db.execute(select(UserSettings).where(UserSettings.user_id == user.id))
    user_settings = settings_result.scalar_one_or_none()

    endpoint = None
    default_model: str | None = None

    if user_settings and user_settings.default_endpoint_id:
        ep_result = await db.execute(
            select(Endpoint).where(
                Endpoint.id == user_settings.default_endpoint_id,
                Endpoint.user_id == user.id,
                Endpoint.enabled.is_(True),
            )
        )
        endpoint = ep_result.scalar_one_or_none()
        # A Default Model fills a request in when it names none; the forward
        # path sends what the request named otherwise.
        default_model = (endpoint.default_model if endpoint else None) or None

    if endpoint is None:
        endpoint = await _resolve_default_endpoint(db, user.id)

    if endpoint is None:
        logger.warning("Routing failed: no enabled endpoint for user %s", user.username)
        return None

    chain = await _build_failover_chain(db, endpoint, user.id)
    effective_model = default_model or ""

    logger.info(
        "Routing resolved: user=%s endpoint=%s (%s) chain=%d",
        user.username,
        endpoint.name,
        endpoint.base_url,
        len(chain),
    )

    return _routing_result_from_primary(endpoint, user.id, chain, model=effective_model)


async def resolve_routing_for_user(user_id: str, db: AsyncSession) -> RoutingResult | None:
    """Resolve routing from a user id rather than a bearer token.

    Replay has an authenticated session, not a proxy API key, and API keys are
    stored as unsalted SHA-256 -- there is no plaintext to forge a client
    request with, and inventing one would be the wrong shape anyway. Resolves
    the user's default endpoint exactly as an API key with no endpoint binding
    would.
    """
    endpoint = await _resolve_user_default_endpoint(db, user_id)
    if endpoint is None:
        logger.warning("Routing failed: no enabled endpoint for user %s", user_id[:8])
        return None

    chain = await _build_failover_chain(db, endpoint, user_id)
    return _routing_result_from_primary(endpoint, user_id, chain)


async def resolve_endpoints_by_tag(
    db: AsyncSession, user_id: str, tag: str
) -> list[Endpoint]:
    """Resolve all enabled endpoints matching a role tag, ordered by priority.

    Matches both preset role_tag values and custom tags (role_tag == 'custom'
    with custom_tag == tag). Used by the map pipeline and Passenger for
    tag-based resolution. The session is closed by the caller before any
    upstream call."""
    clean_tag = (tag or "").strip()
    if not clean_tag:
        return []
    result = await db.execute(
        select(Endpoint)
        .where(
            Endpoint.user_id == user_id,
            Endpoint.enabled.is_(True),
            or_(
                Endpoint.role_tag == clean_tag,
                and_(Endpoint.role_tag == "custom", Endpoint.custom_tag == clean_tag),
            ),
        )
        .order_by(Endpoint.priority, Endpoint.created_at)
    )
    return list(result.scalars().all())


async def _resolve_user_default_endpoint(db: AsyncSession, user_id: str) -> Endpoint | None:
    """Resolve user_settings.default_endpoint_id if set and enabled, else priority fallback."""
    settings_result = await db.execute(select(UserSettings).where(UserSettings.user_id == user_id))
    user_settings = settings_result.scalar_one_or_none()
    if user_settings and user_settings.default_endpoint_id:
        ep_result = await db.execute(
            select(Endpoint).where(
                Endpoint.id == user_settings.default_endpoint_id,
                Endpoint.user_id == user_id,
                Endpoint.enabled.is_(True),
            )
        )
        endpoint = ep_result.scalar_one_or_none()
        if endpoint is not None:
            return endpoint
    return await _resolve_default_endpoint(db, user_id)


async def _resolve_default_endpoint(db: AsyncSession, user_id: str) -> Endpoint | None:
    ep_result = await db.execute(
        select(Endpoint)
        .where(Endpoint.user_id == user_id, Endpoint.enabled.is_(True))
        .order_by(Endpoint.priority, Endpoint.created_at)
        .limit(1)
    )
    return ep_result.scalar_one_or_none()
