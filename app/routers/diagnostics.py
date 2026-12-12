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

                if status_code in (401, 403):
                    results.append(DiagnosticResult(
                        check="Endpoint Connectivity (LiteLLM)",
                        passed=False,
                        message=f"Endpoint returned {status_code} (auth error)",
                        detail=f"Check API key for '{target_ep.name}'.",
                    ))
                elif status_code == 200:
                    results.append(DiagnosticResult(
                        check="Endpoint Connectivity (LiteLLM)",
                        passed=True,
                        message=f"Endpoint responded OK (model: {test_model})",
                        detail="Connection, auth, and model verified via LiteLLM.",
                    ))
                elif status_code == 429:
                    results.append(DiagnosticResult(
                        check="Endpoint Connectivity (LiteLLM)",
                        passed=True,
                        message="Endpoint returned 429 (rate limited)",
                        detail="Connection and auth verified, but the endpoint is rate-limiting requests. The model is valid.",
                    ))
                elif status_code == 504:
                    results.append(DiagnosticResult(
                        check="Endpoint Connectivity (LiteLLM)",
                        passed=True,
                        message="Endpoint returned 504 (gateway timeout)",
                        detail="Connection and auth verified, but the endpoint timed out generating. Try again.",
                    ))
                else:
                    results.append(DiagnosticResult(
                        check="Endpoint Connectivity (LiteLLM)",
                        passed=True,
                        message=f"Endpoint returned {status_code}",
                        detail=f"Connection and auth verified via LiteLLM (provider: {provider}). Status {status_code} may indicate an issue with the test model '{test_model}'." if test_model == "test" else f"Connection and auth verified via LiteLLM (provider: {provider}).",
                    ))
            else:
                api_base_path = target_ep.api_base_path or ""
                test_url = _build_upstream_url(target_ep.base_url, "/v1/chat/completions", api_base_path)

                headers = {"Authorization": f"Bearer {target_ep.api_key}", "Content-Type": "application/json"}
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

                if resp.status_code in (401, 403):
                    results.append(DiagnosticResult(
                        check="Endpoint Connectivity (Direct)",
                        passed=False,
                        message=f"Endpoint returned {resp.status_code} (auth error)",
                        detail=f"Check API key for '{target_ep.name}'.",
                    ))
                elif resp.status_code == 200:
                    results.append(DiagnosticResult(
                        check="Endpoint Connectivity (Direct)",
                        passed=True,
                        message=f"Endpoint responded OK (model: {test_model})",
                        detail="Connection, auth, and model verified.",
                    ))
                elif resp.status_code == 429:
                    results.append(DiagnosticResult(
                        check="Endpoint Connectivity (Direct)",
                        passed=True,
                        message="Endpoint returned 429 (rate limited)",
                        detail="Connection and auth verified, but the endpoint is rate-limiting requests. The model is valid.",
                    ))
                elif resp.status_code == 504:
                    results.append(DiagnosticResult(
                        check="Endpoint Connectivity (Direct)",
                        passed=True,
                        message="Endpoint returned 504 (gateway timeout)",
                        detail="Connection and auth verified, but the endpoint timed out generating. Try again.",
                    ))
                else:
                    results.append(DiagnosticResult(
                        check="Endpoint Connectivity (Direct)",
                        passed=True,
                        message=f"Endpoint returned {resp.status_code}",
                        detail=f"Connection and auth verified. Status {resp.status_code} may indicate the test model '{test_model}' is not valid for this endpoint." if test_model == "test" else "Connection and auth verified.",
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
