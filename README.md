# Camit

**An OpenMinion agent that audits other OpenMinion agents for context loss: it checks what actually reaches
the model.** Built with the OpenMinion 0.1 Python SDK for Cortensor Hackathon #5. Rules and scope for anyone
continuing this work: [CAMIT.md](CAMIT.md).

Project page, where you can paste your own instructions and see what gets cut: https://camit.vercel.app

## The problem

An agent framework sits between your code and the model. It can cut your instructions, truncate tool
results, redact memories or never send the output format, and the run still completes normally. The agent
then reasons over less than you think, and the failure looks like a weak model. 2026 write-ups document this
across frameworks (Codex caps tool output at 10 KiB or 256 lines; Claude Code at 25,000 tokens, with a 2025
bug that clipped MCP responses to about 700 characters; LangGraph summarization can drop tool messages). The
two we read name no tool that detects it and tell teams to build their own checks.

It happens in OpenMinion too. Measured on 0.1.26 with Camit:

| What you give OpenMinion | What reaches the model |
|---|---|
| Agent instructions over 640 characters | the first 640 + "...[truncated]"; no error for the developer |
| A tool result over 1,200 characters | the first 1,200 + "...[truncated]" and a `truncation` field |
| A recalled memory whose content is an object | intact once, then `[TRUNCATED]` in later steps of the same run |
| `output_type=YourModel` | the schema is never sent; the reply is only validated against it afterwards |
| A tool description of 3,000 characters; a 4,000-char user message | intact |

It caught a real bug in our own earlier build: the 680-character coordinator instructions lost their last
rule, "...or approval declined; else BLOCK.", so the model never saw the default.

## How Camit works

1. **A recording stand-in provider** (`camit/recorder.py`) logs every request byte for byte. It is not a
   model; it follows a plan of tool calls so runs are deterministic and free.
2. **Probes** plant unique canaries in each input channel and measure, in code, how much arrived and
   whether the cut was marked. Results are cached per OpenMinion version.
3. **Target audit**: Camit builds your agent from `module:factory`, runs it once against the recorder (none
   of your tools is called), and compares what you declared with what the provider received: instructions,
   tool names, descriptions and parameters, output schema, plus the measured limits that apply to how your
   agent is built.
4. **The auditor agent** runs on a real model. It decides what to audit and explains each finding with a fix;
   it cannot change facts. Every number and finding id comes from code, and the report drops any priority
   the code did not produce.

Everything under audit runs in isolation: its own recorder, its own OpenMinion home, an environment with no
real provider keys, and a guard that blocks every non-loopback connection made through Python's sockets and
reports the attempt as a finding. This is not a full sandbox; see [Limits](#limits).

## How this maps to the hackathon objective

| Objective | Camit |
|---|---|
| Uses the OpenMinion 0.1 SDK meaningfully | The auditor is an OpenMinion `Agent` with three READ_ONLY `@tool`s (one of them takes the model's structured summary) and an approval callback that refuses everything (it never needs one). The probes drive OpenMinion's instructions, tools, built-in memory tools, sessions and approval flow. |
| One useful, repeatable workflow | `python -m camit audit your.module:factory`: audit any agent; exit code 1 on a HIGH finding (including a run that failed), 2 when no target is given, so it works as a CI check. |
| A real model-backed run | `openai/gpt-4.1-mini` through OpenRouter, 2026-12-12: the model audited both example targets and submitted its summary; all 4 priorities are findings the code produced, none dropped, no approval requested. Its fix advice was vaguer than the fixes the code writes in each report. Full output: [evidence/real-model-run.txt](evidence/real-model-run.txt). |
| Building blocks tested; what worked, broke and should improve | The measured limits above, [FINDINGS.md](FINDINGS.md), [BUG_REPORTS.md](BUG_REPORTS.md) (A–C: no matching report found on 2026-12-12; D is already #853), [upstream/](upstream/) (tested fix for A). |

## Status (verified 2026-12-12 in a fresh install; outputs in `evidence/`)

| Check | Result | Command |
|---|---|---|
| Unit tests (pure logic, recorder, network guard) | all pass | `pytest tests` |
| Integration on OpenMinion 0.1.26 (limits, example targets, a target that fails and tries the network, self-audit) | all pass | `CAMIT_INTEGRATION=1 pytest tests` |
| Mutation check (8 deliberate breakages) | each caught | manual, see `evidence/` |
| Camit audits itself | 0 HIGH findings | `python -m camit audit camit.agent:make_auditor` |
| Auditor agent plumbing (scripted stand-in model whose closure judge rewrites the reply) | 10/10 | `python scripts/agent_selftest.py` |

Not done yet: a second framework, the session-history channel with a real model.

## Quickstart (Linux or WSL)

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
# WSL only, if this folder is under /mnt/c: OpenMinion needs its config file private (mode 600), which Windows
# drives do not support by default, so keep both state folders on the Linux disk.
export OPENMINION_HOME=~/camit-home CAMIT_STATE=~/camit-state && mkdir -p ~/camit-home

pytest tests                                         # unit tests
CAMIT_INTEGRATION=1 pytest tests                     # + integration against the installed OpenMinion

python -m camit limits                               # measure this OpenMinion version's channel limits
python -m camit audit examples.targets:payee_coordinator_v1 examples.targets:support_ok
python -m camit audit examples.targets:payee_coordinator_v2   # the same coordinator, fixed: no HIGH finding
python scripts/agent_selftest.py                     # auditor agent with a scripted stand-in model

# real model (your own provider config; the audit itself never uses it)
openminion setup --provider cortensor-portal --model <model> --no-chat --check-provider   # needs CORTENSOR_API_KEY
python -m camit agent "Audit examples.targets:payee_coordinator_v1 and examples.targets:support_ok"
```

Reports are written to `camit-state/reports/` (Markdown and JSON). Audit your own agent by giving Camit a
zero-argument factory that returns an `Agent` built without `config_path`.

## Limits

- One framework (OpenMinion). Prior-art search was web search plus a few repositories; a tool we missed may
  exist.
- The recorder is not a model: behaviour that depends on model output (memory extraction, summaries) is not
  exercised, which is why the session-history channel is reported as inconclusive.
- Truncation markers are detected by the word "truncated" right after the cut; other styles count as
  unmarked.
- The network guard covers the audited Python process only. Other processes the target starts, and native code
  that opens its own sockets, are not blocked, and the target can read your files. Audit only code you trust.
- Camit calls none of the target's tools, so it measures tool-result limits generically, not per tool.

## Related work

agent-canary-tokens plants canaries to detect data leaking out of an agent; Camit checks context going in.
Observability tools show traces if you look; Camit asserts, per channel, that what you declared arrived.
