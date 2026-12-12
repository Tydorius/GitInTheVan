import json
import logging
from typing import Annotated

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.dependencies import get_current_user
from app.models.cantrip import Cantrip
from app.models.endpoint import Endpoint
from app.models.user import User
from app.models.user_settings import UserSettings

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/diagnostics", tags=["diagnostics"])


class DiagnosticResult(BaseModel):
    check: str
    passed: bool
    message: str
    detail: str = ""


class AuditResponse(BaseModel):
    results: list[DiagnosticResult]
    all_passed: bool


def _connectivity_result(
    check: str, status_code: int, response_data: object, endpoint_name: str,
    test_model: str, url: str,
) -> DiagnosticResult:
    """What one test request's status says about the endpoint.

    Only an answer proves the endpoint works; a rate limit or a gateway
    timeout proves it is reachable and keyed. Anything else is a failure.
    Before 0.55.1 every other status passed as "Connection and auth
    verified" -- a 404 from a wrong URL included, which is how an
    OpenAI-compatible endpoint that could not answer a single chat looked
    healthy here.
    """
    from app.services.debug_metrics import error_message
    from app.services.upstream import _note_detail

    where = f" at {url}" if url else ""
    reason = _note_detail(error_message(response_data)) if status_code != 200 else ""
    if status_code == 200:
        return DiagnosticResult(
            check=check, passed=True, message=f"Endpoint responded OK (model: {test_model})",
            detail=f"Connection, auth and model verified{where}.",
        )
    if status_code == 429:
        return DiagnosticResult(
            check=check, passed=True, message="Endpoint returned 429 (rate limited)",
            detail="Connection and auth verified, but the endpoint is rate-limiting requests. Try again later.",
        )
    if status_code == 504:
        return DiagnosticResult(
            check=check, passed=True, message="Endpoint returned 504 (gateway timeout)",
            detail="The endpoint is reachable, but timed out generating. Try again.",
        )
    if status_code in (401, 403):
        return DiagnosticResult(
            check=check, passed=False, message=f"Endpoint returned {status_code} (auth error)",
            detail=f"Check the API key for '{endpoint_name}'.",
        )
    if status_code == 404:
        detail = (
            f"Nothing answered{where}. Check the Base URL and API Base Path "
            "(left blank, the API Base Path means /v1)"
        )
        if test_model == "test" or "model" in reason.lower():
            detail += f", and that the model '{test_model}' exists on this endpoint"
        return DiagnosticResult(
            check=check, passed=False, message="Endpoint returned 404 (not found)",
            detail=detail + "." + (f" The endpoint said: {reason}" if reason else ""),
        )
    hint = (
        " No Default Model is set, so the test asked for a model named 'test'; set one and try again."
        if test_model == "test" else ""
    )
    return DiagnosticResult(
        check=check, passed=False, message=f"Endpoint returned {status_code}",
        detail=(f"The request{where} failed" + (f": {reason}" if reason else "") + "." + hint),
    )


@router.get("/audit")
async def run_audit(
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
    endpoint_id: str | None = None,
    model: str | None = None,
):
    results: list[DiagnosticResult] = []

    endpoints_result = await db.execute(
        select(Endpoint).where(Endpoint.user_id == current_user.id)
    )
    endpoints = endpoints_result.scalars().all()

    settings_result = await db.execute(
        select(UserSettings).where(UserSettings.user_id == current_user.id)
    )
    settings = settings_result.scalar_one_or_none()

    if not endpoints:
        results.append(DiagnosticResult(
            check="Endpoint Configuration",
            passed=False,
            message="No endpoints configured",
            detail="Add at least one endpoint in the Endpoints page.",
        ))
    else:
        results.append(DiagnosticResult(
            check="Endpoint Configuration",
            passed=True,
            message=f"{len(endpoints)} endpoint(s) configured",
        ))

        default_ep = None
        if settings and settings.default_endpoint_id:
            for ep in endpoints:
                if ep.id == settings.default_endpoint_id:
                    default_ep = ep
                    break

        if default_ep:
            results.append(DiagnosticResult(
                check="Default Endpoint",
                passed=True,
                message=f"Default endpoint: {default_ep.name}",
            ))
            results.append(DiagnosticResult(
                check="Endpoint API Key",
                passed=bool(default_ep.api_key),
                message="API key set" if default_ep.api_key else "No API key configured",
                detail="Set an API key in the endpoint configuration." if not default_ep.api_key else "",
            ))
        else:
            results.append(DiagnosticResult(
                check="Default Endpoint",
                passed=False,
                message="No default endpoint set",
                detail="Go to Settings and select a default endpoint.",
            ))

    cantrips_result = await db.execute(
        select(Cantrip).where(Cantrip.user_id == current_user.id, Cantrip.is_active.is_(True))
    )
    active_cantrips = cantrips_result.scalars().all()
    results.append(DiagnosticResult(
        check="Active Cantrips",
        passed=True,
        message=f"{len(active_cantrips)} active cantrip(s)",
    ))

    for ac in active_cantrips:
        code_check = bool(ac.code and ac.code.strip())
        results.append(DiagnosticResult(
            check=f"Cantrip: {ac.name}",
            passed=code_check,
            message="Has code" if code_check else "Empty code",
        ))

    if settings and settings.verification_enabled:
        results.append(DiagnosticResult(
            check="Verification Enabled",
            passed=True,
            message="Verification is active",
        ))
        if settings.verification_endpoint_id:
            v_ep = None
            for ep in endpoints:
                if ep.id == settings.verification_endpoint_id:
                    v_ep = ep
                    break
            results.append(DiagnosticResult(
                check="Verification Endpoint",
                passed=bool(v_ep),
                message=f"Using: {v_ep.name}" if v_ep else "Verification endpoint not found",
            ))
        else:
            results.append(DiagnosticResult(
                check="Verification Endpoint",
                passed=False,
                message="No verification endpoint configured",
                detail="Select a verification endpoint in Verification > Settings.",
            ))
    else:
        results.append(DiagnosticResult(
            check="Verification",
            passed=True,
            message="Not enabled (optional)",
        ))

    import os

    from app.services.deno_runner import DENO_PATH
    results.append(DiagnosticResult(
        check="Deno Runtime",
        passed=bool(DENO_PATH and os.path.exists(DENO_PATH)),
        message=f"Found at {DENO_PATH}" if DENO_PATH else "Not found",
        detail="Cantrips will not work without Deno. Install it or set GITV_DENO_PATH." if not DENO_PATH else "",
    ))

    try:
        import importlib.metadata

        litellm_ver = importlib.metadata.version("litellm")
        results.append(DiagnosticResult(
            check="LiteLLM",
            passed=True,
            message=f"LiteLLM {litellm_ver} installed",
        ))
    except ImportError:
        results.append(DiagnosticResult(
            check="LiteLLM",
            passed=False,
            message="LiteLLM not installed",
            detail="Provider-based endpoints (Gemini, OpenRouter, etc.) require LiteLLM. Run: pip install litellm==1.110.2",
        ))

    target_ep = None
    if endpoint_id:
        for ep in endpoints:
            if ep.id == endpoint_id:
                target_ep = ep
                break
    elif default_ep:
        target_ep = default_ep

    if target_ep:
        try:
            import httpx

            from app.services.proxy import _build_upstream_url, _do_forward_litellm

            provider = getattr(target_ep, "provider", "") or ""
            test_model = model or (getattr(target_ep, "default_model", "") or "") or "test"

            if provider:
                try:
                    import litellm as _litellm_check  # noqa: F401
                except ImportError:
                    results.append(DiagnosticResult(
                        check="Endpoint Connectivity (LiteLLM)",
                        passed=False,
                        message=f"LiteLLM not installed (provider: {provider})",
                        detail=f"'{target_ep.name}' uses provider '{provider}' which requires LiteLLM. Run: pip install litellm==1.110.2",
                    ))
                    all_passed = all(r.passed for r in results)
                    return AuditResponse(results=results, all_passed=all_passed)

                test_body = {"model": test_model, "messages": [{"role": "user", "content": "test"}], "max_tokens": 1, "stream": False}
                test_body_bytes = json.dumps(test_body).encode()
                timeout = httpx.Timeout(15.0, connect=10.0)

                logger.debug(
                    "Diagnostics connectivity test (litellm): endpoint='%s' provider='%s' model='%s' api_key_present=%s",
                    target_ep.name, provider, test_model, bool(target_ep.api_key),
                )

                from app.services.upstream import OPENAI_COMPATIBLE_PROVIDERS, upstream_root

                # The same root the chat path uses, so this test checks the
                # URL a real request goes to.
                litellm_base = (
                    upstream_root(target_ep.base_url, target_ep.api_base_path or "")
                    if provider in OPENAI_COMPATIBLE_PROVIDERS
                    else target_ep.base_url
                )
                response_data, status_code = await _do_forward_litellm(
                    test_body_bytes, provider, litellm_base, target_ep.api_key, timeout,
                )

                logger.debug(
                    "Diagnostics connectivity response (litellm): status=%d response=%.500s",
                    status_code, str(response_data)[:500],
                )

                results.append(_connectivity_result(
                    "Endpoint Connectivity (LiteLLM)", status_code, response_data,
                    target_ep.name, test_model,
                    f"{litellm_base.rstrip('/')}/chat/completions"
                    if provider in OPENAI_COMPATIBLE_PROVIDERS else "",
                ))
            else:
                api_base_path = target_ep.api_base_path or ""
                test_url = _build_upstream_url(target_ep.base_url, "/v1/chat/completions", api_base_path)

                from app.services.upstream import auth_headers

                # No key, no header: httpx refuses `Bearer ` with nothing after it.
                headers = auth_headers(target_ep.api_key)
                test_body = {"model": test_model, "messages": [{"role": "user", "content": "test"}], "max_tokens": 1}

                logger.debug(
                    "Diagnostics connectivity test: endpoint='%s' url='%s' model='%s' api_key_present=%s",
                    target_ep.name, test_url, test_model, bool(target_ep.api_key),
                )

                async with httpx.AsyncClient(timeout=15.0) as client:
                    resp = await client.post(test_url, headers=headers, json=test_body)

                logger.debug(
                    "Diagnostics connectivity response: status=%d body=%.500s",
                    resp.status_code, resp.text[:500] if resp.text else "",
                )

                try:
                    resp_data = resp.json()
                except ValueError:
                    resp_data = {"error": {"message": resp.text[:300]}}
                results.append(_connectivity_result(
                    "Endpoint Connectivity (Direct)", resp.status_code, resp_data,
                    target_ep.name, test_model, test_url,
                ))
        except Exception as e:
            results.append(DiagnosticResult(
                check="Endpoint Connectivity",
                passed=False,
                message=f"Connection failed: {str(e)[:100]}",
                detail=f"Check that '{target_ep.name}' is running and accessible",
            ))

    all_passed = all(r.passed for r in results)

    return AuditResponse(results=results, all_passed=all_passed)
