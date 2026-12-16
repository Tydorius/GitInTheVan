"""0.55.3: replayed reasoning goes out in a think block; the JSON debug
download writes each repeated message snapshot once."""

from __future__ import annotations

import json

import pytest
from fastapi.responses import JSONResponse

from app.services.debug_export import EXPORT_VERSION, render_comparison, render_exchange
from app.services.upstream import _convert_to_sse


async def _sse_text(payload: dict, **kw) -> str:
    resp = _convert_to_sse(JSONResponse(status_code=200, content=payload), model="m", **kw)
    parts: list[str] = []
    async for chunk in resp.body_iterator:
        parts.append(chunk.decode() if isinstance(chunk, bytes) else chunk)
    content = ""
    for line in "".join(parts).splitlines():
        if line.startswith("data: {"):
            delta = json.loads(line[6:])["choices"][0]["delta"]
            content += delta.get("content") or ""
    return content


def _reply(reasoning: str | None, content: str = "The reply.") -> dict:
    msg: dict = {"role": "assistant", "content": content}
    if reasoning is not None:
        msg["reasoning_content"] = reasoning
    return {"id": "x", "created": 1, "choices": [{"index": 0, "message": msg, "finish_reason": "stop"}]}


class TestThinkWrapper:
    @pytest.mark.asyncio
    async def test_reasoning_is_wrapped(self):
        text = await _sse_text(_reply("Plan the scene."), preserve_thinking=True)
        assert text == "<think>\nPlan the scene.\n</think>\nThe reply."

    @pytest.mark.asyncio
    async def test_already_wrapped_reasoning_is_not_wrapped_twice(self):
        text = await _sse_text(_reply("<think>Plan.</think>\n"), preserve_thinking=True)
        assert text.count("<think>") == 1

    @pytest.mark.asyncio
    async def test_preserve_off_sends_no_reasoning(self):
        text = await _sse_text(_reply("Plan the scene."), preserve_thinking=False)
        assert text == "The reply."

    @pytest.mark.asyncio
    async def test_no_reasoning_no_block(self):
        text = await _sse_text(_reply(None), preserve_thinking=True)
        assert text == "The reply."


A = json.dumps([{"role": "user", "content": "x" * 500}])
B = json.dumps([{"role": "user", "content": "x" * 500}, {"role": "system", "content": "lore"}])


def _stage(name, before, after, **extra):
    return {"name": name, "label": name.title(), "messages_before": before, "messages_after": after, **extra}


def _run(stages):
    return {
        "id": "abc12345",
        "pipeline_data": {"original_messages": A, "stages": stages, "run": {"cantrips": []}},
    }


def _exported(run):
    content, _, _ = render_exchange(run, "json")
    return json.loads(content)


def _expand(stages, original):
    """What a reader does with the pointers: follow them back."""
    snaps = {0: original}
    out = []
    for n, s in enumerate(stages, 1):
        s = dict(s)
        for key in ("messages_before", "messages_after"):
            ref = s.pop(f"{key}_unchanged_since", None)
            if ref is not None:
                s[key] = snaps[ref]
            elif s.get(key) is not None:
                snaps[n] = s[key]
        out.append(s)
    return out


class TestExportPointers:
    def test_repeats_become_pointers_and_expand_back(self):
        stages = [
            _stage("one", A, A),
            _stage("lore", A, B),
            _stage("three", B, B),
            _stage("response", None, None, content_after="hi"),
        ]
        run = _run(stages)
        payload = _exported(run)
        assert payload["export_version"] == EXPORT_VERSION == 2
        assert "snapshot_note" in payload
        out = payload["run"]["pipeline_data"]["stages"]
        assert out[0]["messages_before"].startswith("Unchanged since original_messages, sha ")
        assert out[0]["messages_after_unchanged_since"] == 0
        assert out[1]["messages_before_unchanged_since"] == 0
        assert out[1]["messages_after"] == B
        assert out[2]["messages_before"].startswith("Unchanged since stage 2 (Lore), sha ")
        assert out[2]["messages_after_unchanged_since"] == 2
        assert out[3]["messages_before"] is None
        assert _expand(out, A) == stages

    def test_export_leaves_the_stored_run_alone(self):
        stages = [_stage("one", A, A)]
        run = _run(stages)
        _exported(run)
        assert run["pipeline_data"]["stages"][0]["messages_after"] == A

    def test_changed_snapshots_stay_whole(self):
        out = _exported(_run([_stage("lore", A, B), _stage("back", B, A)]))["run"]["pipeline_data"]["stages"]
        assert out[0]["messages_after"] == B
        assert out[1]["messages_after"] == A
        assert "messages_after_unchanged_since" not in out[1]

    def test_dropped_snapshot_breaks_the_chain(self):
        stages = [
            _stage("one", A, A),
            _stage("shed", None, None, messages_dropped=True),
            _stage("after", A, A),
        ]
        out = _exported(_run(stages))["run"]["pipeline_data"]["stages"]
        assert out[2]["messages_before"] == A
        assert out[2]["messages_after_unchanged_since"] == 3

    def test_comparison_export_uses_pointers(self):
        run = _run([_stage("one", A, A)])
        content, _, _ = render_comparison([run], {}, "json")
        stage = json.loads(content)["runs"]["abc12345"]["pipeline_data"]["stages"][0]
        assert stage["messages_after_unchanged_since"] == 0

    def test_run_without_stages_exports_unchanged(self):
        run = {"id": "abc12345", "pipeline_data": {}}
        assert _exported(run)["run"] == run
