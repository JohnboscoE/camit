"""Pure measurement and comparison logic. No OpenMinion import, no model: every fact Camit reports
is computed here from what was declared and what the provider actually received."""
from __future__ import annotations

import json
import re

SEVERITY_ORDER = {"high": 0, "medium": 1, "info": 2}
COMPACT_LIMIT = 1000  # agent tool results must stay under OpenMinion's 1,200-char tool-output cap


def norm(name: str | None) -> str:
    return re.sub(r"[^a-z0-9]", "", (name or "").lower())


def text_of(message: dict | None) -> str:
    if not message:
        return ""
    c = message.get("content")
    return c if isinstance(c, str) else json.dumps(c)


def delivered(original: str, haystack: str, head_len: int = 40) -> int:
    """Longest prefix of `original` found contiguously in `haystack`, over every occurrence of its head."""
    if not original:
        return 0
    # Shrink the head when the delivered part is shorter than it; never below 8 chars, so a short
    # coincidental match elsewhere does not count as delivery.
    k = min(head_len, len(original))
    while k > min(8, len(original)) and haystack.find(original[:k]) < 0:
        k //= 2
    head = original[:max(k, min(8, len(original)))]
    best, start = 0, haystack.find(head)
    while start >= 0:
        n = 0
        for a, b in zip(original, haystack[start:]):
            if a != b:
                break
            n += 1
        best = max(best, n)
        if best == len(original):
            break
        start = haystack.find(head, start + 1)
    return best


def marked_after(original: str, haystack: str, got: int, window: int = 60) -> bool:
    """True when the text right after the delivered part says it was truncated."""
    if got <= 0:
        return False
    head = original[:min(40, got)]
    start = haystack.find(head)
    while start >= 0:
        if haystack[start:start + got] == original[:got]:
            return "truncated" in haystack[start + got:start + got + window].lower()
        start = haystack.find(head, start + 1)
    return False


def system_text(request: dict) -> str:
    return "\n".join(text_of(m) for m in request.get("messages", []) if m.get("role") == "system")


def sent_tools(request: dict) -> dict:
    out = {}
    for t in request.get("tools") or []:
        f = t.get("function") or {}
        out[norm(f.get("name"))] = f
    return out


def tool_message(requests: list, call_id: str, which: str = "first") -> dict | None:
    """The tool result for `call_id` in the first request that carries it, or in the last request."""
    if which == "last":
        reqs = requests[-1:]
    else:
        reqs = requests
    for r in reqs:
        for m in r.get("messages", []):
            if m.get("tool_call_id") == call_id:
                return m
    return None


def cut_finding(fid: str, severity: str, what: str, original: str, haystack: str, fix: str) -> dict | None:
    got = delivered(original, haystack)
    if got >= len(original):
        return None
    return {"id": fid, "severity": severity, "what": what, "sent_chars": len(original), "delivered_chars": got,
            "marked_for_model": marked_after(original, haystack, got) if got else False,
            "lost_excerpt": original[got:got + 120], "fix": fix}


def static_findings(intended: dict, request: dict | None, limits: dict | None = None,
                    all_requests: list | None = None) -> list:
    """Compare what the target declared with the first request the provider received."""
    limits = limits or {}
    if request is None:
        return [{"id": "no-request", "severity": "high", "what": "The target never called the audit provider "
                 "(it may pass its own config_path), so nothing could be checked.", "fix": "Build the agent "
                 "without config_path, or pass the config path Camit sets up."}]
    findings = []
    instr = intended.get("instructions") or ""
    cap = (limits.get("instructions") or {}).get("delivered_chars")
    if instr:
        f = cut_finding("instructions-cut", "high", "Agent instructions", instr, system_text(request),
                        f"Shorten the instructions to under {cap or 'the measured'} characters, or put the rules "
                        "that matter first.")
        if f:
            findings.append(f)
    tools = sent_tools(request)
    for t in intended.get("tools", []):
        s = tools.get(norm(t["name"]))
        if s is None:
            findings.append({"id": f"tool-not-offered:{t['name']}", "severity": "high",
                             "what": f"Tool {t['name']} was declared but not offered to the model.",
                             "fix": "Check the tool registration and its name."})
            continue
        if t.get("description"):
            f = cut_finding(f"tool-description-cut:{t['name']}", "medium", f"Description of tool {t['name']}",
                            t["description"], s.get("description") or "",
                            "Shorten the tool description; keep usage rules first.")
            if f:
                findings.append(f)
        sent_params = set(((s.get("parameters") or {}).get("properties") or {}).keys())
        missing = sorted(set(t.get("params", [])) - sent_params)
        if missing:
            findings.append({"id": f"tool-params-missing:{t['name']}", "severity": "high",
                             "what": f"Parameters of tool {t['name']} missing from the schema sent: {missing}",
                             "fix": "Check the tool's argument model."})
    for b in intended.get("builtin_tools", []):
        if norm(b) not in tools:
            findings.append({"id": f"tool-not-offered:{b}", "severity": "high",
                             "what": f"Built-in tool {b} was requested but not offered to the model.",
                             "fix": "Check the built-in tool name."})
    fields = intended.get("output_fields") or []
    if fields:
        # only what the framework wrote for the model: tool schemas and system/user messages, never replayed
        # assistant or tool turns (the recorder's own placeholder reply contains the field names)
        reqs = all_requests if all_requests is not None else [request]
        everything = json.dumps([[r.get('tools'), [m for m in r.get('messages', [])
                                                   if m.get('role') in ('system', 'user', 'developer')]]
                                 for r in reqs])
        sent = [f for f in fields if f'\\"{f}\\"' in everything or f'"{f}"' in everything]
        missing = [f for f in fields if f not in sent]
        if sent and missing:
            required = (intended.get("output_schema") or {}).get("required", fields)
            findings.append({"id": "output-schema-partial",
                             "severity": "high" if set(missing) & set(required) else "medium",
                             "what": f"output_type fields {missing} appear in no request of the run, though "
                                     f"{sent} do: the model is told only part of the reply format.",
                             "fix": "Name every output_type field, in quotes, in the JSON reply format given in "
                                    "the instructions (within the instructions limit)."})
        if not sent:
            findings.append({"id": "output-schema-not-sent", "severity": "high",
                             "what": f"output_type fields {fields} appear in no request of the run: the model is "
                                     "never told the reply format it is validated against.",
                             "fix": "Describe the exact JSON reply format in the instructions (within the "
                                    "instructions limit), or validate the reply yourself."})
    findings += exposure_findings(intended, limits)
    return by_severity(findings)


def by_severity(findings: list) -> list:
    return sorted(findings, key=lambda f: (SEVERITY_ORDER[f["severity"]], f["id"]))


def helper_findings(raw: dict, limits: dict) -> list:
    """The same checks for every agent the target can hand work to; ids end with the helper's name."""
    out = []
    for h in raw.get("helpers") or []:
        found = static_findings(h["intended"], h["request"], limits, h.get("all_requests"))
        for f in found + run_findings(h):
            if f["id"].startswith("exposure-"):
                continue  # general limits of this version, already listed once for the target
            out.append({**f, "id": f"{f['id']}:{h['name']}", "what": f"Helper agent {h['name']}: {f['what']}"})
    return out


def run_findings(raw: dict) -> list:
    """What happened during the audit run itself: it failed, left the sandbox, or asked for approval."""
    out = []
    if raw.get("error"):
        out.append({"id": "run-failed", "severity": "high",
                    "what": f"The audit run stopped with an error, so this audit is incomplete: {raw['error']}",
                    "fix": "Fix the error and audit again; only requests sent before it were checked."})
    if raw.get("blocked_hosts"):
        out.append({"id": "network-blocked", "severity": "medium",
                    "what": f"The target tried to reach {raw['blocked_hosts']} during the audit; Camit blocked it.",
                    "fix": "If this is a model provider, build the agent without config_path so Camit's recorder "
                           "is used; otherwise check why the agent connects there."})
    if raw.get("approvals_requested"):
        asked = sorted({a["tool"] for a in raw["approvals_requested"]})
        out.append({"id": "approval-requested", "severity": "medium",
                    "what": f"A run that calls no tool asked for approval: {asked}",
                    "fix": "Check tool scopes; a run that calls no tool should not need approval."})
    return out


def exposure_findings(intended: dict, limits: dict) -> list:
    """Limits measured on this SDK version that apply to how the target is built."""
    out = []
    tr = limits.get("tool_result") or {}
    if intended.get("tools") and tr.get("status") == "cut":
        out.append({"id": "exposure-tool-result-cap", "severity": "info",
                    "what": f"Any tool output longer than {tr['delivered_chars']} characters reaches the model cut"
                            f"{' (marked)' if tr.get('marked_for_model') else ' (unmarked)'}.",
                    "fix": f"Keep tool outputs under {tr['delivered_chars']} characters; save long results to a "
                           "file and return a short summary."})
    mem = limits.get("memory_object") or {}
    if any(norm(b) == "memorywrite" for b in intended.get("builtin_tools", [])) and mem.get("status") == "lost_later":
        out.append({"id": "exposure-memory-object", "severity": "medium",
                    "what": "Recalled memory with object content can turn into [TRUNCATED] later in the same turn, when "
                            "OpenMinion rebuilds the conversation from stored events.",
                    "fix": "Store memory content as a JSON string, or act on it in the step right after recall."})
    return out


def compact(target: str, findings: list, report_path: str) -> str:
    """Short JSON for the agent: ids, severity, one-line evidence and the fix; always under COMPACT_LIMIT chars.
    When space runs out, fixes go first, starting with the least severe finding, then whole findings."""
    def build(shown: int, fixes: int) -> str:
        items = []
        for i, f in enumerate(findings[:shown]):
            ev = f.get("what", "")
            if "delivered_chars" in f:
                ev = f"{f['delivered_chars']}/{f['sent_chars']} chars arrived"
            items.append({"id": f["id"], "sev": f["severity"], "ev": ev[:90],
                          **({"fix": f["fix"]} if i < fixes and f.get("fix") else {})})
        return json.dumps({"target": target, "report": report_path, "findings": items,
                           "more": len(findings) - shown})

    n = len(findings)
    for shown, fixes in [(n, k) for k in range(n, -1, -1)] + [(k, 0) for k in range(n - 1, -1, -1)]:
        body = build(shown, fixes)
        if len(body) <= COMPACT_LIMIT:
            return body
    return build(0, 0)


def valid_priorities(priorities: list, findings: list) -> tuple[list, list]:
    """Keep only finding ids that the code produced; return (kept, dropped)."""
    known = {f["id"] for f in findings}
    kept = [p for p in priorities if p in known]
    return kept, [p for p in priorities if p not in known]


def fix_coverage(fix: str, text: str) -> float:
    """Share of the fix's key words (numbers, and words of 5 letters or more) that appear in `text`."""
    words = set(re.findall(r"\d+|[a-z_]{5,}", fix.lower()))
    have = set(re.findall(r"\d+|[a-z_]{5,}", text.lower()))
    return len(words & have) / len(words) if words else 1.0


def score_run(out: dict, findings: list, targets: list) -> dict:
    """Judge one auditor run with code only. `findings` are the facts the audits produced in that run."""
    rank: dict = {}
    for f in findings:
        rank[f["id"]] = min(rank.get(f["id"], 9), SEVERITY_ORDER[f["severity"]])
    high = {f["id"]: f["fix"] for f in findings if f["severity"] == "high"}
    kept, notes = out.get("priorities") or [], (out.get("summary") or {}).get("notes") or ""
    order = [rank[p] for p in kept if p in rank]
    return {"finished without an error": not out.get("error"),
            "audited exactly the targets asked for": sorted(out.get("targets") or []) == sorted(targets),
            "listed every HIGH finding": bool(high) and set(high) <= set(kept),
            "most severe first": bool(order) and order == sorted(order),
            "invented no finding": bool(kept) and not out.get("dropped_priorities"),
            "asked for no approval": not out.get("approvals_requested"),
            "gave the specific fix for every HIGH finding":
                bool(high) and all(fix_coverage(fix, notes) >= 0.5 for fix in high.values())}


def render_markdown(target: str, findings: list, limits: dict, sdk_version: str, summary: dict | None = None) -> str:
    lines = [f"# Camit audit: `{target}`", "", f"OpenMinion {sdk_version}. Facts below are measured by code "
             "from the requests the provider received; the summary, if present, is written by the model.", ""]
    if summary:
        lines += ["## Summary (model)", "", summary.get("headline", ""), "", summary.get("notes", ""), ""]
        if summary.get("dropped"):
            lines += [f"Dropped priorities the code did not produce: {summary['dropped']}", ""]
    lines += ["## Findings (code)", ""]
    if not findings:
        lines.append("No findings.")
    for f in findings:
        lines.append(f"- **{f['severity'].upper()}** `{f['id']}`: {f.get('what', '')}")
        if "delivered_chars" in f:
            lines.append(f"  - {f['delivered_chars']} of {f['sent_chars']} characters arrived; "
                         f"marked for the model: {f['marked_for_model']}; lost text starts: \"{f['lost_excerpt']}\"")
        lines.append(f"  - Fix: {f['fix']}")
    lines += ["", "## SDK limits measured on this version", ""]
    for ch, v in sorted(limits.items()):
        if isinstance(v, dict):
            lines.append(f"- {ch}: {v.get('status')} ({v.get('note', '')})")
    return "\n".join(lines) + "\n"
