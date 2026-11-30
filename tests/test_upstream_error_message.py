"""N14 (Kingdom of Kings, 30 Nov): an endpoint's error message reaches Debug.

An endpoint that answered with an error status was recorded as a bare status
code. The body -- and with it the provider's reason -- was read only for
``usage``, and the failover note said no more than "returned HTTP 400". An
endpoint out of credit showed "400" while every chat failed over to another
model, and the reason was four log files away.
"""

from __future__ import annotations

import sys
import types
from unittest.mock import patch

import httpx
import pytest

from app.services.debug import init_debug
from app.services.debug_export import _calls_section
from app.services.debug_metrics import PURPOSE_VERIFICATION, error_message, record_llm_call
from app.services.routing import FailoverEndpoint
from app.services.upstream import forward_llm_chain

OK = {"choices": [{"message": {"role": "assistant", "content": "text"}}]}
OUT_OF_CREDIT = "Your prepayment credits are depleted"
QUOTA_BODY = {"error": {"message": OUT_OF_CREDIT, "type": "insufficient_quota"}}


def _candidate(name: str, host: str = "https://a.test", **kwargs) -> FailoverEndpoint:
    return FailoverEndpoint(base_url=host, api_key="sk-x", endpoint_id=f"ep-{name}", endpoint_name=name, **kwargs)


def _forward_returning(*results):
    """Patch the transport every call site shares; each item is a response or,
    as an exception instance, something the transport raises."""
    queue = list(results)

    async def fake(method, url, headers, body, timeout, **kwargs):
        item = queue.pop(0)
        if isinstance(item, Exception):
            raise item
        return item

    return patch("app.services.proxy._do_forward", side_effect=fake)


async def _run(*transport_results, **candidate_kwargs):
    """One candidate per queued transport result, through the real chain."""
    body_json = {"messages": [{"role": "user", "content": "hi"}], "model": "m"}
    init_debug(body_json, [])
    chain = [
        _candidate(f"Endpoint {i + 1}", **candidate_kwargs)
        for i in range(len(transport_results))
    ]
    with _forward_returning(*transport_results):
        data, status = await forward_llm_chain(body_json, chain, timeout=httpx.Timeout(5.0))
    return body_json["_gitv_debug"]["run"]["llm_calls"], data, status


class TestErrorMessageShapes:
    @pytest.mark.parametrize(("body", "expected"), [
        ({"error": {"message": OUT_OF_CREDIT}}, OUT_OF_CREDIT),
        ({"error": "no router for requested model"}, "no router for requested model"),
        ({"message": "rate limited"}, "rate limited"),
        ({"detail": "Not found"}, "Not found"),
        # What llama-swap answers for a model it does not have (observed).
        ({"src": "llama-swap", "error": {"message": "no router for requested model",
                                         "type": "invalid_request_error", "param": None, "code": "not_found"}},
         "no router for requested model"),
        ({"error": {"message": "   "}}, ""),
        ({"error": {"message": ["a", "b"]}}, ""),
        ({"error": {"code": 402}}, ""),
        ({"error": None, "message": None}, ""),
        ([], ""),
        (None, ""),
    ])
    def test_the_reason_is_read_from_each_common_shape(self, body, expected):
        assert error_message(body) == expected


class TestFailoverChain:
    async def test_the_call_record_carries_the_reason(self):
        calls, _, status = await _run((QUOTA_BODY, 400), (OK, 200))

        assert status == 200, "the second candidate still takes over"
        assert [(c["status_code"], c["error"]) for c in calls] == [
            (400, OUT_OF_CREDIT),
            (200, ""),
        ]

    async def test_the_failure_message_names_each_reason(self):
        _, data, status = await _run(
            (QUOTA_BODY, 400),
            ({"error": {"message": "The model is overloaded"}}, 529),
        )

        assert status == 503
        assert data["error"]["message"] == (
            "All endpoints failed: "
            "'Endpoint 1' returned HTTP 400: Your prepayment credits are depleted; "
            "'Endpoint 2' returned HTTP 529: The model is overloaded"
        )

    async def test_a_body_without_a_reason_keeps_the_old_note(self):
        _, data, _ = await _run(({"error": {}}, 502), ("not json", 500))

        assert data["error"]["message"] == (
            "All endpoints failed: 'Endpoint 1' returned HTTP 502; 'Endpoint 2' returned HTTP 500"
        )

    async def test_a_long_multiline_reason_is_cut_to_one_short_line_in_the_note(self):
        reason = "Line one.\nLine two. " + "x" * 400
        calls, data, _ = await _run(({"error": {"message": reason}}, 400), ({}, 500))

        # The record keeps what the exception paths keep: 500 raw characters.
        assert calls[0]["error"] == reason[:500]
        note = data["error"]["message"].removeprefix("All endpoints failed: ").split("; ")[0]
        assert "\n" not in note
        assert note.startswith("'Endpoint 1' returned HTTP 400: Line one. Line two. ")
        assert note.endswith("…")
        assert len(note) == len("'Endpoint 1' returned HTTP 400: ") + 200 + len("…")

    async def test_an_exception_is_described_in_the_failure_message(self):
        _, data, _ = await _run(httpx.ConnectError("All connection attempts failed"), ({}, 500))

        assert "'Endpoint 1' failed with an exception: ConnectError: All connection attempts failed" \
            in data["error"]["message"]

    async def test_a_provider_endpoint_error_reaches_the_record_through_litellm(self):
        """The reported case: a provider endpoint, a provider error surfaced by
        LiteLLM as a 400, and nothing in the trace to say what it was."""
        class BadRequestError(Exception):
            pass

        async def failing(**kwargs):
            raise BadRequestError(f"Error code: 400 - {OUT_OF_CREDIT}")

        fake_litellm = types.ModuleType("litellm")
        fake_litellm.acompletion = failing
        fake_litellm.exceptions = types.SimpleNamespace(BadRequestError=BadRequestError)

        body_json = {"messages": [{"role": "user", "content": "hi"}], "model": "gemini-4"}
        init_debug(body_json, [])
        with patch.dict(sys.modules, {"litellm": fake_litellm}):
            data, status = await forward_llm_chain(
                body_json,
                [_candidate("Gemini 4", provider="gemini")],
                timeout=httpx.Timeout(5.0),
            )

        call = body_json["_gitv_debug"]["run"]["llm_calls"][0]
        assert call["status_code"] == 400
        assert OUT_OF_CREDIT in call["error"]
        assert status == 503
        assert OUT_OF_CREDIT in data["error"]["message"]


class TestEveryCallSite:
    """Map stages, judges, summarizers and the tool loop record their own calls.
    None of them passed an error for a non-200; the recorder reads it instead."""

    def _record(self, status_code, response_data, **extra):
        body_json = {"messages": [{"role": "user", "content": "hi"}]}
        init_debug(body_json, [])
        record_llm_call(
            body_json, purpose=PURPOSE_VERIFICATION, latency_ms=1.0,
            status_code=status_code, response_data=response_data, **extra,
        )
        return body_json["_gitv_debug"]["run"]["llm_calls"][0]["error"]

    def test_a_non_200_gets_its_reason_without_the_caller_passing_it(self):
        assert self._record(402, {"error": {"message": "Out of credit"}}) == "Out of credit"

    def test_the_recorded_reason_is_cut_at_500_characters(self):
        assert len(self._record(400, {"error": {"message": "y" * 900}})) == 500

    def test_a_200_is_not_an_error_however_its_body_is_shaped(self):
        assert self._record(200, QUOTA_BODY) == ""

    def test_an_error_the_caller_supplies_wins(self):
        assert self._record(400, QUOTA_BODY, error="the caller's own account") == \
            "the caller's own account"


class TestMarkdownExport:
    """The export puts a call's error in a table cell, and that text is the
    upstream's. Every non-200 reaches it now, so it must not break the row."""

    @staticmethod
    def _rows(error):
        section = _calls_section([{"status_code": 400, "error": error}])
        return [line for line in section if line.startswith("|")]

    def test_a_reason_with_a_line_break_stays_in_one_row(self):
        rows = self._rows("Line one.\nLine two.")
        assert len(rows) == 3, "header, separator, one row"
        assert rows[2].endswith("| 400 — Line one. Line two. |")

    def test_a_pipe_in_the_reason_cannot_end_the_cell(self):
        rows = self._rows("quota | see console")
        assert rows[2].endswith("| 400 — quota \\| see console |")
        assert rows[2].count(" | ") == rows[0].count(" | "), "as many cells as the header"

    def test_an_ordinary_reason_is_written_as_it_is(self):
        assert self._rows(OUT_OF_CREDIT)[2].endswith(f"| 400 — {OUT_OF_CREDIT} |")
