# Camit

**An OpenMinion agent that audits other OpenMinion agents for context loss: it checks what actually reaches
the model.** Built with the OpenMinion 0.1 Python SDK for Cortensor Hackathon #5.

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
| Instructions of a helper agent it hands work to | cut at 640 too, while the main agent still sees the helper's description, so nothing looks wrong |
| A tool result over 1,200 characters | the first 1,200 + "...[truncated]" and a `truncation` field |
| A recalled memory whose content is an object | intact at first, then `[TRUNCATED]` if OpenMinion continues the turn after its own completion check |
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
   agent is built. Every agent it can hand work to is run once and checked the same way, so a rule lost in a
   helper agent is reported with that helper's name.
4. **The auditor agent** runs on a real model. It decides what to audit and explains each finding with the fix
   code wrote for it; it cannot change facts. Every number and finding id comes from code, and the report
   drops any priority the code did not produce.

Everything under audit runs in isolation: its own recorder, its own OpenMinion home, an environment with no
real provider keys, and a guard that blocks every non-loopback connection made through Python's sockets and
reports the attempt as a finding. This is not a full sandbox; see [Limits](#limits).

## How this maps to the hackathon objective

| Objective | Camit |
|---|---|
| Uses the OpenMinion 0.1 SDK meaningfully | The auditor is an OpenMinion `Agent` with three READ_ONLY `@tool`s (one of them takes the model's structured summary) and an approval callback that refuses everything (it never needs one). The probes drive OpenMinion's instructions, tools, built-in memory tools, sessions and approval flow. |
| One useful, repeatable workflow | `python -m camit audit your.module:factory`: audit any agent; exit code 1 on a HIGH finding (including a run that failed), 2 when no target is given, so it works as a CI check. |
| A real model-backed run | `openai/gpt-4.1-mini` through OpenRouter, 2026-12-12: the model audited both example targets and submitted its summary; all 4 priorities are findings the code produced, none dropped, no approval requested. Its fix advice was vaguer than the fixes the code writes in each report. Full output: [evidence/real-model-run.txt](evidence/real-model-run.txt). |
| Five scored real-model runs | `openai/gpt-4.1-mini` through OpenRouter, 2026-12-13, three targets each. In 5 of 5 runs the model audited the right targets, listed every HIGH finding, put the most severe first, invented no finding and asked for no approval. In only 2 of 5 did its notes give the specific fix for every HIGH finding, so 2 of 5 runs passed every check. The report always prints the exact fix from code. See [SUMMARY.md](evidence/real-runs/2026-12-13-094637/SUMMARY.md) | needs your key: `python scripts/real_runs.py --runs 5` |
| Building blocks tested; what worked, broke and should improve | The measured limits above, [BUILDING_BLOCKS_TESTED.md](BUILDING_BLOCKS_TESTED.md), [WHAT_WE_LEARNED.md](WHAT_WE_LEARNED.md), [FINDINGS.md](FINDINGS.md), [BUG_REPORTS.md](BUG_REPORTS.md) (two filed and confirmed by an OpenMinion maintainer: [#1125](https://github.com/openminion/openminion/issues/1125) and [#1126](https://github.com/openminion/openminion/issues/1126); three others were already reported), [upstream/](upstream/) (proposed fixes: #1125 withdrawn after review, #1126 on hold). |

## Status (verified 2026-12-13; outputs in `evidence/`)

| Check | Result | Command |
|---|---|---|
| Unit tests (pure logic, recorder, network guard) | all pass | `pytest tests` |
| Integration on OpenMinion 0.1.26 (limits, example targets, a target that fails and tries the network, self-audit) | all pass | `CAMIT_INTEGRATION=1 pytest tests` |
| Mutation check (12 deliberate breakages) | each caught | manual, see `evidence/` |
| Camit audits itself | 0 HIGH findings | `python -m camit audit camit.agent:make_auditor` |
| Auditor agent plumbing (scripted stand-in model whose closure judge rewrites the reply) | 10/10 | `python scripts/agent_selftest.py` |

Not done yet: a second framework, the session-history channel with a real model.

## Setup and test (for judges, human or AI)

**You need:** Linux or WSL on Windows, Python 3.12 or 3.13, `git`, and internet access for the install. No API
key is needed for steps 1 to 4: Camit uses a local stand-in instead of a model, so those steps are free and make
no model calls. macOS and native Windows are untested.

**1. Install**

```bash
git clone https://github.com/JohnboscoE/camit.git && cd camit
python3 -m venv .venv && source .venv/bin/activate    # if this fails on Ubuntu: sudo apt install python3-venv
pip install -r requirements.txt                       # installs openminion==0.1.26, pydantic, pytest
```

**2. Keep state outside the repo.** OpenMinion needs its config file private (mode 600), which Windows drives
under `/mnt/c` do not support by default. These folders work everywhere:

```bash
export OPENMINION_HOME=~/camit-home CAMIT_STATE=~/camit-state
mkdir -p "$OPENMINION_HOME"
```

**3. See Camit catch a real bug.** The first audit also measures this OpenMinion version's limits, so it can
take a few minutes on a slow machine.

```bash
python -m camit audit examples.targets:payee_coordinator_v1; echo "exit code: $?"
python -m camit audit examples.targets:payee_coordinator_v2; echo "exit code: $?"
```

Expected: v1 has a `HIGH   instructions-cut` finding that quotes the lost text (`"r-only or approval declined;
else BLOCK."`) and `exit code: 1`. v2, the fixed version, has no HIGH finding and `exit code: 0`. The full
reports are in `~/camit-state/reports/`.

**4. Run the checks**

| Command | Expected | Needs OpenMinion to run |
|---|---|---|
| `pytest tests` | all pass, integration tests skipped | no |
| `CAMIT_INTEGRATION=1 pytest tests` | all pass; about 5 to 10 minutes on a slow laptop | yes |
| `python scripts/agent_selftest.py` | 10/10 checks pass | yes |
| `python -m camit audit examples.targets:support_team` | HIGH `instructions-cut:refund_helper`: the rule lost in a helper agent, exit code 1 | yes |
| `python -m camit limits` | the limits in the table above | yes |
| `python -m camit audit camit.agent:make_auditor` | no HIGH finding, exit code 0 | yes |

Our own outputs are in [evidence/](evidence/) for comparison.

**5. Optional: run the auditor agent on a real model.** This uses your own key and costs a little.
We ran it with OpenRouter; the Cortensor provider is untested. The audits
themselves still never receive the key.

```bash
read -rsp "OpenRouter key: " OPENROUTER_API_KEY && export OPENROUTER_API_KEY    # paste only the key, then Enter
openminion setup --provider openrouter --model openai/gpt-4.1-mini --no-chat --check-provider
# or Cortensor: export CORTENSOR_API_KEY the same way, then use --provider cortensor-portal --model <model>
python -m camit agent "Audit examples.targets:payee_coordinator_v1 and examples.targets:support_ok"
python scripts/real_runs.py --runs 5      # repeat it and score every run with code; results go to evidence/real-runs/
```

**Audit your own agent:** write a function with no arguments that returns an `Agent` built without
`config_path`, then run `python -m camit audit your.module:function` from the folder that holds the module.

**If something fails**

| Message | Fix |
|---|---|
| `permissions must be 600` | Do step 2 again in this terminal; `OPENMINION_HOME` is still on a Windows drive. |
| `No module named camit` | Run the commands from the repo folder, with the virtual environment active. |
| A timeout during `openminion setup` | The machine was short on memory. Close other programs and run it again. |

Reports are written as Markdown and JSON to `$CAMIT_STATE/reports/` (`camit-state/reports/` if it is not set).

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

## License

[MIT](LICENSE)
