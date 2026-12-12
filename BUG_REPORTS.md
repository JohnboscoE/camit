# Draft OpenMinion issues (found while building Camit)

Rules for filing (hackathon bug bonus):
1. Search github.com/openminion/openminion/issues for each one right before filing. Tracker searched by keyword
   through the GitHub API on 2026-12-12: no matching report found for A, B or C. **D is already #853: do not
   file it.** The closure-judge problem below is already #720: comment there, do not open an issue.
2. File the issue, wait for the team to acknowledge it and confirm a fix is in scope, then open a fix PR
   against `dev` and link both in the submission.
3. Only A has a tested fix (`upstream/`). B and C are issue-only for now.

Environment: openminion 0.1.26 (PyPI), Ubuntu 24.04, provider `custom-openai-compatible`, default SQLite
storage. A, B and C were first seen on 2026-12-11 (Python 3.12) and reproduced again on 2026-12-12
(Python 3.13).

---

## A. Every Agent run snapshots policy.db and the authored-tools store, even at schema head; `.bak` grows without bound

**Repro**
```bash
export OPENMINION_HOME=$(mktemp -d)
openminion setup --provider <any> --model <model> --no-chat
D=$OPENMINION_HOME/.openminion
ls $D/policy/policy.db.bak | wc -l
python -c "from openminion import Agent; a=Agent(name='probe'); a.run('hi'); a.close()"
ls $D/policy/policy.db.bak | wc -l           # +1
ls $D/authored_tools/store.sqlite.bak | wc -l   # +1 as well
```

**Expected**: a snapshot only when a migration is actually applied.
**Actual**: one full snapshot per run per database. Every file carries the same head, e.g.
`20261211T202232420065Z-0-0002_blockchain_confirmations.sqlite`, so nothing was pending. Observed 36
snapshots per directory (~3.6 MB + ~2.1 MB) after about 20 minutes of testing; no pruning observed.
A bare `APIRuntime.from_config_path(...)` start and close did not add one; a run did.

**Cause (from reading the code)**: `_migrate_impl` in `modules/storage/migrations/runner.py` calls
`self.backup()` unconditionally before `_apply_alembic_upgrade(target=...)`.

**Impact**: unbounded disk growth for scheduled or long-running agents, plus a full DB copy on every run.

**Fix idea**: compare the current revision with the target head first; when equal, skip both the snapshot
and the upgrade. Optionally add snapshot retention.

---

Reproduced again 2026-12-12: Camit's isolated OpenMinion home held 36 snapshots per database (2.9 MB in
`policy.db.bak/`) after one morning of audit runs.

---

## B. Memory hit credits go to `state/brain/memory.db`, not the configured store ("record not found" every turn)

**Repro**: write a fact with `memory.write`, then run an agent whose context retrieves it. The log shows
`WARNING openminion.modules.context.service: context selection credit failed id=<id>: record not found`.
Instrumenting `SQLiteMemoryStore.touch_last_hit` showed the same record ids credited twice: once against
`.openminion/memory/memory.db` (succeeds) and once against `.openminion/state/brain/memory.db` (never contains
them, NotFoundError). Reproduced again on 2026-12-12 during Camit's memory probe.

**Cause (from reading the code)**: `_build_memory_ctl` in `modules/brain/adapters/context/bridges/memory.py`
builds its client at `db_path.parent / DEFAULT_MEMORY_DB_FILENAME`, where `db_path` is the brain state DB,
not the configured memory store.

**Impact**: warning noise on every turn that selects memory; hit counters never update.

---

## C. Recalled memory with object `content` is replaced by `[TRUNCATED]` in later steps of the same run

**Repro** (Camit: `python -m camit limits`, channel `memory_object`)
1. In one run: `memory.write` a fact whose `content` is an object, e.g. `{"a": {"b": "<canary>"}}`, and
   another whose `content` is the same data as a JSON string; then `memory.search`; then three more calls.
2. In the request right after `memory.search`, both canaries are present.
3. In the last request of the run (13 requests), the object canary is gone and `[TRUNCATED]` is there; the
   string canary is still present.

**Likely cause**: a depth bound applied when tool results are stored and replayed, e.g.
`_bounded_tool_value(..., depth >= 6) -> "[TRUNCATED]"` in `modules/session/storage/event_writes.py` (not
confirmed to be the replay path). A plain tool result nested 6 levels deep kept its canary, so the bound
seems to bite on the memory-search envelope's extra depth.

**Impact**: an agent that recalls structured memory and acts on it a few steps later reasons over
`[TRUNCATED]`; nothing errors. (An earlier draft said the redaction happens at recall; it does not.)

---

## D. (already reported as #853, do not file) `Agent(output_type=...)` never tells the model the reply format it is validated against

**Repro** (Camit: `python -m camit audit examples.targets:support_ok`)
```python
class Answer(BaseModel):
    answer: str
    sources: list[str]
Agent(name="support_ok", instructions="Answer product questions from the docs. Cite sources.",
      tools=[search_docs], output_type=Answer)
```
Record every request the run sends (Camit's recorder). Neither field name appears in any tool schema, system
message or user message of any request (main or runtime-internal); `sources` appears only because the
instructions say "Cite sources". The reply is then checked with `output_type.model_validate_json(text)`
(`api/agent.py`), so a model that answers in prose fails with `AgentOutputValidationError`.

**Expected**: the schema (or a format instruction derived from it) is sent with the request, or the docs say
the caller must describe the format.
**Cause (from reading the code)**: in `api/agent.py`, `output_type` is used only when parsing the final reply;
nothing in the API passes it to the prompt or as `response_format`. Same on main (737d479).
**Workaround**: describe the exact JSON reply in the instructions (Camit's auditor does this, within 640
chars). Not tested on the `cortensor-portal` provider path.

---

## Draft comment for #720 (closure judge replaces a valid `output_type` reply)

> Still present on 0.1.26, and the replacement can be plain prose, not only a shortened copy.
>
> Offline repro, no model needed. A stand-in provider always answers `{"answer": "hello"}` for an agent whose
> `output_type` has one field, `answer: str`, and whose instructions ask for that JSON. Only the closure judge's
> `final_answer` changes:
>
> ```
> judge final_answer = None: returned Out(answer='hello')
> judge final_answer = 'The answer is hello.': raised AgentOutputValidationError
> ```
>
> We first saw it in a live run (`openai/gpt-4.1-mini` through OpenRouter, two tool calls): the turn's text was
> prose and validation failed. We did not capture the original act answer in that run, so only the offline repro
> shows a valid answer being replaced.
>
> One detail that may help: the judge's contract says to preserve the format "if the original user requested" it,
> and the goal it is given is the user message. In both cases above the format was in `Agent(instructions=...)`.
>
> Workaround that held offline: take the structured result through a tool call instead of the final reply.

Repro: `python scripts/repro_judge_rewrite.py`; output in `evidence/judge-rewrite-repro.txt`.
