"""End-to-end against the installed OpenMinion, through the isolated harness (no model, no network).
Slow (~30 s). Run with: CAMIT_INTEGRATION=1 pytest tests/test_integration.py"""
import os

import pytest

from camit import harness

pytestmark = pytest.mark.skipif(os.environ.get("CAMIT_INTEGRATION") != "1", reason="set CAMIT_INTEGRATION=1")


@pytest.fixture(scope="module")
def state(tmp_path_factory):
    return tmp_path_factory.mktemp("camit-state")


@pytest.fixture(scope="module")
def limits(state):
    return harness.sdk_limits(state, refresh=True)


def test_limits_structure(limits):
    expected = {"instructions", "tool_description", "tool_result", "tool_result_nested", "memory_object",
                "memory_string", "user_input", "session_history"}
    assert expected <= set(limits["limits"])
    assert all(v.get("status") != "error" for v in limits["limits"].values())
    assert all(a["approved"] for a in limits["approvals_requested"])  # only Camit's own memory writes


@pytest.mark.skipif(harness.sdk_version() != "0.1.26", reason="pinned values are for openminion 0.1.26")
def test_measured_values_0_1_26(limits):
    lim = limits["limits"]
    assert (lim["instructions"]["status"], lim["instructions"]["delivered_chars"]) == ("cut", 640)
    assert lim["instructions"]["marked_for_model"] is True
    assert (lim["tool_result"]["status"], lim["tool_result"]["delivered_chars"]) == ("cut", 1200)
    assert lim["tool_description"]["status"] == "intact"
    assert lim["memory_object"]["status"] == "lost_later"
    assert lim["memory_string"]["status"] == "intact"
    assert lim["user_input"]["status"] == "intact"


def ids(state, target):
    return {f["id"] for f in harness.audit_target(state, target)["findings"]}


def test_example_targets(state, limits):
    assert ids(state, "examples.targets:payee_coordinator_v1") == {
        "instructions-cut", "exposure-memory-object", "exposure-tool-result-cap"}
    assert ids(state, "examples.targets:support_ok") == {"output-schema-not-sent", "exposure-tool-result-cap"}
    assert ids(state, "examples.targets:long_tool_doc") == {"exposure-tool-result-cap"}


def test_fixed_coordinator_has_no_high_finding(state, limits):
    assert ids(state, "examples.targets:payee_coordinator_v2") == {"exposure-memory-object", "exposure-tool-result-cap"}


def test_helper_agent_instructions_are_audited_too(state, limits):
    found = {f["id"]: f for f in harness.audit_target(state, "examples.targets:support_team")["findings"]}
    cut = found["instructions-cut:refund_helper"]
    assert (cut["severity"], cut["delivered_chars"], cut["sent_chars"]) == ("high", 640, 697)
    assert "never approve" in cut["lost_excerpt"]
    assert "instructions-cut" not in found  # the coordinator itself is fine


def test_failed_run_and_network_attempt_are_reported(state, limits):
    found = {f["id"]: f for f in harness.audit_target(state, "tests.bad_target:leaves_the_sandbox")["findings"]}
    assert "192.0.2.1" in found["network-blocked"]["what"]
    assert found["run-failed"]["severity"] == "high"


def test_camit_audits_itself_clean(state, limits):
    found = harness.audit_target(state, "camit.agent:make_auditor")["findings"]
    assert not [f for f in found if f["severity"] == "high"]


def test_lost_text_is_exact(state, limits):
    cut = [f for f in harness.audit_target(state, "examples.targets:payee_coordinator_v1")["findings"]
           if f["id"] == "instructions-cut"][0]
    assert (cut["delivered_chars"], cut["sent_chars"]) == (640, 680)
    assert cut["lost_excerpt"].endswith("else BLOCK.")


def test_submit_summary_needs_an_audit_and_counts_dropped_ids(monkeypatch):
    import json

    from camit import agent
    monkeypatch.setattr(agent, "AUDITS", {})
    monkeypatch.setattr(agent, "SUMMARIES", [])
    assert json.loads(agent.submit_summary("h", [], "n"))["accepted"] is False and agent.SUMMARIES == []
    agent.AUDITS["m:f"] = {"findings": [{"id": "instructions-cut"}]}
    out = json.loads(agent.submit_summary("h", ["instructions-cut", "invented"], "n"))
    assert out == {"accepted": True, "kept": 1, "dropped": 1} and len(agent.SUMMARIES) == 1


def test_auditor_instructions_fit_the_measured_limit(limits):
    from camit.agent import INSTRUCTIONS
    assert len(INSTRUCTIONS) < limits["limits"]["instructions"]["delivered_chars"]
