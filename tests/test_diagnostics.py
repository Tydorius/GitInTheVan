"""app/routers/diagnostics.py:307 referenced `status_code` in the direct
(non-provider) connectivity branch, where only `resp` is bound -- `status_code`
belongs to the sibling LiteLLM branch above it. Any unexpected upstream status
(anything outside 401/403/200/429/504) raised a `NameError` that the outer
`except Exception` swallowed into a generic "Connection failed" message,
masking the real upstream status from the user.
"""

import pytest

MOCK_ENDPOINT_URL = "http://mock-diag-backend:9999"


async def _default_endpoint(client):
    resp = await client.post(
        "/api/endpoints",
        json={"name": "Diag EP", "base_url": MOCK_ENDPOINT_URL, "api_key": "sk-diag"},
    )
    assert resp.status_code == 201, resp.text
    ep = resp.json()
    settings_resp = await client.put("/api/settings", json={"default_endpoint_id": ep["id"]})
    assert settings_resp.status_code == 200, settings_resp.text
    return ep


@pytest.mark.asyncio
async def test_unexpected_status_is_reported_not_swallowed(admin_client, httpx_mock):
    """Mutation check: before the fix this asserted the NameError message and
    passed; after the fix it asserts the real upstream status is surfaced."""
    client, _, _ = admin_client
    await _default_endpoint(client)

    httpx_mock.add_response(
        url=f"{MOCK_ENDPOINT_URL}/v1/chat/completions",
        status_code=418,
        json={"error": "teapot"},
    )

    resp = await client.get("/api/diagnostics/audit")
    assert resp.status_code == 200
    data = resp.json()

    connectivity = next(
        (r for r in data["results"] if r["check"].startswith("Endpoint Connectivity")),
        None,
    )
    assert connectivity is not None, f"no connectivity result in {data['results']}"
    assert connectivity["check"] == "Endpoint Connectivity (Direct)", connectivity
    assert "418" in connectivity["message"], connectivity
    assert "name 'status_code' is not defined" not in connectivity["detail"]
    assert "name 'status_code' is not defined" not in connectivity["message"]
def _connectivity(data: dict) -> dict:
    return next(r for r in data["results"] if r["check"].startswith("Endpoint Connectivity"))


@pytest.mark.asyncio
class TestOnlyAnAnswerPasses:
    """0.55.1: every status but 401/403 passed as "Connection and auth
    verified". A production OpenAI-compatible endpoint whose every chat got a
    404 showed OK here (2026-12-12)."""

    async def test_a_404_fails_and_names_the_url(self, admin_client, httpx_mock):
        client, _, _ = admin_client
        ep = await _default_endpoint(client)
        httpx_mock.add_response(
            url=f"{MOCK_ENDPOINT_URL}/v1/chat/completions", status_code=404,
            json={"error": {"message": "Not Found"}},
        )

        result = _connectivity((await client.get(
            "/api/diagnostics/audit", params={"endpoint_id": ep["id"]}
        )).json())

        assert result["passed"] is False
        assert result["message"] == "Endpoint returned 404 (not found)"
        assert f"Nothing answered at {MOCK_ENDPOINT_URL}/v1/chat/completions." in result["detail"]

    async def test_a_200_passes(self, admin_client, httpx_mock):
        client, _, _ = admin_client
        ep = await _default_endpoint(client)
        httpx_mock.add_response(
            url=f"{MOCK_ENDPOINT_URL}/v1/chat/completions",
            json={"choices": [{"message": {"role": "assistant", "content": "ok"}}]},
        )

        result = _connectivity((await client.get(
            "/api/diagnostics/audit", params={"endpoint_id": ep["id"]}
        )).json())

        assert result["passed"] is True

    async def test_an_openai_compatible_404_fails_and_names_the_root(self, admin_client, monkeypatch):
        import litellm

        async def not_found(**kwargs):
            raise litellm.exceptions.NotFoundError(
                message="Error code: 404", model="m", llm_provider="openai",
            )

        monkeypatch.setattr(litellm, "acompletion", not_found)
        client, _, _ = admin_client
        made = await client.post("/api/endpoints", json={
            "name": "OpenWebUI", "base_url": MOCK_ENDPOINT_URL, "api_key": "sk-diag",
            "provider": "openai_compatible", "api_base_path": "/v1", "default_model": "qwen",
        })
        assert made.status_code == 201, made.text

        result = _connectivity((await client.get(
            "/api/diagnostics/audit", params={"endpoint_id": made.json()["id"]}
        )).json())

        assert result["check"] == "Endpoint Connectivity (LiteLLM)"
        assert result["passed"] is False
        assert f"Nothing answered at {MOCK_ENDPOINT_URL}/v1/chat/completions." in result["detail"]

    async def test_a_keyless_endpoint_is_tested_without_an_authorization_header(
        self, admin_client, httpx_mock
    ):
        client, _, _ = admin_client
        made = await client.post("/api/endpoints", json={
            "name": "Keyless", "base_url": MOCK_ENDPOINT_URL, "api_key": "",
        })
        httpx_mock.add_response(
            url=f"{MOCK_ENDPOINT_URL}/v1/chat/completions",
            json={"choices": [{"message": {"role": "assistant", "content": "ok"}}]},
        )

        result = _connectivity((await client.get(
            "/api/diagnostics/audit", params={"endpoint_id": made.json()["id"]}
        )).json())

        assert result["passed"] is True, result
        assert "Authorization" not in httpx_mock.get_requests()[0].headers
