import json

from camit import recorder


def body(tools=(), messages=()):
    return {"tools": [{"type": "function", "function": {"name": n, "parameters": p}} for n, p in tools],
            "messages": list(messages)}


def args_of(out):
    return json.loads(out["choices"][0]["message"]["tool_calls"][0]["function"]["arguments"])


def name_of(out):
    return out["choices"][0]["message"]["tool_calls"][0]["function"]["name"]


def test_follows_plan_in_order_and_resolves_names():
    plan = {"calls": [{"name": "memory.write", "args": {"key": "camit:x"}}, {"name": "memory.search", "args": {}}]}
    b = body(tools=[("memory_write", {}), ("memory_search", {})])
    out = recorder.main_reply(b, plan)
    assert name_of(out) == "memory_write" and args_of(out) == {"key": "camit:x"}
    b["messages"].append({"role": "assistant", "tool_calls": [{"id": "1"}]})
    assert name_of(recorder.main_reply(b, plan)) == "memory_search"


def test_final_after_plan():
    b = body(messages=[{"role": "assistant", "tool_calls": [{"id": "1"}]}])
    out = recorder.main_reply(b, {"calls": [{"name": "t", "args": {}}], "final": "done"})
    assert out["choices"][0]["message"]["content"] == "done"


def test_final_dict_uses_submit_output_when_offered():
    final = {"headline": "h", "priorities": [], "notes": ""}
    out = recorder.main_reply(body(tools=[("submit_output", {})]), {"final": final})
    assert name_of(out) == "submit_output" and args_of(out) == final
    out = recorder.main_reply(body(), {"final": final})
    assert json.loads(out["choices"][0]["message"]["content"]) == final


def test_internal_calls():
    def internal(props):
        return recorder.internal_reply(body(tools=[("submit_output", {"properties": {p: {} for p in props}})]))
    assert args_of(internal(["items"]))["items"] == []
    assert args_of(internal(["time_sensitive"]))["time_sensitive"] is False
    assert args_of(internal(["remaining_work", "status"]))["status"] == "final_answer"
    judge = args_of(internal(["satisfied", "final_answer"]))
    assert judge["satisfied"] is True and judge["final_answer"] is None
    assert internal(["something_else"]) is None


def test_judge_can_replace_the_reply_when_planned():
    b = body(tools=[("submit_output", {"properties": {"satisfied": {}, "final_answer": {}}})])
    assert args_of(recorder.internal_reply(b, {"judge_answer": "rewritten"}))["final_answer"] == "rewritten"
