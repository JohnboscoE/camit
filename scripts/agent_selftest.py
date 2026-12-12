"""Plumbing test for the auditor agent, offline. A scripted stand-in (camit.recorder, not a model) plays
the auditor's model: it calls sdk_limits, audit_target and submit_summary, with priorities that include an
invented finding id; its closure judge then replaces the final reply with prose, as a real model did.
Checks: the summary survives that, the invented id is dropped by code, no approval is asked, every tool result
the model saw is intact and under the 1,200-char cap, and the report carries both facts and summary."""
import json
import os
import shutil
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
WORK = Path(os.environ.get("CAMIT_STATE", ROOT / "camit-state")).resolve() / "selftest"
JUDGE = "The audit is complete and found a truncation problem."


def main() -> int:
    if WORK.exists():
        shutil.rmtree(WORK)
    rec_dir, home = WORK / "auditor-recorder", WORK / "auditor-home"
    rec_dir.mkdir(parents=True)
    home.mkdir(parents=True)
    from camit.harness import _free_port, _openminion_bin
    port = _free_port()
    rec = subprocess.Popen([sys.executable, "-m", "camit.recorder", str(port), str(rec_dir)], cwd=ROOT,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        for _ in range(100):
            try:
                urllib.request.urlopen(f"http://127.0.0.1:{port}/v1/models", timeout=1)
                break
            except OSError:
                time.sleep(0.1)
        os.environ.update({"OPENMINION_HOME": str(home), "OPENAI_COMPATIBLE_API_KEY": "camit-recorder"})
        subprocess.run([_openminion_bin(), "setup", "--provider", "custom-openai-compatible", "--base-url",
                        f"http://127.0.0.1:{port}/v1", "--model", "camit-recorder", "--no-chat"],
                       stdin=subprocess.DEVNULL, capture_output=True, check=True, timeout=180)
        target = "examples.targets:payee_coordinator_v1"
        summary = {"headline": "The coordinator's last rule never reaches the model.",
                   "priorities": ["instructions-cut", "invented-id"],
                   "notes": "instructions-cut: 680 chars sent, 640 arrive; shorten or put the rule first."}
        plan = {"run": "auditor", "calls": [{"name": "sdk_limits", "args": {}},
                                            {"name": "audit_target", "args": {"target": target}},
                                            {"name": "submit_summary", "args": summary}],
                "final": "done", "judge_answer": JUDGE}
        (rec_dir / "plan.json").write_text(json.dumps(plan))
        os.environ["CAMIT_STATE"] = str(WORK / "state")  # keep scripted reports apart from real ones
        from camit.agent import run_audit
        out = run_audit(f"Audit {target}", timeout=600)
        tool_msgs = [m.get("content") or "" for line in open(rec_dir / "requests.jsonl")
                     for m in json.loads(line)["body"].get("messages", []) if m.get("role") == "tool"]
        report = Path(out["reports"][0]).read_text() if out["reports"] else ""
        checks = {
            "invented id dropped by code": out["dropped_priorities"] == ["invented-id"],
            "real priority kept": out["priorities"] == ["instructions-cut"],
            "no approval asked": out["approvals_requested"] == [],
            "all three tool results reached the model": len({m for m in tool_msgs}) >= 3,
            "judge replaced the final reply": JUDGE in (out["final_reply"] or ""),
            "summary survived the judge": out["summary"] == summary,
            "tool results under 1,200 chars and unmarked": all(len(json.loads(m)["outputs"]["data"]) <= 1200 and
                                                               "[truncated]" not in m for m in tool_msgs),
            "report has code facts": "instructions-cut" in report and "640 of 680" in report,
            "report has model summary + dropped id": "Summary (model)" in report and "invented-id" in report,
            "no run error": out["error"] is None,
        }
        for name, ok in checks.items():
            print(f"{'PASS' if ok else 'FAIL'}  {name}")
        print(f"stats: {out['stats']}")
        print(f"{sum(checks.values())}/{len(checks)} checks passed")
        return 0 if all(checks.values()) else 1
    finally:
        rec.terminate()


if __name__ == "__main__":
    sys.exit(main())
