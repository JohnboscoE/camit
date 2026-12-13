"""Build a target agent from `module:factory`, record what it declares, run it once against the
recorder (no tool is called), and save both. Agents it can hand work to are run once each as well: OpenMinion
runs a handoff through the same `Agent.run`, so a direct run shows what that agent's model receives. Run inside the isolated subprocess:

python -m camit.target_run module:factory OUT_JSON
"""
from __future__ import annotations

import importlib
import json
import sys

from camit._run import APPROVALS, BLOCKED, new_run, requests_for, run_agent


def _user_tool_decls() -> dict:
    """Agent.tools keeps only names, so find @tool declarations in loaded user modules (not site-packages)."""
    found = {}
    for mod in list(sys.modules.values()):
        path = getattr(mod, "__file__", None) or ""
        if not path or "site-packages" in path or "dist-packages" in path:
            continue
        for obj in list(vars(mod).values()):
            decl = getattr(obj, "tool_decl", None)
            if decl is not None and getattr(decl, "name", None):
                found[decl.name] = decl
    return found


def _dummy(schema: dict) -> dict:
    """A minimal value for each required field, so a target with output_type finishes its run cleanly."""
    by_type = {"string": "", "array": [], "integer": 0, "number": 0, "boolean": False, "object": {}}
    props = schema.get("properties") or {}
    return {k: by_type.get((props.get(k) or {}).get("type"), "") for k in schema.get("required", [])}


def declared(agent) -> dict:
    decls = _user_tool_decls()
    tools, other = [], []
    for t in agent.tools or []:
        name = t if isinstance(t, str) else getattr(getattr(t, "tool_decl", None), "name", None)
        decl = decls.get(name) or getattr(t, "tool_decl", None)
        if decl is None:
            other.append(name)
            continue
        schema = decl.args_model.model_json_schema() if decl.args_model else {}
        tools.append({"name": decl.name, "description": decl.description or "",
                      "params": sorted((schema.get("properties") or {}).keys()),
                      "dangerous": bool(decl.dangerous)})
    fields, schema = [], None
    if agent.output_type is not None and hasattr(agent.output_type, "model_json_schema"):
        schema = agent.output_type.model_json_schema()
        fields = sorted((schema.get("properties") or {}).keys())
    return {"name": agent.name, "instructions": agent.instructions or "", "tools": tools,
            "builtin_tools": other, "output_fields": fields, "output_schema": schema}


def helpers_of(agent) -> list:
    """Every agent reachable through handoffs, each once, with a unique name."""
    found, seen, names, queue = [], {id(agent)}, set(), [agent]
    while queue:
        for h in getattr(queue.pop(0), "handoffs", None) or []:
            if id(h.target) in seen:
                continue
            seen.add(id(h.target))
            base = name = h.target.name or h.resolved_name()
            n = 2
            while name in names:
                name, n = f"{base}-{n}", n + 1
            names.add(name)
            found.append((name, h.target))
            queue.append(h.target)
    return found


def record(agent, prefix: str) -> dict:
    """Run one agent once and return what it declares next to what the provider received."""
    intended = declared(agent)
    final = _dummy(intended["output_schema"]) if intended["output_schema"] else "done"
    run, asked = new_run(prefix, final=final), len(APPROVALS)
    reqs, err = run_agent(agent, "Camit audit run: reply with a short final answer.", run)
    return {"intended": intended, "request": reqs[0] if reqs else None,
            "all_requests": reqs + requests_for(run, "internal"), "requests": len(reqs), "error": err,
            "approvals_requested": APPROVALS[asked:]}


def main(target: str, out_path: str) -> None:
    module, _, factory = target.partition(":")
    agent = getattr(importlib.import_module(module), factory)()
    helpers = helpers_of(agent)
    try:
        out = {"target": target, **record(agent, "target")}
        out["helpers"] = [{"name": name, **record(h, f"helper{i}")} for i, (name, h) in enumerate(helpers)]
    finally:
        for a in [h for _, h in reversed(helpers)] + [agent]:
            a.close()
    with open(out_path, "w") as f:
        json.dump({**out, "blocked_hosts": BLOCKED}, f)


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
