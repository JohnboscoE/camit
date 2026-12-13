"""Run the auditor agent several times on your configured real model and score every run with code.

  python scripts/real_runs.py --runs 5

Uses the provider set up in OPENMINION_HOME, so it costs a little. Every run is kept, failed ones included, in
evidence/real-runs/<date>/: one JSON file per run and a SUMMARY.md. No model judges anything here."""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from camit import harness, measure  # noqa: E402

TARGETS = ["examples.targets:payee_coordinator_v1", "examples.targets:support_ok", "examples.targets:support_team"]


def configured_model() -> str:
    """Provider and model names from the OpenMinion config; never reads or prints a key."""
    path = Path(os.environ.get("OPENMINION_HOME", Path.home())) / ".openminion" / "agents.json"
    try:
        cfg = json.loads(path.read_text())
        provider = next(iter(cfg["agents"].values()))["provider"]
        return f"{provider}: {cfg['providers'][provider]['model']}"
    except (OSError, KeyError, StopIteration, ValueError, AttributeError):
        sys.exit(f"No OpenMinion provider found in {path}. Run `openminion setup` first (README, step 5).")


def clean(text: str) -> str:
    """Remove the home folder and anything shaped like a key before a result is saved."""
    text = text.replace(str(Path.home()), "~")
    return re.sub(r"\b(sk|gsk|key)-[A-Za-z0-9_-]{12,}", "[key removed]", text)


def one_run(targets: list, state: Path, timeout: int) -> dict:
    result = state / "last_agent_run.json"
    result.unlink(missing_ok=True)
    started = time.monotonic()
    try:
        p = subprocess.run([sys.executable, "-m", "camit", "agent", "Audit " + ", ".join(targets)], cwd=ROOT,
                           env={**os.environ, "CAMIT_STATE": str(state)}, capture_output=True, text=True,
                           timeout=timeout)
        out = json.loads(result.read_text()) if result.exists() else {"error": f"no result: {p.stderr[-400:]}"}
    except subprocess.TimeoutExpired:
        out = {"error": f"stopped after {timeout} s"}
    findings = []
    for t in out.get("targets") or []:
        report = state / "reports" / f"{harness.slug(t)}.json"
        if report.exists():
            findings += json.loads(report.read_text())["findings"]
    return {"seconds": round(time.monotonic() - started), "checks": measure.score_run(out, findings, targets),
            "facts": [{k: f[k] for k in ("id", "severity", "fix")} for f in findings], "result": out}


def summary(model: str, targets: list, runs: list) -> str:
    names = list(runs[0]["checks"])
    good = sum(all(r["checks"].values()) for r in runs)
    lines = ["# Repeated real-model runs", "", f"Model: `{model}`. OpenMinion {harness.sdk_version()}. "
             f"Started {runs[0]['started']}.", "", f"Targets: {', '.join(f'`{t}`' for t in targets)}", "",
             f"**{good} of {len(runs)} runs passed every check.** Code scores the runs; no model judges them. Every run "
             "is listed, including failed ones.", "", "| Check | Passed |", "|---|---|"]
    lines += [f"| {n} | {sum(r['checks'][n] for r in runs)} of {len(runs)} |" for n in names]
    lines += ["", "| Run | Seconds | Failed checks | Error |", "|---|---|---|---|"]
    for i, r in enumerate(runs, 1):
        failed = "; ".join(n for n, ok in r["checks"].items() if not ok) or "none"
        error = str(r["result"].get("error") or "none").replace("|", "/").replace("\n", " ")[:160]
        lines.append(f"| {i} | {r['seconds']} | {failed} | {clean(error)} |")
    lines += ["", "\"Gave the specific fix\" means the model's notes contain at least half of the key words and numbers "
              "in the fix that code wrote for each HIGH finding.", ""]
    return "\n".join(lines)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--runs", type=int, default=5)
    ap.add_argument("--targets", nargs="+", default=TARGETS)
    ap.add_argument("--out", type=Path, default=ROOT / "evidence" / "real-runs")
    ap.add_argument("--timeout", type=int, default=1200, help="seconds allowed for one run")
    a = ap.parse_args()
    if a.runs < 1:
        ap.error("--runs must be 1 or more")
    model = configured_model()
    state = Path(os.environ.get("CAMIT_STATE", ROOT / "camit-state")).resolve()
    state.mkdir(parents=True, exist_ok=True)
    out = a.out / datetime.now().strftime("%Y-%m-%d-%H%M%S")
    out.mkdir(parents=True)
    print(f"Model: {model}\nMeasuring this OpenMinion version first (once, no model)...", flush=True)
    harness.sdk_limits(state)
    runs: list = []
    for i in range(1, a.runs + 1):
        started = datetime.now().astimezone().isoformat(timespec="seconds")
        r = {"started": started, **one_run(a.targets, state, a.timeout)}
        runs.append(r)
        (out / f"run-{i:02d}.json").write_text(clean(json.dumps(r, indent=1)))
        (out / "SUMMARY.md").write_text(summary(model, a.targets, runs))  # kept current if you stop early
        failed = [n for n, ok in r["checks"].items() if not ok]
        print(f"run {i}/{a.runs}: {r['seconds']} s, " + ("all checks passed" if not failed else "failed: " + "; ".join(failed)),
              flush=True)
        if len(runs) >= 2 and not any(x["result"].get("targets") for x in runs[-2:]):
            print(f"Two runs in a row audited nothing, so I stopped to save your credit. Last error: "
                  f"{clean(str(r['result'].get('error')))}")
            break
    print(f"\nSaved in {out}\n")
    print((out / "SUMMARY.md").read_text())
    return 0 if all(all(r["checks"].values()) for r in runs) else 1


if __name__ == "__main__":
    sys.exit(main())
