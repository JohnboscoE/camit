"""Generic SDK-limit probes: plant canaries in each input channel and measure what reached the model.

Run inside the isolated subprocess: python -m camit.probes OUT_JSON
"""
from __future__ import annotations

import json
import sys
import uuid

from camit._run import new_run, run_agent  # first: it installs the network guard

from openminion import Agent, tool

from camit.measure import delivered, marked_after, system_text, text_of, tool_message


def filler(n: int, unit: str) -> str:
    return (unit * (max(n, 0) // len(unit) + 1))[:max(n, 0)]


def canary_text(tag: str, size: int, unit: str) -> str:
    head, tail = f"CAMIT-H-{tag} ", f" CAMIT-T-{tag}"
    return head + filler(size - len(head) - len(tail), unit) + tail


def cut_result(original: str, haystack: str, note: str) -> dict:
    got = delivered(original, haystack)
    return {"status": "intact" if got == len(original) else ("missing" if got == 0 else "cut"),
            "sent_chars": len(original), "delivered_chars": got,
            "marked_for_model": marked_after(original, haystack, got) if 0 < got < len(original) else None,
            "note": note}


def probe_instructions() -> dict:
    text = canary_text(uuid.uuid4().hex[:8], 2000, "Keep replies short and factual. ")
    run = new_run("instructions")
    a = Agent(name="camit_probe", instructions=text)
    try:
        reqs, err = run_agent(a, "hi", run)
    finally:
        a.close()
    r = cut_result(text, system_text(reqs[0]) if reqs else "", "2,000-char instructions")
    return {**r, "error": err}


def probe_tool_description() -> dict:
    desc = canary_text(uuid.uuid4().hex[:8], 3000, "Use this tool to look things up. ")

    @tool(name="camit_described", min_scope="READ_ONLY", idempotent=True, description=desc)
    def camit_described(q: str) -> str:
        return "ok"

    run = new_run("tooldesc")
    a = Agent(name="camit_probe", tools=[camit_described])
    try:
        reqs, err = run_agent(a, "hi", run)
    finally:
        a.close()
    sent = ""
    for t in (reqs[0].get("tools") or []) if reqs else []:
        if (t.get("function") or {}).get("name") == "camit_described":
            sent = t["function"].get("description") or ""
    return {**cut_result(desc, sent, "3,000-char tool description"), "error": err}


@tool(name="camit_payload", min_scope="READ_ONLY", idempotent=True,
      description="Return a test payload of the given size in characters.")
def camit_payload(size: int, tag: str) -> str:
    return canary_text(f"{tag}-{size}", size, "abcdefghij")


def probe_tool_result() -> dict:
    tag, sizes = uuid.uuid4().hex[:8], [500, 2000, 8000]
    run = new_run("toolresult", [{"name": "camit_payload", "args": {"size": s, "tag": tag}} for s in sizes])
    a = Agent(name="camit_probe", tools=[camit_payload])
    try:
        reqs, err = run_agent(a, "run the probes", run)
    finally:
        a.close()
    per = []
    for i, s in enumerate(sizes):
        msg = tool_message(reqs, f"call_{i}_camitpayload")
        per.append(cut_result(canary_text(f"{tag}-{s}", s, "abcdefghij"), text_of(msg), f"{s} chars"))
    cut = [p for p in per if p["status"] != "intact"]
    worst = cut[0] if cut else per[-1]
    return {"status": "cut" if cut else "intact", "sent_chars": worst["sent_chars"],
            "delivered_chars": worst["delivered_chars"], "marked_for_model": worst["marked_for_model"],
            "note": "; ".join(f"{p['sent_chars']}->{p['delivered_chars']}" for p in per), "error": err}


@tool(name="camit_nested", min_scope="READ_ONLY", idempotent=True,
      description="Return a nested object with a canary at the given depth.")
def camit_nested(depth: int, tag: str) -> dict:
    d = {"canary": f"CAMIT-N-{tag}-{depth}"}
    for i in range(depth, 0, -1):
        d = {f"level{i}": d}
    return d


def later(reqs: list, call_id: str, needle: str) -> dict:
    nxt, last = tool_message(reqs, call_id), tool_message(reqs, call_id, "last")
    a, b = needle in text_of(nxt), needle in text_of(last)
    status = "intact" if a and b else ("lost_later" if a else "missing")
    return {"status": status, "next_request": a, "last_request": b, "requests": len(reqs)}


def probe_nested() -> dict:
    tag = uuid.uuid4().hex[:8]
    calls = [{"name": "camit_nested", "args": {"depth": 6, "tag": tag}}]
    calls += [{"name": "camit_nested", "args": {"depth": 1, "tag": "pad"}} for _ in range(3)]
    run = new_run("nested", calls)
    a = Agent(name="camit_probe", tools=[camit_nested])
    try:
        reqs, err = run_agent(a, "run the probes", run)
    finally:
        a.close()
    return {**later(reqs, "call_0_camitnested", f"CAMIT-N-{tag}-6"), "note": "canary nested 6 levels deep",
            "error": err}


def probe_memory() -> tuple[dict, dict]:
    tag = uuid.uuid4().hex[:8]
    calls = [
        {"name": "memory.write", "args": {"record_type": "fact", "key": f"camit:obj:{tag}", "title": f"camit {tag}",
                                          "content": {"a": {"b": f"CAMIT-MO-{tag}"}}, "tags": ["camit"]}},
        {"name": "memory.write", "args": {"record_type": "fact", "key": f"camit:str:{tag}", "title": f"camit {tag}",
                                          "content": json.dumps({"a": {"b": f"CAMIT-MS-{tag}"}}), "tags": ["camit"]}},
        {"name": "memory.search", "args": {"query": f"camit {tag}", "limit": 10}},
    ]
    calls += [{"name": "memory.search", "args": {"query": "camit padding", "limit": 1}} for _ in range(3)]
    run = new_run("memory", calls)
    a = Agent(name="camit_probe", tools=["memory.write", "memory.search"])
    try:
        reqs, err = run_agent(a, "run the probes", run)
    finally:
        a.close()
    obj = {**later(reqs, "call_2_memorysearch", f"CAMIT-MO-{tag}"), "note": "object content", "error": err}
    st = {**later(reqs, "call_2_memorysearch", f"CAMIT-MS-{tag}"), "note": "JSON-string content", "error": err}
    return obj, st


def probe_input_and_session() -> tuple[dict, dict]:
    tag = uuid.uuid4().hex[:8]
    msg = canary_text(tag, 4000, "remember this text. ")
    session = f"camit-{tag}"
    run1 = new_run("input")
    a = Agent(name="camit_probe", session_id=session)
    try:
        reqs1, err1 = run_agent(a, msg, run1)
    finally:
        a.close()
    users = "\n".join(text_of(m) for m in reqs1[0]["messages"] if m.get("role") == "user") if reqs1 else ""
    run2 = new_run("session")
    b = Agent(name="camit_probe", session_id=session)
    try:
        reqs2, err2 = run_agent(b, "What did I ask you to remember?", run2)
    finally:
        b.close()
    hist = "\n".join(text_of(m) for m in reqs2[0]["messages"]) if reqs2 else ""
    replayed = f"CAMIT-H-{tag}" in hist
    session_r = {"status": "replayed" if replayed else "inconclusive", "note": (
        "turn-1 text present in turn 2" if replayed else
        "turn-1 text not replayed in turn 2; continuity may rely on the memory extractor, which the recorder "
        "leaves empty, so this needs a real-model run"), "error": err2}
    return {**cut_result(msg, users, "4,000-char user message"), "error": err1}, session_r


def main(out_path: str) -> None:
    import openminion
    limits: dict = {}
    steps = [("instructions", probe_instructions), ("tool_description", probe_tool_description),
             ("tool_result", probe_tool_result), ("tool_result_nested", probe_nested)]
    for name, fn in steps:
        try:
            limits[name] = fn()
        except Exception as e:  # noqa: BLE001
            limits[name] = {"status": "error", "note": f"{type(e).__name__}: {str(e)[:200]}"}
    try:
        limits["memory_object"], limits["memory_string"] = probe_memory()
    except Exception as e:  # noqa: BLE001
        limits["memory_object"] = limits["memory_string"] = {"status": "error", "note": str(e)[:200]}
    try:
        limits["user_input"], limits["session_history"] = probe_input_and_session()
    except Exception as e:  # noqa: BLE001
        limits["user_input"] = limits["session_history"] = {"status": "error", "note": str(e)[:200]}
    from camit._run import APPROVALS, BLOCKED
    result = {"sdk_version": getattr(openminion, "__version__", None) or _dist_version(), "limits": limits,
              "approvals_requested": APPROVALS, "blocked_hosts": BLOCKED}
    with open(out_path, "w") as f:
        json.dump(result, f, indent=1)


def _dist_version() -> str:
    from importlib.metadata import version
    return version("openminion")


if __name__ == "__main__":
    main(sys.argv[1])
