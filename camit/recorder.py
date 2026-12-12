"""Recording stand-in provider (OpenAI chat-completions API). It is not a model.

It records every request body in full, so Camit can check what the agent framework actually sent.
For the main conversation it follows a plan file (tool calls in order, then a final answer); it also
answers OpenMinion's runtime-internal structured calls (only `submit_output` offered).

Run: python -m camit.recorder PORT STATE_DIR
"""
from __future__ import annotations

import json
import os
import re
import sys
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


def norm(name: str | None) -> str:
    return re.sub(r"[^a-z0-9]", "", (name or "").lower())


def tool_names(body: dict) -> list:
    return [(t.get("function") or {}).get("name") for t in body.get("tools") or []]


def reply(message: dict, finish: str = "stop") -> dict:
    return {"id": f"rec-{time.time_ns()}", "object": "chat.completion", "created": int(time.time()),
            "model": "camit-recorder", "choices": [{"index": 0, "message": message, "finish_reason": finish}],
            "usage": {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}}


def call(name: str, args: dict, call_id: str) -> dict:
    return reply({"role": "assistant", "content": None, "tool_calls": [
        {"id": call_id, "type": "function", "function": {"name": name, "arguments": json.dumps(args)}}]},
        "tool_calls")


def submit_props(body: dict) -> set:
    for t in body.get("tools") or []:
        f = t.get("function") or {}
        if f.get("name") == "submit_output":
            return set((f.get("parameters") or {}).get("properties", {}))
    return set()


def internal_reply(body: dict, plan: dict | None = None) -> dict | None:
    """OpenMinion runtime-internal calls: memory extraction, freshness, completion status, closure judge."""
    props = submit_props(body)
    if "items" in props:
        args = {"session_id": "", "agent_id": "", "items": []}
    elif "time_sensitive" in props:
        args = {"intent": "audit", "time_sensitive": False, "needs_live_data": False, "needs_sources": False,
                "needs_exact_date": False, "reason": "recorded run", "confidence": 0.9}
    elif "remaining_work" in props:
        args = {"status": "final_answer", "reasoning": "plan finished"}
    elif "satisfied" in props:
        # final_answer stays empty by default: a JSON string here trips a known OpenMinion closure bug (#1050).
        # A plan can set judge_answer to play a judge that replaces the model's reply, as real models do (#720).
        args = {"satisfied": True, "next_action": "close", "reason": "plan finished",
                "final_answer": (plan or {}).get("judge_answer"),
                "mutation_claimed": False}
    else:
        return None
    return call("submit_output", args, f"internal_{time.time_ns()}")


def main_reply(body: dict, plan: dict) -> dict:
    names = tool_names(body)
    done = sum(len(m.get("tool_calls") or []) for m in body.get("messages", []) if m.get("role") == "assistant")
    calls = plan.get("calls", [])
    if done < len(calls):
        want = norm(calls[done]["name"])
        actual = next((n for n in names if norm(n) == want), None)
        if actual:
            return call(actual, calls[done]["args"], f"call_{done}_{want}")
    final = plan.get("final", "done")
    if isinstance(final, dict):
        if "submit_output" in names:
            return call("submit_output", final, f"call_{done}_submitoutput")
        final = json.dumps(final)
    return reply({"role": "assistant", "content": final})


def make_handler(state_dir: str):
    log_path = os.path.join(state_dir, "requests.jsonl")
    plan_path = os.path.join(state_dir, "plan.json")

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            plan = json.load(open(plan_path)) if os.path.exists(plan_path) else {}
            internal_only = tool_names(body) == ["submit_output"]
            out = (internal_reply(body, plan) if internal_only else None) or main_reply(body, plan)
            with open(log_path, "a") as f:
                f.write(json.dumps({"run": plan.get("run"), "kind": "internal" if internal_only else "main",
                                    "body": body}) + "\n")
            data = json.dumps(out).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            data = json.dumps({"object": "list", "data": [{"id": "camit-recorder", "object": "model"}]}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *args):
            pass

    return Handler


if __name__ == "__main__":
    port, state = int(sys.argv[1]), sys.argv[2]
    os.makedirs(state, exist_ok=True)
    ThreadingHTTPServer(("127.0.0.1", port), make_handler(state)).serve_forever()
