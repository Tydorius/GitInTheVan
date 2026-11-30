"""A cached-token count the provider never gave must not read as zero.

Kingdom of Kings (24 Nov, Debug 8265e5fa): the per-call record kept ``None``
for a provider that gave no count, and ``summarize_run`` added ``or 0`` for
every call, so the run totals said ``cached_tokens: 0`` -- the same number as
a provider that reported no cache hit.
"""

import pytest

from app.config import Settings
from app.routers.debug import DebugRunTotals
from app.services.debug_compare import _diff_metrics
from app.services.debug_export import _metrics_section
from app.services.debug_metrics import summarize_run

MOCK_ENDPOINT_URL = "http://mock-backend:9999"
ABSENT = object()   # a trace recorded before the per-call field existed


def _call(cached=ABSENT, **extra):
    call = {
        "prompt_tokens": 100, "completion_tokens": 10, "latency_ms": 5.0, "tokens_source": "upstream",
    }
    if cached is not ABSENT:
        call["cached_tokens"] = cached
    call.update(extra)
    return call


def _totals(*calls):
    return summarize_run({"run": {"llm_calls": list(calls)}})


class TestRunTotals:
    def test_no_call_reporting_a_count_is_blank(self):
        assert _totals(_call(None), _call(None))["cached_tokens"] is None

    def test_a_trace_from_before_the_field_existed_is_blank(self):
        assert _totals(_call(), _call())["cached_tokens"] is None

    def test_a_run_with_no_calls_is_blank(self):
        assert _totals()["cached_tokens"] is None

    def test_a_reported_zero_is_zero(self):
        """What llama-swap answers for a prompt that hit no cache (observed)."""
        assert _totals(_call(0), _call(0))["cached_tokens"] == 0

    def test_calls_that_did_not_report_add_nothing_to_a_reported_sum(self):
        assert _totals(_call(None), _call(600), _call(0), _call(150))["cached_tokens"] == 750


class TestApiShape:
    def test_the_blank_survives_the_response_model(self):
        assert DebugRunTotals(**_totals(_call(None))).cached_tokens is None
        assert DebugRunTotals(**_totals(_call(0))).cached_tokens == 0

    def test_a_total_stored_before_the_field_existed_is_blank(self):
        assert DebugRunTotals(prompt_tokens=100).cached_tokens is None


class TestConsumers:
    @staticmethod
    def _run(cached):
        return {"pipeline_data": {"run": {"totals": _totals(_call(cached))}}}

    def test_comparison_skips_a_count_only_one_side_has(self):
        assert "cached_tokens" not in _diff_metrics(self._run(None), self._run(500))

    def test_comparison_diffs_two_reported_counts(self):
        diff = _diff_metrics(self._run(0), self._run(500))["cached_tokens"]
        assert (diff["baseline"], diff["other"], diff["delta"]) == (0, 500, 500)

    def test_markdown_export_renders_a_blank_total(self):
        text = "\n".join(_metrics_section(_totals(_call(None))))
        assert "## Metrics" in text
        assert "None" not in text


@pytest.fixture(autouse=True)
def set_endpoint(monkeypatch):
    monkeypatch.setattr("app.services.proxy.settings", Settings(
        default_endpoint_url=MOCK_ENDPOINT_URL,
        default_endpoint_api_key="sk-test-key",
        default_endpoint_model="test-model",
        default_endpoint_api_base_path="",
    ))


def _upstream_body(usage):
    return {
        "id": "chatcmpl-test", "object": "chat.completion", "created": 1, "model": "test-model",
        "choices": [{"index": 0, "message": {"role": "assistant", "content": "Hi"}, "finish_reason": "stop"}],
        "usage": usage,
    }


class TestThroughTheProxy:
    async def _one_request(self, client, gitv_key, httpx_mock, usage):
        await client.post("/api/endpoints", json={
            "name": "EP", "base_url": MOCK_ENDPOINT_URL, "api_key": "sk-test-key",
        })
        await client.put("/api/settings", json={"debug_mode": True})
        httpx_mock.add_response(
            url=f"{MOCK_ENDPOINT_URL}/v1/chat/completions", json=_upstream_body(usage),
        )
        resp = await client.post(
            "/v1/chat/completions",
            json={"model": "test-model", "messages": [{"role": "user", "content": "Hi"}], "stream": False},
            headers={"Authorization": f"Bearer {gitv_key}"},
        )
        assert resp.status_code == 200, resp.text
        return (await client.get("/api/debug")).json()["exchanges"][0]["totals"]

    async def test_a_provider_that_gives_no_count_reads_blank(self, admin_client, httpx_mock):
        client, _, gitv_key = admin_client
        totals = await self._one_request(client, gitv_key, httpx_mock, {
            "prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15,
        })
        assert totals["llm_call_count"] == 1
        assert totals["cached_tokens"] is None

    async def test_a_provider_that_reports_no_hit_reads_zero(self, admin_client, httpx_mock):
        client, _, gitv_key = admin_client
        totals = await self._one_request(client, gitv_key, httpx_mock, {
            "prompt_tokens": 14, "completion_tokens": 4, "total_tokens": 18,
            "prompt_tokens_details": {"cached_tokens": 0},
        })
        assert totals["cached_tokens"] == 0
