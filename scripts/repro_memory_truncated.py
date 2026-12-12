# pip install openminion==0.1.26 ; python repro_c.py   (Linux; local fake provider, no API key)
import json, os, subprocess, sys, tempfile, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

REQUESTS, PLAN = [], []
VERDICTS = [{"satisfied": False, "next_action": "continue", "reason": "not finished"}]  # first verdict, then "close"

def reply(message, finish="stop"):
    return {"id": f"x{time.time_ns()}", "object": "chat.completion", "created": 1, "model": "fake",
            "choices": [{"index": 0, "message": message, "finish_reason": finish}],
            "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2}}

def call(name, args):
    return reply({"role": "assistant", "content": None, "tool_calls": [{"id": f"c{time.time_ns()}", "type": "function",
                  "function": {"name": name, "arguments": json.dumps(args)}}]}, "tool_calls")

def answer(body):
    tools = {t["function"]["name"]: t["function"] for t in body.get("tools") or []}
    if set(tools) == {"submit_output"}:  # OpenMinion's internal structured calls
        props = tools["submit_output"]["parameters"].get("properties", {})
        if "satisfied" in props:
            verdict = VERDICTS.pop(0) if VERDICTS else {"satisfied": True, "next_action": "close", "reason": "x"}
            return call("submit_output", {"final_answer": None, "mutation_claimed": False, **verdict})
        if "time_sensitive" in props:
            return call("submit_output", {"intent": "x", "time_sensitive": False, "needs_live_data": False,
                        "needs_sources": False, "needs_exact_date": False, "reason": "x", "confidence": 0.9})
        if "remaining_work" in props:
            return call("submit_output", {"status": "final_answer", "reasoning": "x"})
        if "items" in props:
            return call("submit_output", {"session_id": "", "agent_id": "", "items": []})
        return call("submit_output", {"final_answer": "done"})
    REQUESTS.append(body)
    if PLAN:
        name, args = PLAN.pop(0)
        return call(next(t for t in tools if t.replace("_", ".") == name), args)
    return reply({"role": "assistant", "content": "done"})

class Handler(BaseHTTPRequestHandler):
    def send(self, obj):
        data = json.dumps(obj).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)
    def do_POST(self): self.send(answer(json.loads(self.rfile.read(int(self.headers["Content-Length"])))))
    def do_GET(self): self.send({"object": "list", "data": [{"id": "fake", "object": "model"}]})
    def log_message(self, *args): pass

server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
threading.Thread(target=server.serve_forever, daemon=True).start()
os.environ.update(OPENMINION_HOME=tempfile.mkdtemp(), OPENAI_COMPATIBLE_API_KEY="dummy")
subprocess.run([str(Path(sys.executable).parent / "openminion"), "setup", "--provider", "custom-openai-compatible",
                "--base-url", f"http://127.0.0.1:{server.server_port}/v1", "--model", "fake", "--no-chat"],
               check=True, stdout=subprocess.DEVNULL)
from openminion import Agent

def write(key, content):
    return "memory.write", {"record_type": "fact", "key": key, "title": "repro fact", "content": content}

PLAN[:] = [write("obj", {"a": {"b": "OBJECT-VALUE"}}), write("str", json.dumps({"a": {"b": "STRING-VALUE"}})),
           ("memory.search", {"query": "repro fact", "limit": 10})]
agent = Agent(name="probe", tools=["memory.write", "memory.search"])
agent.run("go", approval_callback=lambda tool, args, risk: tool.replace("_", ".") == "memory.write", timeout_seconds=200)
agent.close()

for number, body in enumerate(REQUESTS, 1):
    text = "".join(str(m["content"]) for m in body["messages"] if m["role"] == "tool" and "records" in str(m["content"]))
    if text:
        print(f"request {number}: object content: {'OBJECT-VALUE' in text}, string content: {'STRING-VALUE' in text}, "
              f"[TRUNCATED]: {'[TRUNCATED]' in text}")
        if "[TRUNCATED]" in text:
            at = text.index("[TRUNCATED]")
            print("   ", text[max(0, at - 60):at + 14])
