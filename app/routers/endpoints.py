import logging
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.database import get_db
from app.dependencies import get_current_user
from app.models.endpoint import Endpoint, EndpointModel
from app.models.user import User
from app.routers._helpers import assert_owned_endpoint_id
from app.services.llm_params import ParameterDef, params_from_api, params_to_api

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/endpoints", tags=["endpoints"])

# A context window of 0 means "not set". The ceiling only catches typos: the
# largest model window is a few million tokens.
MAX_CONTEXT_WINDOW = 100_000_000


def _in_context_window_range(v: int) -> int:
    if v < 0 or v > MAX_CONTEXT_WINDOW:
        raise ValueError(f"Context window must be between 0 and {MAX_CONTEXT_WINDOW:,} tokens")
    return v


def _in_model_name_length(v: str) -> str:
    v = (v or "").strip()
    if len(v) > 128:
        raise ValueError("Model name exceeds 128 characters")
    return v


async def _failover_link(
    db: AsyncSession, user_id: str, endpoint_id: str | None, own_id: str = ""
) -> str | None:
    """The failover link as it is stored: None when blank, else one of the
    user's own endpoints. An endpoint cannot be its own failover."""
    if not endpoint_id:
        return None
    if own_id and endpoint_id == own_id:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="An endpoint cannot be its own failover",
        )
    return await assert_owned_endpoint_id(db, endpoint_id, user_id)


class EndpointModelInput(BaseModel):
    name: str
    description: str = ""
    parameters: list[ParameterDef] = Field(default_factory=list)
    context_window: int = 0

    @field_validator("name")
    @classmethod
    def check_name(cls, v: str) -> str:
        v = (v or "").strip()
        if not v:
            raise ValueError("Model name is required")
        if len(v) > 128:
            raise ValueError("Model name exceeds 128 characters")
        return v

    @field_validator("description")
    @classmethod
    def check_description(cls, v: str) -> str:
        v = (v or "").strip()
        if len(v) > 512:
            raise ValueError("Model description exceeds 512 characters")
        return v

    @field_validator("context_window")
    @classmethod
    def check_context_window(cls, v: int) -> int:
        return _in_context_window_range(v)


class EndpointModelResponse(BaseModel):
    id: str
    name: str
    description: str
    parameters: list[ParameterDef]
    context_window: int


class EndpointCreate(BaseModel):
    name: str
    base_url: str
    api_key: str = ""
    api_base_path: str = ""
    provider: str = ""
    default_model: str = ""
    bypass_method: str = "none"
    enabled: bool = True
    role_tag: str = "default"
    priority: int = 1
    custom_tag: str = ""
    parameters: list[ParameterDef] = Field(default_factory=list)
    models: list[EndpointModelInput] = Field(default_factory=list)
    context_window: int = 0
    retry_with_default_model: bool = True
    failover_endpoint_id: str | None = None
    failover_model: str = ""

    @field_validator("base_url")
    @classmethod
    def strip_trailing_slash(cls, v: str) -> str:
        return v.rstrip("/") if v else v

    @field_validator("context_window")
    @classmethod
    def check_context_window(cls, v: int) -> int:
        return _in_context_window_range(v)

    @field_validator("failover_model")
    @classmethod
    def check_failover_model(cls, v: str) -> str:
        return _in_model_name_length(v)


class EndpointUpdate(BaseModel):
    name: str | None = None
    base_url: str | None = None
    api_key: str | None = None
    api_base_path: str | None = None
    provider: str | None = None
    default_model: str | None = None
    bypass_method: str | None = None
    enabled: bool | None = None
    role_tag: str | None = None
    priority: int | None = None
    custom_tag: str | None = None
    parameters: list[ParameterDef] | None = None
    models: list[EndpointModelInput] | None = None
    context_window: int | None = None
    retry_with_default_model: bool | None = None
    failover_endpoint_id: str | None = None
    failover_model: str | None = None

    @field_validator("base_url")
    @classmethod
    def strip_trailing_slash(cls, v: str | None) -> str | None:
        return v.rstrip("/") if v else v

    @field_validator("context_window")
    @classmethod
    def check_context_window(cls, v: int | None) -> int | None:
        return None if v is None else _in_context_window_range(v)

    @field_validator("failover_model")
    @classmethod
    def check_failover_model(cls, v: str | None) -> str | None:
        return None if v is None else _in_model_name_length(v)


class EndpointResponse(BaseModel):
    id: str
    name: str
    base_url: str
    # The provider key itself is never in this response — it is handed back only
    # by POST /{id}/reveal, which audits every call.
    api_key_set: bool
    api_base_path: str
    provider: str
    default_model: str
    bypass_method: str
    enabled: bool
    role_tag: str
    priority: int
    custom_tag: str
    parameters: list[ParameterDef]
    context_window: int
    models: list[EndpointModelResponse]
    retry_with_default_model: bool
    failover_endpoint_id: str | None
    failover_model: str


class EndpointListResponse(BaseModel):
    endpoints: list[EndpointResponse]


def _endpoint_to_response(e: Endpoint) -> EndpointResponse:
    return EndpointResponse(
        id=e.id,
        name=e.name,
        base_url=e.base_url,
        api_key_set=bool(e.api_key),
        api_base_path=e.api_base_path,
        provider=e.provider,
        default_model=e.default_model,
        bypass_method=e.bypass_method,
        enabled=e.enabled,
        role_tag=e.role_tag,
        priority=e.priority,
        custom_tag=e.custom_tag,
        parameters=params_to_api(e.parameters_json),
        context_window=e.context_window or 0,
        retry_with_default_model=bool(e.retry_with_default_model),
        failover_endpoint_id=e.failover_endpoint_id,
        failover_model=e.failover_model or "",
        models=[
            EndpointModelResponse(
                id=m.id,
                name=m.name,
                description=m.description,
                parameters=params_to_api(m.parameters_json),
                context_window=m.context_window or 0,
            )
            for m in e.models
        ],
    )


def _build_models(endpoint_id: str, models: list[EndpointModelInput]) -> list[EndpointModel]:
    """Build the rows for an endpoint's model list.

    Models are edited as part of the endpoint form, so they arrive as a complete
    list and are written wholesale rather than through their own CRUD routes --
    the same shape maps use for stages. Rows are built and added directly rather
    than through the relationship, because assigning to a collection that has
    not been loaded triggers IO in a context that cannot perform it.
    """
    seen: set[str] = set()
    rows: list[EndpointModel] = []
    for i, m in enumerate(models):
        if m.name in seen:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=f"Duplicate model name '{m.name}' on this endpoint",
            )
        seen.add(m.name)
        rows.append(
            EndpointModel(
                endpoint_id=endpoint_id,
                name=m.name,
                description=m.description,
                sort_order=i,
                parameters_json=params_from_api(m.parameters, f"model '{m.name}' parameters"),
                context_window=m.context_window,
            )
        )
    return rows


@router.get("")
async def list_endpoints(
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    result = await db.execute(
        select(Endpoint)
        .where(Endpoint.user_id == current_user.id)
        .options(selectinload(Endpoint.models))
        .order_by(Endpoint.created_at)
    )
    endpoints = result.scalars().all()
    return EndpointListResponse(endpoints=[_endpoint_to_response(e) for e in endpoints])


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_endpoint(
    req: EndpointCreate,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    failover_id = await _failover_link(db, current_user.id, req.failover_endpoint_id)
    endpoint = Endpoint(
        user_id=current_user.id,
        name=req.name,
        base_url=req.base_url,
        api_key=req.api_key,
        api_base_path=req.api_base_path,
        provider=req.provider,
        default_model=req.default_model,
        bypass_method=req.bypass_method,
        enabled=req.enabled,
        role_tag=req.role_tag,
        priority=req.priority,
        custom_tag=req.custom_tag,
        parameters_json=params_from_api(req.parameters, "endpoint parameters"),
        context_window=req.context_window,
        retry_with_default_model=req.retry_with_default_model,
        failover_endpoint_id=failover_id,
        failover_model=req.failover_model,
    )
    db.add(endpoint)
    await db.flush()
    for row in _build_models(endpoint.id, req.models):
        db.add(row)
    await db.commit()

    # owner-scope: the row this route has just written, for the caller
    result = await db.execute(
        select(Endpoint).where(Endpoint.id == endpoint.id).options(selectinload(Endpoint.models))
    )
    logger.info("Endpoint created: %s for user: %s", endpoint.name, current_user.username)
    return _endpoint_to_response(result.scalar_one())


@router.put("/{endpoint_id}")
async def update_endpoint(
    endpoint_id: str,
    req: EndpointUpdate,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    result = await db.execute(
        select(Endpoint)
        .where(Endpoint.id == endpoint_id, Endpoint.user_id == current_user.id)
        .options(selectinload(Endpoint.models))
    )
    endpoint = result.scalar_one_or_none()
    if endpoint is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Endpoint not found")

    if req.name is not None:
        endpoint.name = req.name
    if req.base_url is not None:
        endpoint.base_url = req.base_url
    if req.api_key is not None:
        endpoint.api_key = req.api_key
    if req.api_base_path is not None:
        endpoint.api_base_path = req.api_base_path
    if req.provider is not None:
        endpoint.provider = req.provider
    if req.default_model is not None:
        endpoint.default_model = req.default_model
    if req.bypass_method is not None:
        endpoint.bypass_method = req.bypass_method
    if req.enabled is not None:
        endpoint.enabled = req.enabled
    if req.role_tag is not None:
        endpoint.role_tag = req.role_tag
    if req.priority is not None:
        endpoint.priority = req.priority
    if req.custom_tag is not None:
        endpoint.custom_tag = req.custom_tag
    if req.parameters is not None:
        endpoint.parameters_json = params_from_api(req.parameters, "endpoint parameters")
    if req.context_window is not None:
        endpoint.context_window = req.context_window
    if req.retry_with_default_model is not None:
        endpoint.retry_with_default_model = req.retry_with_default_model
    # An omitted or null link leaves the stored one alone; an empty string clears it.
    if req.failover_endpoint_id is not None:
        endpoint.failover_endpoint_id = await _failover_link(
            db, current_user.id, req.failover_endpoint_id, own_id=endpoint.id
        )
    if req.failover_model is not None:
        endpoint.failover_model = req.failover_model
    if req.models is not None:
        # Assign through the relationship rather than deleting the rows
        # individually: the collection is eagerly loaded here, and a row that is
        # still a member of a loaded collection gets re-persisted by the unit of
        # work even after db.delete(). delete-orphan removes the dropped ones.
        endpoint.models = _build_models(endpoint.id, req.models)

    await db.commit()

    # owner-scope: the row this route has just written, for the caller
    result = await db.execute(
        select(Endpoint).where(Endpoint.id == endpoint.id).options(selectinload(Endpoint.models))
    )
    return _endpoint_to_response(result.scalar_one())


def _copy_name(name: str, max_len: int = 128) -> str:
    suffix = " (Copy)"
    limit = max_len - len(suffix)
    return f"{name[:limit]}{suffix}" if len(name) > limit else f"{name}{suffix}"


@router.delete("/{endpoint_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_endpoint(
    endpoint_id: str,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    result = await db.execute(
        select(Endpoint).where(Endpoint.id == endpoint_id, Endpoint.user_id == current_user.id)
    )
    endpoint = result.scalar_one_or_none()
    if endpoint is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Endpoint not found")

    await db.delete(endpoint)
    await db.commit()


@router.post("/{endpoint_id}/duplicate", response_model=EndpointResponse, status_code=status.HTTP_201_CREATED)
async def duplicate_endpoint(
    endpoint_id: str,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    result = await db.execute(
        select(Endpoint)
        .where(Endpoint.id == endpoint_id, Endpoint.user_id == current_user.id)
        .options(selectinload(Endpoint.models))
    )
    source = result.scalar_one_or_none()
    if source is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Endpoint not found")

    copy = Endpoint(
        user_id=current_user.id,
        name=_copy_name(source.name, 128),
        base_url=source.base_url,
        api_key=source.api_key,
        api_base_path=source.api_base_path,
        provider=source.provider,
        default_model=source.default_model,
        bypass_method=source.bypass_method,
        enabled=source.enabled,
        role_tag=source.role_tag,
        priority=source.priority,
        custom_tag=source.custom_tag,
        parameters_json=source.parameters_json,
        context_window=source.context_window,
        retry_with_default_model=source.retry_with_default_model,
        failover_endpoint_id=source.failover_endpoint_id,
        failover_model=source.failover_model,
    )
    db.add(copy)
    await db.flush()
    for m in source.models:
        db.add(
            EndpointModel(
                endpoint_id=copy.id,
                name=m.name,
                description=m.description,
                sort_order=m.sort_order,
                parameters_json=m.parameters_json,
                context_window=m.context_window,
            )
        )
    await db.commit()

    # owner-scope: the copy this route has just written, for the caller
    refreshed = await db.execute(
        select(Endpoint).where(Endpoint.id == copy.id).options(selectinload(Endpoint.models))
    )
    logger.info("Endpoint duplicated: %s -> %s for user: %s", source.name, copy.name, current_user.username)
    return _endpoint_to_response(refreshed.scalar_one())


class ApiKeyRevealResponse(BaseModel):
    api_key: str


@router.post("/{endpoint_id}/reveal", response_model=ApiKeyRevealResponse)
async def reveal_endpoint_api_key(
    endpoint_id: str,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    """The one place a stored provider key is handed back to the client.

    The list and single-object responses carry only ``api_key_set``; a key that
    is never in a list response cannot be screenshotted out of one. Every
    reveal is audited, which is also why this is a POST: it is an action with a
    side effect, not a fetch of a representation.
    """
    from app.services.audit import log_action

    result = await db.execute(
        select(Endpoint).where(Endpoint.id == endpoint_id, Endpoint.user_id == current_user.id)
    )
    endpoint = result.scalar_one_or_none()
    if endpoint is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Endpoint not found")

    await log_action(
        db, current_user.id, "endpoint_key_reveal", "endpoint", endpoint_id, endpoint.name
    )
    await db.commit()
    return ApiKeyRevealResponse(api_key=endpoint.api_key)


class ModelListResponse(BaseModel):
    models: list[str]


@router.get("/{endpoint_id}/models", response_model=ModelListResponse)
async def list_endpoint_models(
    endpoint_id: str,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    """Live-probe the provider for available models.

    This stays a probe. It is what the Endpoints UI offers as candidates when
    the user builds their curated list; it is not the curated list itself, which
    lives in `endpoint_models`.
    """
    result = await db.execute(
        select(Endpoint)
        .where(Endpoint.id == endpoint_id, Endpoint.user_id == current_user.id)
        .options(selectinload(Endpoint.models))
    )
    endpoint = result.scalar_one_or_none()
    if endpoint is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Endpoint not found")

    models: list[str] = []

    # GitInTheVan's own provider names for "an OpenAI-style server at this URL"
    # mean nothing to LiteLLM (`'openai_compatible' is not a valid LlmProviders`),
    # so they go straight to the server's own /v1/models. Any other provider asks
    # LiteLLM first, and falls back to the same probe when LiteLLM has nothing:
    # a provider name LiteLLM does not know must not empty the list.
    if endpoint.provider and endpoint.provider not in _DIRECT_PROBE_PROVIDERS:
        try:
            models = await _list_models_litellm(endpoint.provider, endpoint.api_key, endpoint.base_url)
        except Exception as exc:
            logger.warning("Model list via litellm failed: %s", exc)
    if not models:
        models = await _list_models_direct(endpoint)

    # Fall back to what the user has already named rather than returning nothing
    # when the probe fails -- an endpoint behind a firewall still has a usable
    # model list.
    if not models:
        models = [m.name for m in endpoint.models]
    if not models and endpoint.default_model:
        models = [endpoint.default_model]

    return ModelListResponse(models=sorted(set(models)))


_DIRECT_PROBE_PROVIDERS = frozenset({"openai_compatible", "custom_openai"})


async def _list_models_direct(endpoint: Endpoint) -> list[str]:
    """Ask the endpoint's own server for its models at `<root>/models`.

    The root is `upstream_root`'s: base URL plus API Base Path, or `/v1`
    when it is blank -- the same root chat and Passenger calls post under.
    """
    models: list[str] = []
    try:
        import httpx

        from app.services.proxy import _build_upstream_url
        from app.services.upstream import auth_headers

        # Built by hand this used to be `{base_url}{api_base_path}/models`,
        # which appends to the *chat* path when api_base_path ends in
        # `/chat/completions` -- an OpenWebUI endpoint was probed at
        # `/api/chat/completions/models`, got the SPA's HTML back with a 200,
        # and failed to parse. "Fetch from provider" returned nothing and
        # said nothing. `_build_upstream_url` already handles this shape.
        models_url = _build_upstream_url(
            endpoint.base_url, "/v1/models", endpoint.api_base_path or ""
        )
        # A keyless endpoint (llama-swap, a LAN gateway) gets no Authorization
        # header: httpx refuses `Bearer ` with nothing after it, and the probe
        # came back empty on every such endpoint.
        headers = auth_headers(endpoint.api_key)
        timeout = httpx.Timeout(15.0, connect=10.0)
        async with httpx.AsyncClient(timeout=timeout) as client:
            resp = await client.get(models_url, headers=headers)

        if resp.status_code == 200:
            data = resp.json()
            raw_models = data.get("data", data) if isinstance(data, dict) else data
            if isinstance(raw_models, list):
                for m in raw_models:
                    if isinstance(m, dict):
                        mid = m.get("id", "")
                        if mid:
                            models.append(mid)
                    elif isinstance(m, str):
                        models.append(m)
        else:
            logger.warning("Model list from %s returned HTTP %s", models_url, resp.status_code)
    except Exception as exc:
        logger.warning("Model list failed: %s", exc)
    return models


def _strip_provider_prefix(model_id: str, provider: str) -> str:
    """Normalize a LiteLLM/provider model ID into the bare ID GitV stores."""
    cleaned = str(model_id).strip()
    prefix = f"{provider}/"
    if cleaned.lower().startswith(prefix.lower()):
        cleaned = cleaned[len(prefix):]
    if cleaned.startswith("models/"):
        cleaned = cleaned[len("models/"):]
    return cleaned


async def _list_models_litellm(provider: str, api_key: str, base_url: str) -> list[str]:
    """Fetch available models using litellm for provider-based endpoints."""
    import asyncio

    try:
        import litellm
    except ImportError:
        return []

    raw_models: list[str] = []
    api_base = base_url or None
    try:
        fetched = await asyncio.to_thread(
            litellm.get_valid_models,
            check_provider_endpoint=True,
            custom_llm_provider=provider,
            api_key=api_key or None,
            api_base=api_base,
        )
        if isinstance(fetched, list):
            raw_models = [str(m) for m in fetched if m]
    except Exception as exc:
        logger.warning("litellm get_valid_models failed for %s: %s", provider, exc)

    if not raw_models:
        known = getattr(litellm, "models_by_provider", {}).get(provider)
        if known:
            raw_models = [str(m) for m in known if m]

    return [_strip_provider_prefix(m, provider) for m in raw_models if _strip_provider_prefix(m, provider)]
