"""Camit command line.

  python -m camit limits [--refresh]            measure this OpenMinion version's input-channel limits
  python -m camit audit module:factory [...]    audit agents with code only (no model); exit 1 on a high
                                                finding, 2 when no target is given
  python -m camit agent "request"               run the auditor agent on your configured provider;
                                                exit 1 if it fails or submits no summary
"""
from __future__ import annotations

import json
import os
import sys


def main(argv: list) -> int:
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__)
        return 0
    cmd, rest = argv[0], argv[1:]
    if cmd == "audit" and not rest:
        print("camit audit: no target given, so nothing was checked. Usage: python -m camit audit module:factory",
              file=sys.stderr)
        return 2
    from camit import harness
    state = os.environ.get("CAMIT_STATE", "camit-state")
    if cmd == "limits":
        r = harness.sdk_limits(state, refresh="--refresh" in rest)
        print(f"OpenMinion {r['sdk_version']}")
        for ch, v in r["limits"].items():
            size = f" {v['delivered_chars']}/{v['sent_chars']} chars" if "delivered_chars" in v else ""
            print(f"  {ch:<20} {v['status']:<13}{size}  {v.get('note', '')}")
        return 0
    if cmd == "audit":
        worst = 0
        for target in rest:
            a = harness.audit_target(state, target)
            print(f"{target}: {len(a['findings'])} finding(s), report {a['report']}")
            for f in a["findings"]:
                extra = ""
                if "delivered_chars" in f:
                    extra = (f" ({f['delivered_chars']} of {f['sent_chars']} chars arrived; lost text starts: "
                             f"\"{f['lost_excerpt'][:60]}\")")
                print(f"  {f['severity'].upper():<6} {f['id']}: {f.get('what', '')}{extra}")
                worst = max(worst, 1 if f["severity"] == "high" else 0)
        return worst
    if cmd == "agent":
        from camit.agent import run_audit
        out = run_audit(" ".join(rest))
        print(json.dumps(out, indent=1))
        return 1 if out["error"] else 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
