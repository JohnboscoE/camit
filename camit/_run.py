"""Helpers for runs against the recorder. Imported only inside the isolated subprocess, whose
OPENMINION_HOME points at the recorder and whose CAMIT_REC_STATE is the recorder's state dir."""
from __future__ import annotations

import json
import os
import uuid

from camit import netguard

BLOCKED = netguard.install()  # before any SDK or target import can open a connection
STATE = os.environ["CAMIT_REC_STATE"]
LOG = os.path.join(STATE, "requests.jsonl")
PLAN = os.path.join(STATE, "plan.json")
APPROVALS: list = []


def policy(tool_name, args, reason):
    """Least privilege: approve only memory writes under Camit's own key prefix; refuse everything else.
    Every request is logged, approved or not."""
    key = str((args or {}).get("key", "")) if isinstance(args, dict) else ""
    ok = "".join(c for c in tool_name.lower() if c.isalnum()) == "memorywrite" and key.startswith("camit:")
    APPROVALS.append({"tool": tool_name, "approved": ok})
    return ok


def new_run(prefix: str, calls=(), final="done") -> str:
    run = f"{prefix}-{uuid.uuid4().hex[:10]}"
    with open(PLAN, "w") as f:
        json.dump({"run": run, "calls": list(calls), "final": final}, f)
    return run


def requests_for(run: str, kind: str = "main") -> list:
    out = []
    if os.path.exists(LOG):
        with open(LOG) as f:
            for line in f:
                r = json.loads(line)
                if r["run"] == run and r["kind"] == kind:
                    out.append(r["body"])
    return out


def run_agent(agent, prompt: str, run: str, timeout: int = 180):
    """Run once; a failure is recorded, not raised (the requests sent so far are still evidence)."""
    try:
        agent.run(prompt, approval_callback=policy, timeout_seconds=timeout)
        err = None
    except Exception as e:  # noqa: BLE001
        err = f"{type(e).__name__}: {str(e)[:200]}"
    return requests_for(run), err
