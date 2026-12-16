"""Controls for stored tool results that keep plain values and list what was cut (#1126)."""

import json
from pathlib import Path
from types import SimpleNamespace as NS

import pytest

from openminion.modules.brain.adapters.session.runtime import SessctlAdapter
from openminion.modules.brain.loop.tools.transcript import (
    persist_requested_tool_calls,
    persist_terminal_tool_result,
    replay_tool_messages,
)
from openminion.modules.brain.schemas import ActionResult
from openminion.modules.llm.providers.message_payloads import _messages_openai_like
from openminion.modules.llm.schemas import LLMRequest, ToolCall
from openminion.modules.session.storage import event_writes
from openminion.modules.session.storage.event_writes import _canonical_tool_payload
from openminion.modules.session.storage.sqlite_store import SQLiteSessionStore

SECRET = "sk-fixture-1234567890abcdef"


def _city(value: str) -> dict:
    """A memory.search result whose plain value sits at depth 6 of the stored output."""
    return {"results": [{"record": {"content": {"city": value}, "key": "k"}}]}


# What `dev` at 6a5726a stores for _city(any value): the value is lost, so every
# value gives this same payload.
OLD_STORED_OUTPUT = {
    "outputs": {
        "results": [{"record": {"content": {"city": "[TRUNCATED]"}, "key": "k"}}]
    },
    "summary": "found",
}


def _deep(value, levels: int, key: str = "a"):
    for _ in range(levels):
        value = {key: value}
    return value


class _Session:
    def __init__(self, db: Path):
        self.db = db
        self.store = SQLiteSessionStore(db)
        self.api = SessctlAdapter(self.store)
        self.sid = self.store.create_session(initial_agent_id="a", profile_version="p")
        self.call = ToolCall(id="call-1", name="memory.search", arguments={"q": "x"})
        self.loop_state = NS(scratchpad={})
        self.ctx = NS(session_api=self.api, state=NS(session_id=self.sid))
        persist_requested_tool_calls(
            self.ctx,
            loop_state=self.loop_state,
            turn_scope_id="turn-1",
            tool_calls=[self.call],
        )

    def complete(self, outputs) -> None:
        persist_terminal_tool_result(
            self.ctx,
            loop_state=self.loop_state,
            turn_scope_id="turn-1",
            tool_call=self.call,
            action_result=ActionResult(
                command_id="call-1", status="success", summary="found", outputs=outputs
            ),
        )

    def payloads(self) -> list[dict]:
        return [e["payload"] for e in self.store.get_replay_events(self.sid)]

    def completed(self) -> dict:
        return self.payloads()[-1]

    def wire(self) -> dict:
        messages = replay_tool_messages(self.api, self.sid)
        request = LLMRequest(messages=messages)
        tool = [
            m
            for m in _messages_openai_like(request, include_fallback_instruction=False)
            if m["role"] == "tool"
        ]
        return {
            "status": [m.tool_status for m in messages if m.role == "tool"],
            "id": tool[0]["tool_call_id"],
            "content": json.loads(tool[0]["content"]),
        }


@pytest.fixture
def session(tmp_path):
    opened = _Session(tmp_path / "s.db")
    yield opened
    opened.store.close()


# The collision: an old row cannot tell which value it came from.


@pytest.mark.parametrize("value", ["Lagos", "Abuja"])
def test_old_row_then_new_writer_is_a_conflict_for_any_value(
    session, monkeypatch, value
):
    with monkeypatch.context() as old_writer:
        old_writer.setattr(
            event_writes,
            "_bounded_tool_value",
            lambda output, **_: OLD_STORED_OUTPUT if "outputs" in output else output,
        )
        session.complete(_city("Lagos"))
    stored = session.payloads()
    assert stored[-1]["output"] == OLD_STORED_OUTPUT and "truncation" not in stored[-1]

    with pytest.raises(ValueError, match="idempotency conflict"):
        session.complete(_city(value))
    assert session.payloads() == stored  # nothing rewritten, nothing added


def test_new_rows_keep_different_values_apart(session):
    session.complete(_city("Lagos"))
    stored = session.payloads()
    session.complete(_city("Lagos"))
    assert session.payloads() == stored
    with pytest.raises(ValueError, match="idempotency conflict"):
        session.complete(_city("Abuja"))
    assert session.payloads() == stored


# Plain values, the listed cuts, reopen and the replayed tool message.


def test_plain_value_at_depth_six_is_kept_and_nothing_is_listed(session):
    session.complete(_city("Lagos"))
    assert session.completed()["output"]["outputs"] == _city("Lagos")
    assert "truncation" not in session.completed()
    wire = session.wire()
    assert wire["content"]["outputs"] == _city("Lagos")
    assert "truncation" not in wire["content"]


def test_cut_object_is_listed_and_replayed_after_reopen(session):
    session.complete({"results": [{"record": {"content": {"a": {"b": "V"}}}}]})
    before = session.wire()
    session.store.close()
    session.store = SQLiteSessionStore(session.db)
    session.api = SessctlAdapter(session.store)
    after = session.wire()
    assert after == before
    assert after["id"] == "call-1" and after["status"] == ["success"]
    assert after["content"]["truncation"] == {
        "truncated": True,
        "field_count": 1,
        "fields": [
            {
                "path": "outputs.results[0].record.content.a",
                "kind": "depth",
                "kept": 0,
                "total": 1,
            }
        ],
    }


# Bounds.


def test_cut_list_holds_at_most_16_entries_while_it_is_collected(session, monkeypatch):
    held = []
    record = event_writes._record_cut

    def watch(cuts, *args):
        record(cuts, *args)
        if cuts is not None:
            held.append(len(cuts.fields))

    monkeypatch.setattr(event_writes, "_record_cut", watch)
    session.complete(
        {f"k{i}": _deep({"x": 1}, 5) for i in range(40)} | {"t": "x" * 5000}
    )
    truncation = session.completed()["truncation"]
    assert len(held) == 41 and max(held) == 16
    assert truncation["field_count"] == 41 and len(truncation["fields"]) == 16
    assert truncation["omitted_fields"] == 25


@pytest.mark.parametrize(
    ("outputs", "kind", "kept", "total"),
    [
        ({"items": list(range(60))}, "sequence", 50, 60),
        ({"m": {f"k{i}": i for i in range(60)}}, "mapping", 50, 60),
        ({"t": "x" * 5000}, "string", 4096, 5000),
    ],
)
def test_existing_limits_are_unchanged_and_listed(session, outputs, kind, kept, total):
    session.complete(outputs)
    (field,) = session.completed()["truncation"]["fields"]
    assert (field["kind"], field["kept"], field["total"]) == (kind, kept, total)


def test_listed_paths_are_shortened_and_bounded(session):
    long = "L" * 300
    session.complete({f"k{i}": _deep({"z": {"y": 1}}, 3, long) for i in range(20)})
    fields = session.completed()["truncation"]["fields"]
    short = f"{'L' * 64}..."
    assert len(fields) == 16
    assert fields[0]["path"] == f"outputs.k0.{short}.{short}.{short}.z"
    # At most 6 segments of at most 67 characters, joined by 5 dots.
    assert max(len(field["path"]) for field in fields) <= 6 * 67 + 5


# Redaction and what a caller can supply.


@pytest.mark.parametrize("levels", [3, 4, 5, 6, 7])
def test_secrets_never_reach_the_event_replay_or_paths(session, levels):
    session.complete(
        _deep({"api_key": SECRET, "note": f"key={SECRET}", "plain": "keep"}, levels)
    )
    stored = json.dumps(session.completed())
    replayed = json.dumps(session.wire())
    assert SECRET not in stored and SECRET not in replayed


def test_secret_shaped_key_is_redacted_in_listed_paths(session):
    session.complete({"c": {f"{SECRET}-key": _deep({"y": 1}, 4)}})
    listed = json.dumps(session.completed()["truncation"])
    assert "outputs.c." in listed and SECRET not in listed


def test_caller_supplied_truncation_is_dropped():
    payload = _canonical_tool_payload(
        event_type="tool.call.completed",
        payload={
            "schema_version": 1,
            "turn_scope_id": "t",
            "call_id": "c",
            "status": "success",
            "output": {"a": 1},
            "truncation": {"fields": ["fake"]},
        },
    )
    assert "truncation" not in payload
