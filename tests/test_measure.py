import json

from camit import measure

LIMITS = {"tool_result": {"status": "cut", "delivered_chars": 1200, "marked_for_model": True},
          "memory_object": {"status": "lost_later"}, "instructions": {"status": "cut", "delivered_chars": 640}}


def req(system="", tools=(), messages=()):
    return {"messages": [{"role": "system", "content": system}, *messages],
            "tools": [{"type": "function", "function": t} for t in tools]}


def intended(**kw):
    base = {"instructions": "", "tools": [], "builtin_tools": [], "output_fields": []}
    return {**base, **kw}


# ---------- delivered / marked ----------
def test_delivered_full_and_cut():
    s = "Rule one. Rule two. Decision: else BLOCK."
    assert measure.delivered(s, "pre " + s + " post") == len(s)
    assert measure.delivered(s, "pre " + s[:20] + "\n...[truncated]") == 20


def test_delivered_takes_best_occurrence():
    s = "HEADER-0123456789-abcdefghijklmnopqrstuvwxyz-full text that matters"
    hay = s[:45] + " junk ... " + s  # a short copy first, the full one later
    assert measure.delivered(s, hay) == len(s)


def test_delivered_absent_and_empty():
    assert measure.delivered("something", "nothing here") == 0
    assert measure.delivered("", "anything") == 0


def test_marked_after():
    s = "x" * 100
    assert measure.marked_after(s, s[:60] + "\n...[truncated]", 60) is True
    assert measure.marked_after(s, s[:60] + "\nnext section", 60) is False


# ---------- static findings ----------
def test_instructions_cut_reports_lost_text():
    instr = "A" * 600 + " else BLOCK."
    f = measure.static_findings(intended(instructions=instr), req(system=instr[:600] + "\n...[truncated]"), LIMITS)
    cut = [x for x in f if x["id"] == "instructions-cut"][0]
    assert cut["delivered_chars"] == 600 and cut["lost_excerpt"] == " else BLOCK." and cut["marked_for_model"]
    assert "640" in cut["fix"]


def test_instructions_intact_no_finding():
    instr = "Answer from the docs."
    assert measure.static_findings(intended(instructions=instr), req(system="[X]\n" + instr)) == []


def test_tool_checks():
    tools = [{"name": "lookup", "description": "Look things up. Never reveal secrets.", "params": ["q", "limit"]},
             {"name": "gone", "description": "d", "params": []}]
    sent = [{"name": "lookup", "description": "Look things up.", "parameters": {"properties": {"q": {}}}}]
    ids = {x["id"] for x in measure.static_findings(intended(tools=tools, builtin_tools=["memory.search"]), req(tools=sent))}
    assert {"tool-description-cut:lookup", "tool-params-missing:lookup", "tool-not-offered:gone",
            "tool-not-offered:memory.search"} <= ids


def test_builtin_name_normalised():
    sent = [{"name": "memory_search", "description": "", "parameters": {}}]
    f = measure.static_findings(intended(builtin_tools=["memory.search"]), req(tools=sent))
    assert not any(x["id"].startswith("tool-not-offered") for x in f)


def test_output_schema_sent_and_not_sent():
    fields = ["answer", "sources"]
    schema_tool = [{"name": "submit_output", "parameters": {"properties": {"answer": {}, "sources": {}}}}]
    assert not any(x["id"] == "output-schema-not-sent"
                   for x in measure.static_findings(intended(output_fields=fields), req(tools=schema_tool)))
    r = req(system="Cite sources.")
    assert any(x["id"] == "output-schema-not-sent" for x in measure.static_findings(intended(output_fields=fields), r))


def test_output_schema_ignores_replayed_assistant_turns():
    """The recorder's own placeholder reply contains the field names; that must not count as 'sent'."""
    r = req(system="Cite sources.", messages=[{"role": "assistant", "content": json.dumps({"answer": "", "sources": []})}])
    f = measure.static_findings(intended(output_fields=["answer", "sources"]), r, all_requests=[r])
    assert any(x["id"] == "output-schema-not-sent" for x in f)


def test_output_schema_partly_sent():
    r = req(system='Reply with JSON {"answer": text}. Cite sources.')
    f = measure.static_findings(intended(output_fields=["answer", "sources"]), r)
    part = [x for x in f if x["id"] == "output-schema-partial"][0]
    assert part["severity"] == "high" and "['sources']" in part["what"]
    assert not any(x["id"] == "output-schema-not-sent" for x in f)
    optional = intended(output_fields=["answer", "sources"], output_schema={"required": ["answer"]})
    assert [x["severity"] for x in measure.static_findings(optional, r)] == ["medium"]


def test_exposure_findings_follow_limits():
    tools = [{"name": "t", "description": "d", "params": []}]
    sent = [{"name": "t", "description": "d", "parameters": {}}, {"name": "memory_write"}]
    ids = {x["id"] for x in measure.static_findings(intended(tools=tools, builtin_tools=["memory.write"]),
                                                     req(tools=sent), LIMITS)}
    assert {"exposure-tool-result-cap", "exposure-memory-object"} <= ids
    assert measure.exposure_findings(intended(tools=tools), {"tool_result": {"status": "intact"}}) == []


def test_no_request():
    assert measure.static_findings(intended(), None)[0]["id"] == "no-request"


def test_run_findings():
    assert measure.run_findings({"error": None, "blocked_hosts": [], "approvals_requested": []}) == []
    f = measure.run_findings({"error": "TimeoutError: slow", "blocked_hosts": ["api.example.com"],
                              "approvals_requested": [{"tool": "t", "approved": False}]})
    assert [(x["id"], x["severity"]) for x in f] == [
        ("run-failed", "high"), ("network-blocked", "medium"), ("approval-requested", "medium")]
    report = measure.render_markdown("m:f", f, {}, "0")
    assert "TimeoutError: slow" in report and "api.example.com" in report


def test_findings_sorted_by_severity():
    tools = [{"name": "t", "description": "d", "params": []}]
    f = measure.static_findings(intended(instructions="I" * 50, tools=tools), req(system="I" * 10, tools=[
        {"name": "t", "description": "d", "parameters": {}}]), LIMITS)
    assert [x["severity"] for x in f] == sorted([x["severity"] for x in f], key=measure.SEVERITY_ORDER.get)


# ---------- agent-facing helpers ----------
def test_compact_stays_under_limit():
    many = [{"id": f"tool-not-offered:tool_{i}", "severity": "high", "what": "x" * 200} for i in range(40)]
    out = measure.compact("pkg.mod:factory", many, "/tmp/report.md")
    body = json.loads(out)
    assert len(out) <= measure.COMPACT_LIMIT
    assert body["more"] == 40 - len(body["findings"]) and body["more"] > 0


def test_valid_priorities_drops_invented_ids():
    findings = [{"id": "instructions-cut"}, {"id": "exposure-tool-result-cap"}]
    kept, dropped = measure.valid_priorities(["instructions-cut", "made-up-id"], findings)
    assert kept == ["instructions-cut"] and dropped == ["made-up-id"]


def fixable(fid, severity="high", fix="Shorten the instructions to under 640 characters, or put the rules that matter first."):
    return {"id": fid, "severity": severity, "what": "w", "fix": fix}


def test_compact_gives_the_model_the_exact_fix():
    items = json.loads(measure.compact("m:f", [fixable("instructions-cut")], "/tmp/r.md"))["findings"]
    assert items[0]["fix"] == fixable("x")["fix"]


def test_compact_drops_the_least_severe_fix_before_any_finding():
    findings = [fixable("a", fix="A" * 500), fixable("b", "info", fix="B" * 500)]
    body = json.loads(measure.compact("m:f", findings, "/tmp/r.md"))
    assert [("fix" in f) for f in body["findings"]] == [True, False] and body["more"] == 0


def test_helper_findings_name_the_helper_and_skip_general_limits():
    text = "You are a careful helper. " + "Follow every rule below. " * 30 + "Never pay without approval."
    helper = {"name": "checker", "request": {"messages": [{"role": "system", "content": text[:640] + "\n...[truncated]"}]},
              "intended": {"instructions": text, "tools": [{"name": "t"}]}, "error": None}
    helper["request"]["tools"] = [{"function": {"name": "t"}}]
    lim = {"instructions": {"delivered_chars": 640}, "tool_result": {"status": "cut", "delivered_chars": 1200}}
    found = measure.helper_findings({"helpers": [helper]}, lim)
    assert [f["id"] for f in found] == ["instructions-cut:checker"]
    assert found[0]["what"].startswith("Helper agent checker") and found[0]["delivered_chars"] == 640
    assert measure.helper_findings({}, lim) == []


def test_a_helper_that_failed_to_run_is_reported():
    helper = {"name": "checker", "request": None, "intended": {}, "error": "boom"}
    assert {f["id"] for f in measure.helper_findings({"helpers": [helper]}, {})} == {
        "no-request:checker", "run-failed:checker"}


GOOD_RUN = {"targets": ["m:f"], "priorities": ["instructions-cut", "cap"], "dropped_priorities": [],
            "approvals_requested": [], "error": None,
            "summary": {"notes": "Shorten the instructions to under 640 characters; put rules that matter first."}}
FACTS = [fixable("instructions-cut"), fixable("cap", "info", "Keep outputs short.")]


def test_score_run_passes_a_good_run():
    assert all(measure.score_run(GOOD_RUN, FACTS, ["m:f"]).values())


def test_score_run_catches_each_kind_of_bad_run():
    def failed(**change):
        return [n for n, ok in measure.score_run({**GOOD_RUN, **change}, FACTS, ["m:f"]).items() if not ok]
    assert failed(error="x") == ["finished without an error"]
    assert failed(targets=[]) == ["audited exactly the targets asked for"]
    assert failed(priorities=["cap"]) == ["listed every HIGH finding"]
    assert failed(priorities=["cap", "instructions-cut"]) == ["most severe first"]
    assert failed(dropped_priorities=["made-up"]) == ["invented no finding"]
    assert failed(approvals_requested=["x"]) == ["asked for no approval"]
    assert failed(summary={"notes": "Fix the instructions."}) == ["gave the specific fix for every HIGH finding"]


def test_an_empty_run_passes_nothing_it_did_not_do():
    s = measure.score_run({"error": "no key"}, [], ["m:f"])
    assert [n for n, ok in s.items() if ok] == ["asked for no approval"]
