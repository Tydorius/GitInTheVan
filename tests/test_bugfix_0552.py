"""0.55.2: Saucepan's trailing system message, and debug traces that fit.

1. A client that puts a system message after the player's (Saucepan's
   post-history slot) got a new chat id every turn, and a cantrip's
   ``last_message`` was that instruction instead of the player's message.
2. A trace stored every fired cantrip's whole source (twice for a cantrip that
   runs before and after the reply) and two full message snapshots per stage,
   so a KoK request on Saucepan was ~10 MB before the size limit; the limit
   then shed every snapshot and still stored 2.9 MB.
"""
import json

import pytest

from app.services.cantrip_context import build_context
from app.services.conversation import record_post_hash, resolve_conversation
from app.services.debug import _serialize_exchange, _serialize_pipeline, compact_trace, expand_trace
from app.services.debug_compare import _diff_cantrips
from app.services.messages import without_trailing_system

USER = "user-0552"


def _m(role: str, content: str) -> dict:
    return {"role": role, "content": content}


SYS = _m("system", "Card and lore.")
U1 = _m("user", "Ren awoke in the game.")
A1 = _m("assistant", "The white void had a floor.")
U2 = _m("user", "[kok checks: partial]")
A2 = _m("assistant", "A chime sounded.")
U3 = _m("user", "He looked around.")


def post_history(turn: int) -> dict:
    # Saucepan's post-history prompt; its text may differ turn to turn.
    return _m("system", f"<role>You narrate a collaborative roleplay. turn {turn}</role>")


# ---------------------------------------------------------------------------
# 1. Chat identity and last_message
# ---------------------------------------------------------------------------

class TestWithoutTrailingSystem:
    def test_drops_trailing_system_and_developer(self):
        msgs = [SYS, U1, _m("system", "a"), _m("developer", "b")]
        assert without_trailing_system(msgs) == [SYS, U1]

    def test_keeps_a_list_that_ends_with_the_player(self):
        assert without_trailing_system([SYS, U1]) == [SYS, U1]

    def test_all_system_comes_back_unchanged(self):
        assert without_trailing_system([SYS]) == [SYS]
        assert without_trailing_system([]) == []


class TestChatIdentityWithTrailingSystem:
    @pytest.mark.asyncio
    async def test_turns_chain_with_a_post_history_system_message(self):
        req1 = [SYS, U1, post_history(1)]
        chat_id, is_new = await resolve_conversation(req1, USER)
        assert is_new is True
        await record_post_hash(req1, A1["content"], chat_id, USER)

        req2 = [SYS, U1, A1, U2, post_history(2)]
        chat_id2, is_new2 = await resolve_conversation(req2, USER)
        assert (chat_id2, is_new2) == (chat_id, False)
        await record_post_hash(req2, A2["content"], chat_id2, USER)

        req3 = [SYS, U1, A1, U2, A2, U3, post_history(3)]
        chat_id3, is_new3 = await resolve_conversation(req3, USER)
        assert (chat_id3, is_new3) == (chat_id, False)

    @pytest.mark.asyncio
    async def test_dropping_the_post_history_prompt_mid_chat_keeps_the_chat(self):
        # The friend moved the prompt into a lorebook between turns.
        req1 = [SYS, U1, post_history(1)]
        chat_id, _ = await resolve_conversation(req1, USER + "b")
        await record_post_hash(req1, A1["content"], chat_id, USER + "b")

        chat_id2, is_new2 = await resolve_conversation([SYS, U1, A1, U2], USER + "b")
        assert (chat_id2, is_new2) == (chat_id, False)

    @pytest.mark.asyncio
    async def test_a_chat_without_trailing_system_still_chains(self):
        req1 = [SYS, U1]
        chat_id, _ = await resolve_conversation(req1, USER + "c")
        await record_post_hash(req1, A1["content"], chat_id, USER + "c")
        chat_id2, is_new2 = await resolve_conversation([SYS, U1, A1, U2], USER + "c")
        assert (chat_id2, is_new2) == (chat_id, False)


class TestCantripLastMessage:
    def test_last_message_is_the_players_not_the_trailing_instruction(self):
        ctx = build_context([SYS, U1, A1, U2, post_history(2)])
        assert ctx["chat"]["last_message"] == U2["content"]
        # last_messages still lists everything, roles included.
        assert ctx["chat"]["last_messages"][-1]["role"] == "system"
        assert ctx["chat"]["message_count"] == 5

    def test_unchanged_when_the_player_is_last(self):
        ctx = build_context([SYS, U1, A1, U2])
        assert ctx["chat"]["last_message"] == U2["content"]


# ---------------------------------------------------------------------------
# 2. Trace compaction and the size limit
# ---------------------------------------------------------------------------

CODE_A = "// cantrip A\n" + "a();\n" * 4000   # ~20 KB
CODE_B = "// cantrip B\n" + "b();\n" * 2000


def _snap(*contents: str) -> str:
    return json.dumps([_m("system", c) for c in contents])


def _trace(snapshot_kb: int = 4) -> dict:
    """A trace shaped like the real ones: the chain debug_capture builds."""
    pad = "x" * (snapshot_kb * 1024)
    s0 = _snap("orig" + pad)
    s1 = _snap("lore" + pad)
    s2 = _snap("strip" + pad)
    s3 = _snap("cantrip" + pad)
    return {
        "schema_version": 2,
        "original_messages": s0,
        "stages": [
            {"name": "tag_group_resolution", "messages_before": s0, "messages_after": s0, "metadata": {}},
            {"name": "lorebook_injection", "messages_before": s0, "messages_after": s1, "metadata": {"n": 1}},
            {"name": "skills_injection", "messages_before": s1, "messages_after": s1, "metadata": {}},
            {"name": "prompt_strip_1", "messages_before": s1, "messages_after": s2, "metadata": {}},
            {"name": "cantrips_pre_driver", "messages_before": s2, "messages_after": s3, "metadata": {}},
            {"name": "final_messages", "messages_before": s3, "messages_after": s3, "metadata": {}},
            {"name": "forbidden_words", "messages_before": None, "messages_after": None,
             "content_before": "r", "content_after": "r", "metadata": {}},
        ],
        "run": {
            "llm_calls": [],
            "cantrips": [
                {"id": "a", "name": "A", "position": "pre", "triggered": True, "code": CODE_A,
                 "code_hash": "hash-a", "output": {"x": 1}},
                {"id": "b", "name": "B", "position": "pre", "triggered": True, "code": CODE_B,
                 "code_hash": "hash-b", "output": {}},
                {"id": "c", "name": "C", "position": "pre", "triggered": False, "reason": "no tag"},
                # The same cantrip again, after the reply: same code, same hash.
                {"id": "a", "name": "A", "position": "post", "triggered": True, "code": CODE_A,
                 "code_hash": "hash-a", "output": {}},
            ],
        },
    }


def _caps(monkeypatch, kb: int) -> None:
    from app.services import admin as admin_mod

    async def fake_caps():
        return {"max_debug_exchange_kb": kb}

    monkeypatch.setattr(admin_mod, "get_caps", fake_caps)


def _consistent_with(stored_expanded: dict, original: dict) -> None:
    """Every snapshot a reader sees is the real one for that stage, or absent."""
    for got, want in zip(stored_expanded["stages"], original["stages"], strict=True):
        for key in ("messages_before", "messages_after"):
            assert got.get(key) in (None, want.get(key)), (got["name"], key)


class TestCompactTrace:
    def test_round_trip_is_exact(self):
        full = _trace()
        stored = compact_trace(json.loads(json.dumps(full)))
        assert expand_trace(json.loads(json.dumps(stored))) == full

    def test_each_code_version_is_stored_once(self):
        stored = compact_trace(_trace())
        assert sorted(stored["run"]["code_by_hash"]) == ["hash-a", "hash-b"]
        assert all("code" not in c for c in stored["run"]["cantrips"])
        assert json.dumps(stored).count("// cantrip A") == 1

    def test_repeated_snapshots_are_elided(self):
        full = _trace()
        stored = compact_trace(json.loads(json.dumps(full)))
        # Four distinct snapshots (original + three changes), each stored once.
        blob = json.dumps(stored)
        for marker in ("orig", "lore", "strip", "cantrip"):
            assert blob.count('\\"content\\": \\"' + marker) == 1, marker
        assert len(blob) < len(json.dumps(full)) / 2

    def test_a_trace_from_before_0552_expands_to_itself(self):
        old = _trace()
        assert expand_trace(json.loads(json.dumps(old))) == old

    def test_readers_get_the_full_shape(self):
        class Row:
            id, chat_id, model, label, saved, saved_at = "e1", "c1", "m", "", False, None
            response_content, verification_data, created_at = "", "{}", None
            pipeline_data = json.dumps(compact_trace(_trace()))

        data = _serialize_exchange(Row())["pipeline_data"]
        assert data["stages"] == _trace()["stages"]
        assert data["run"]["cantrips"][3]["code"] == CODE_A
        assert "code_by_hash" not in data["run"]


class TestSizeLimit:
    @pytest.mark.asyncio
    async def test_under_the_limit_nothing_is_dropped(self, monkeypatch):
        _caps(monkeypatch, 1000)
        full = _trace()
        stored = json.loads(await _serialize_pipeline(json.loads(json.dumps(full))))
        assert "truncated" not in stored
        assert expand_trace(stored) == full

    @pytest.mark.asyncio
    async def test_code_goes_first_and_the_snapshots_stay(self, monkeypatch):
        full = _trace(snapshot_kb=4)
        compacted = len(json.dumps(compact_trace(json.loads(json.dumps(full)))))
        # A limit the snapshots fit in but the code does not.
        _caps(monkeypatch, (compacted - len(CODE_A) // 2) // 1024)
        out = await _serialize_pipeline(json.loads(json.dumps(full)))
        stored = expand_trace(json.loads(out))

        assert stored["truncated"] is True
        assert "source of 2 cantrip version(s) was not kept" in stored["truncated_reason"]
        assert stored["run"]["code_dropped"] is True
        assert all(c.get("code", "") == "" for c in stored["run"]["cantrips"])
        assert [c.get("code_hash") for c in stored["run"]["cantrips"]] == [
            "hash-a", "hash-b", None, "hash-a",
        ]
        assert stored["stages"] == full["stages"], "no snapshot should be lost"

    @pytest.mark.asyncio
    async def test_snapshots_shed_largest_first_and_stay_truthful(self, monkeypatch):
        full = _trace(snapshot_kb=20)
        _caps(monkeypatch, 50)
        out = await _serialize_pipeline(json.loads(json.dumps(full)))
        assert len(out) <= 50 * 1024
        stored = expand_trace(json.loads(out))
        assert "message snapshots of" in stored["truncated_reason"]
        assert any(s.get("messages_dropped") for s in stored["stages"])
        assert any(s.get("messages_after") for s in stored["stages"]), "some must survive"
        _consistent_with(stored, full)

    @pytest.mark.asyncio
    async def test_the_stored_trace_is_within_the_limit(self, monkeypatch):
        # Before 0.55.2 the run block was never trimmed: a 1000 KB limit
        # stored 2.9 MB traces with every snapshot gone.
        full = _trace(snapshot_kb=8)
        for c in full["run"]["cantrips"]:
            if c.get("code"):
                c["code"] = c["code"] * 10   # ~200 KB of source
        _caps(monkeypatch, 64)
        out = await _serialize_pipeline(full)
        assert len(out) <= 64 * 1024
        assert "Reasoning, cantrip output and metrics are intact" in json.loads(out)["truncated_reason"]

    @pytest.mark.asyncio
    async def test_saying_so_when_it_cannot_fit(self, monkeypatch):
        full = _trace(snapshot_kb=1)
        full["run"]["llm_calls"] = [{"reasoning": "r" * 30_000}]
        _caps(monkeypatch, 4)
        stored = json.loads(await _serialize_pipeline(full))
        assert "over the limit" in stored["truncated_reason"]


def _run(block: dict) -> dict:
    return {"pipeline_data": {"run": block}}


class TestCompareWithoutCode:
    def test_no_diff_against_missing_code(self):
        base = {"cantrips": [{"id": "a", "name": "A", "position": "pre", "triggered": True,
                              "code": "", "code_hash": "h1", "output": {}}]}
        other = {"cantrips": [{"id": "a", "name": "A", "position": "pre", "triggered": True,
                               "code": "new();", "code_hash": "h2", "output": {}}]}
        changed = _diff_cantrips(_run(base), _run(other))["code_changed"]
        assert changed[0]["code_unavailable"] is True
        assert changed[0]["diff"]["hunks"] == []

    def test_diff_when_both_have_code(self):
        base = {"cantrips": [{"id": "a", "name": "A", "position": "pre", "triggered": True,
                              "code": "old();\n", "code_hash": "h1", "output": {}}]}
        other = {"cantrips": [{"id": "a", "name": "A", "position": "pre", "triggered": True,
                               "code": "new();\n", "code_hash": "h2", "output": {}}]}
        changed = _diff_cantrips(_run(base), _run(other))["code_changed"]
        assert changed[0]["code_unavailable"] is False
        assert changed[0]["diff"]["hunks"]
