"""Arguments and errors across versions for #1126. One process = one OpenMinion version.

usage: x28.py write <db> <case> | x28.py again <db> <case>
cases: args (scalar at depth 6 of the arguments), err (scalar at depth 6 of the error),
       errobj (object at depth 6 of the error), errlong (5,000-character error message)
"""
import json, sys
from pathlib import Path
from types import SimpleNamespace as NS
from openminion.modules.brain.adapters.session.runtime import SessctlAdapter
from openminion.modules.brain.loop.tools.transcript import (
    persist_requested_tool_calls, persist_terminal_tool_result, replay_tool_messages)
from openminion.modules.brain.schemas import ActionError, ActionResult
from openminion.modules.llm.schemas import ToolCall
from openminion.modules.session.storage.sqlite_store import SQLiteSessionStore

cmd, db, case = sys.argv[1], Path(sys.argv[2]), sys.argv[3]
args = {"q": "x"}
if case == "args":
    args = {"a": {"b": {"c": {"d": {"e": {"f": "ARG-VALUE"}}}}}}
result = ActionResult(command_id="call-1", status="success", summary="ok", outputs={"n": 1})
if case.startswith("err"):
    details, message = {}, "failed"
    if case == "err":
        details = {"a": {"b": {"c": {"d": {"e": "ERR-VALUE"}}}}}
    elif case == "errobj":
        details = {"a": {"b": {"c": {"d": {"e": {"f": "ERR-OBJECT"}}}}}}
    else:
        message = "m" * 5000
    result = ActionResult(command_id="call-1", status="failed", summary="failed",
                          error=ActionError(code="E", message=message, details=details))
idx = db.with_suffix(".json")
store = SQLiteSessionStore(db); api = SessctlAdapter(store)
if cmd == "write":
    sid = store.create_session(initial_agent_id="a", profile_version="p"); idx.write_text(json.dumps({"sid": sid}))
else:
    sid = json.loads(idx.read_text())["sid"]
before = [e["payload"] for e in store.get_replay_events(sid)]
ctx = NS(session_api=api, state=NS(session_id=sid))
call = ToolCall(id="call-1", name="memory.search", arguments=args)
loop_state = NS(scratchpad={})
step = "requested"
try:
    persist_requested_tool_calls(ctx, loop_state=loop_state, turn_scope_id="turn-1", tool_calls=[call])
    step = "terminal"
    persist_terminal_tool_result(ctx, loop_state=loop_state, turn_scope_id="turn-1", tool_call=call, action_result=result)
    out = "accepted"
except ValueError as exc:
    out = f"{type(exc).__name__} conflict at {step}" if "idempotency conflict" in str(exc) else f"ERROR {exc}"
after = [e["payload"] for e in store.get_replay_events(sid)]
msgs = replay_tool_messages(api, sid)
store.close()
term = after[-1] if after else {}
s = lambda v: json.dumps(v, sort_keys=True)
print(f"{out}; rows {len(before)}->{len(after)}; unchanged {after == before or cmd == 'write'}")
print(f"   stored args: {s(after[0].get('sanitized_normalized_arguments'))}")
print(f"   stored terminal: {s({k: term.get(k) for k in ('status','error','truncation') if k in term})[:260]}")
print(f"   replayed args: {s(msgs[0].tool_calls[0].arguments)}; replayed tool: {[m.content[:200] for m in msgs if m.role=='tool']}")
