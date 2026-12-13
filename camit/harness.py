"""Runs probes and target audits in isolation: a private recorder, a private OpenMinion home, a minimal
environment with no real provider keys, and a guard that blocks non-loopback connections (netguard.py)."""
from __future__ import annotations

import json
import os
import shutil
import socket
import subprocess
import sys
import time
import urllib.request
from importlib.metadata import version
from pathlib import Path

from camit import measure

PKG_ROOT = Path(__file__).resolve().parents[1]
RECORDER_KEY = "camit-recorder"  # placeholder key for the local recorder, not a secret


def sdk_version() -> str:
    return version("openminion")


def _free_port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def _openminion_bin() -> str:
    cand = Path(sys.executable).parent / "openminion"
    return str(cand) if cand.exists() else (shutil.which("openminion") or "openminion")


class Harness:
    def __init__(self, state_dir: str | Path):
        self.state = Path(state_dir).resolve()
        self.rec_state = self.state / "recorder"
        self.home = self.state / "omhome"
        self.port = None
        self.proc = None

    def __enter__(self):
        self.rec_state.mkdir(parents=True, exist_ok=True)
        self.home.mkdir(parents=True, exist_ok=True)
        self.port = _free_port()
        self.proc = subprocess.Popen([sys.executable, "-m", "camit.recorder", str(self.port), str(self.rec_state)],
                                     env=self._env(), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        for _ in range(100):
            try:
                urllib.request.urlopen(f"http://127.0.0.1:{self.port}/v1/models", timeout=1)
                break
            except OSError:
                time.sleep(0.1)
        else:
            raise RuntimeError("recorder did not start")
        self._setup()
        return self

    def __exit__(self, *exc):
        if self.proc:
            self.proc.terminate()
            self.proc.wait(timeout=10)

    def _env(self) -> dict:
        env = {k: os.environ[k] for k in ("PATH", "HOME", "LANG", "LC_ALL", "TMPDIR", "SYSTEMROOT")
               if k in os.environ}
        extra = [str(PKG_ROOT), os.getcwd()] + [p for p in os.environ.get("PYTHONPATH", "").split(os.pathsep) if p]
        env.update({"OPENMINION_HOME": str(self.home), "CAMIT_REC_STATE": str(self.rec_state),
                    "OPENAI_COMPATIBLE_API_KEY": RECORDER_KEY, "PYTHONWARNINGS": "ignore",
                    "PYTHONPATH": os.pathsep.join(extra)})
        return env

    def _setup(self) -> None:
        # The base URL changes with the port, so the private home is configured on every start.
        cmd = [_openminion_bin(), "setup", "--provider", "custom-openai-compatible", "--base-url",
               f"http://127.0.0.1:{self.port}/v1", "--model", "camit-recorder", "--no-chat"]
        r = subprocess.run(cmd, env=self._env(), stdin=subprocess.DEVNULL, capture_output=True, text=True,
                           timeout=180)
        if r.returncode != 0:
            raise RuntimeError(f"openminion setup failed: {r.stderr[-500:]}")

    def run_entry(self, module: str, *args: str, timeout: int = 900) -> dict:
        out = self.state / f"{module.rsplit('.', 1)[-1]}-{time.time_ns()}.json"
        r = subprocess.run([sys.executable, "-m", module, *args, str(out)], env=self._env(), capture_output=True,
                           text=True, timeout=timeout)
        if r.returncode != 0 or not out.exists():
            raise RuntimeError(f"{module} failed: {r.stderr[-800:]}")
        return json.loads(out.read_text())


def limits_path(state_dir: str | Path) -> Path:
    return Path(state_dir) / f"limits-openminion-{sdk_version()}.json"


def sdk_limits(state_dir: str | Path, refresh: bool = False) -> dict:
    """Measure the SDK's channel limits once per OpenMinion version and cache them."""
    path = limits_path(state_dir)
    if path.exists() and not refresh:
        return json.loads(path.read_text())
    Path(state_dir).mkdir(parents=True, exist_ok=True)
    with Harness(state_dir) as h:
        result = h.run_entry("camit.probes")
    path.write_text(json.dumps(result, indent=1))
    return result


def slug(target: str) -> str:
    return "".join(c if c.isalnum() else "_" for c in target).strip("_")


def audit_target(state_dir: str | Path, target: str, summary: dict | None = None) -> dict:
    """Run the target once against the recorder and compare declared inputs with what arrived."""
    limits = sdk_limits(state_dir)
    with Harness(state_dir) as h:
        raw = h.run_entry("camit.target_run", target)
    findings = measure.static_findings(raw["intended"], raw["request"], limits["limits"],
                                      raw.get("all_requests"))
    findings = measure.by_severity(findings + measure.run_findings(raw)
                                   + measure.helper_findings(raw, limits["limits"]))
    reports = Path(state_dir) / "reports"
    reports.mkdir(parents=True, exist_ok=True)
    md_path = reports / f"{slug(target)}.md"
    data = {"target": target, "sdk_version": limits["sdk_version"], "findings": findings,
            "intended": raw["intended"], "run_error": raw.get("error"), "requests": raw.get("requests")}
    (reports / f"{slug(target)}.json").write_text(json.dumps(data, indent=1))
    md_path.write_text(measure.render_markdown(target, findings, limits["limits"], limits["sdk_version"], summary))
    return {**data, "report": str(md_path)}
