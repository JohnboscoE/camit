# OpenMinion bugs found while building Camit

| Bug | Status on 2026-12-13 |
|---|---|
| A. A database snapshot on every run | Filed: [#1125](https://github.com/openminion/openminion/issues/1125). **Confirmed by a maintainer.** [First proposal](https://github.com/openminion/openminion/issues/1125#issuecomment-7668007134), then [four](https://github.com/openminion/openminion/issues/1125#issuecomment-7670129352) [revised](https://github.com/openminion/openminion/issues/1125#issuecomment-7680025308) [versions](https://github.com/openminion/openminion/issues/1125#issuecomment-7706268919) [after their reviews](https://github.com/openminion/openminion/issues/1125#issuecomment-7760005000). The last one was an option that no caller turns on; the maintainer [declined it](https://github.com/openminion/openminion/issues/1125#issuecomment-7760037267) as an unused extension point and keeps the caller and contract decision, so it is [withdrawn](https://github.com/openminion/openminion/issues/1125#issuecomment-7763114975). A `storagectl restore` test failure seen in the wider runs is kept in `upstream/restore-failure-1125/`; its artifacts, logs and manifest were [attached on request](https://github.com/openminion/openminion/issues/1125#issuecomment-7789646633) so the maintainer can compare it with #1200. The maintainer [verified the hashes and the three databases](https://github.com/openminion/openminion/issues/1125#issuecomment-7793792078) and accepted this as the artifact handoff only, not as finding the cause or showing whether the failure is flaky. They found one error in the manifest: the earlier `0-none.sqlite` backup has no `probe_marker` table. `MANIFEST.md` is now [corrected](https://github.com/openminion/openminion/issues/1125#issuecomment-7799980871), and the same claim in our earlier comment is withdrawn. The maintainer keeps the backup-growth report and the restore investigation, coordinated with #1200 but with the failure modes kept separate. No PR. |
| B. Memory hit credits go to the wrong database | **Do not file.** Its root cause is already described in the comments on #1080, where a maintainer is tracking it. Comment draft below, not posted. |
| C. Recalled object memory becomes `[TRUNCATED]` | Filed: [#1126](https://github.com/openminion/openminion/issues/1126). **Confirmed by a maintainer.** [Proposal posted](https://github.com/openminion/openminion/issues/1126#issuecomment-7668007747), then a [tested prototype](https://github.com/openminion/openminion/issues/1126#issuecomment-7707123366) and a [revision](https://github.com/openminion/openminion/issues/1126#issuecomment-7760385164) after their review, in `upstream/`. The maintainer [reproduced the 17/25 passes and 11/6 split](https://github.com/openminion/openminion/issues/1126#issuecomment-7762977752) and accepted the corrections as proposal-level evidence only; brain/core stays on hold. [Upgrade and error contracts stated](https://github.com/openminion/openminion/issues/1126#issuecomment-7763229271), including a correction: error details also keep depth-6 values. The maintainer [recorded it](https://github.com/openminion/openminion/issues/1126#issuecomment-7766686615) and keeps all four decisions on hold. No PR. |
| D. `output_type` schema never sent | **Do not file.** Already #853. |
| Closure judge replaces a valid reply | **Do not file.** Already #720. Comment draft below, not posted. |

Rules (hackathon bug bonus): search the tracker right before filing; wait for the team to acknowledge an issue
before opening a fix PR against `dev`; link both in the submission.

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
Or run `python scripts/repro_snapshot_growth.py` after setup: it counts the snapshots after each of three runs.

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

**Checks (2026-12-16)**: `upstream/` holds the current version of the fix and its 122 tests. The maintainer asked that
the existing backup-first path stay the default, that `MigrationReport` not become nullable, and that no exception
handling be added. So the skip is now `MigrationRunner(skip_if_current=False)`, which no caller turns on, and the report
type is unchanged. On `dev` at `6a5726a`, all 122 tests pass with the patch. Without it, the 23 tests that use only the
default path pass too, and the other 99 fail because `dev` has no such option. Ten kinds of failure, each through five
callers, are compared with the option off and on, with the telemetry events in order; every difference is listed in
the reply. OpenMinion's own storage, `storage migrate` and wallet policy tests give the same result with and without it:
444 passed, 25 skipped, and 2 benchmark tests fail because a baseline file is not in the repo. No PostgreSQL server was
available, so real PostgreSQL migration was not tested.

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

**Impact**: warning noise on turns that select memory, and this credit is never recorded.

**Draft comment for #1080**

> One more symptom of the bridge path described above, in case it helps when the path is fixed.
>
> On 0.1.26 (PyPI), `BridgeMemoryClient` also sends memory hit credits to `state/brain/memory.db`. The records
> are in `memory/memory.db`, so each credit fails and is logged:
>
> `WARNING openminion.modules.context.service: context selection credit failed id=<id>: record not found: <id>`
>
> I wrapped `SQLiteMemoryStore.touch_last_hit` to print the file it was called on. After two `memory.write`
> calls and a question that recalls them, the calls on `state/brain/memory.db` all raised `NotFoundError`.

---

## C. Recalled object memory becomes `[TRUNCATED]` when the closure judge continues the turn

**Repro**: `python scripts/repro_memory_truncated.py` (offline, no key). Output on 0.1.26:
```text
request 4: object content: True, string content: True, [TRUNCATED]: False
request 5: object content: True, string content: True, [TRUNCATED]: False
request 6: object content: False, string content: True, [TRUNCATED]: True
```
Request 6 is the first one after the judge answers `continue`. Ordinary later steps keep the value.

**Cause (from reading the code)**: `_bounded_tool_value` in `modules/session/storage/event_writes.py` replaces
anything at depth 6 or more before the tool result is stored, and `replay_tool_messages` in
`modules/brain/loop/tools/transcript.py` rebuilds the conversation from those stored events.

**Wider than first reported (2026-12-13)**: calling that function on `dev` (`8744a8a`) with the shape of a
`memory.search` result shows that flat objects and lists are lost too, not only nested ones. Content
`{"city": "Lagos"}` is stored as `{"city": "[TRUNCATED]"}`.

**Impact**: an agent that recalls structured memory and is asked to continue works from `[TRUNCATED]`.
**Workaround**: store memory content as a JSON string.
**Corrections**: earlier drafts said this happens at recall, then that it happens on every later step. Neither
is right.

**Prototype (2026-12-16)**: `upstream/prototype-truncation-facts-1126.patch` and its 17 tests, for review only. It keeps
plain values at depth 6, stores at most 16 cut entries with a count of the rest, and replays them to the model. An
earlier version also accepted the old writer's payload when the same call was written again across an upgrade; the
maintainer showed that this hides a different result, because `dev` stores two different values at depth 6 identically.
That part was removed: such a duplicate is now always a conflict. On `dev` at `6a5726a`, all 17 tests pass with the
prototype, 11 fail without it, and the 25 existing transcript tests pass on both.
The shared bounder also changes `tool.call.requested` arguments and `tool.call.blocked` errors: a plain value at depth 6
is kept there too, with no `truncation` summary. Writing the same call across versions conflicts whenever the bounded
payload differs (`upstream/check_args_errors_across_versions_1126.py`).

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
