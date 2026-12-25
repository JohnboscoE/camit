# OpenMinion 0.1.26: what worked, what broke, what should improve

Measured with Camit on 2026-12-12 (Ubuntu 24.04, Python 3.13, provider `custom-openai-compatible` pointed
at Camit's recorder). Repeated the same day on Python 3.12 with the same
results; raw numbers from that run: `evidence/limits-openminion-0.1.26.json`.

## Input channels

| Channel | Probe | Result |
|---|---|---|
| Agent instructions | 2,000 chars | cut to 640 + "...[truncated]" (model sees the marker; the developer gets no error) |
| Helper agent's instructions (handoff) | 2,000 chars | cut to 640 when the helper runs, for both a separate `Agent` and `subagent()`; the main agent still gets the helper's first instruction line as a tool description, up to all 2,000 chars, so the loss is not visible from there |
| Tool description | 3,000 chars | intact |
| Tool result | 500 / 2,000 / 8,000 chars | 500 intact; others cut to 1,200 + "...[truncated]" + structured `truncation` field (`TOOL_MESSAGE_STRING_LIMIT = 1200`) |
| Tool result, nested 6 levels | canary at the bottom | intact in the next and the last request |
| Memory recall, object content | `memory.write` + `memory.search` + 3 more calls | intact in the next request; `[TRUNCATED]` once the closure judge continues the turn (bug C, #1126) |
| Memory recall, JSON-string content | same run | intact throughout |
| User input | 4,000 chars | intact |
| Session history | turn 1 text, same `session_id`, turn 2 | not replayed; continuity seems to rely on the memory extractor, which the recorder leaves empty (inconclusive) |
| Output format | `output_type=BaseModel` | never sent in any request (bug D) |

## What worked

- Custom `@tool` declarations reach the model intact: names, full descriptions (3,000 chars tested) and
  parameters. OpenMinion adds a `task_update` parameter to every tool schema.
- `READ_ONLY` tools run without approval: the auditor completed with a refuse-all approval policy and zero
  approval requests.
- Handing work to a helper agent asks for approval first (`transfer_to_<name>`).
- The approval callback is asked before a dangerous action; `memory.write` asks for approval, so a
  least-privilege policy can allow exactly Camit's own `camit:` keys.
- Tool-output truncation is marked for the model with a structured field, which is good practice.

## What broke or should improve

1. Instructions over 640 chars are cut with no warning to the developer (already reported as #811). Suggest a warning at `Agent(...)`
   time or a documented limit.
2. `output_type` is not sent to the model (bug D, already reported as #853). Suggest sending the schema or documenting that the caller
   must describe the format.
3. Recalled object memory is redacted on replay (bug C).
4. Every run snapshots two SQLite databases even at schema head; the `.bak` directories grow without bound
   (bug A, #1125; withdrawn proposal kept in `upstream/`).
5. Memory hit credits go to the wrong database (bug B; root cause already on #1080).
6. Overhead: one auditor run with 2 tool calls made 11 model calls (runtime-internal structured calls for
   memory extraction, freshness, completion status and the closure judge). Expect latency on slow providers.

## Known upstream issues we hit (not ours to report)

- The closure judge replaces the agent's reply with its own text (#720). In our first real-model run
  (`openai/gpt-4.1-mini` through OpenRouter) both audits ran, then the judge's prose replaced the reply and
  `output_type` validation failed. We do not know whether the original reply was valid, because OpenMinion does
  not log it; `scripts/repro_judge_rewrite.py` shows the replacement with a reply that is valid
  (`evidence/judge-rewrite-repro.txt`). Camit now takes its summary through a tool call, which is not rewritten.
- A JSON-string `final_answer` breaks the closure judge ("closure judgment unavailable", #1050); Camit's
  recorder leaves it empty by default.
- Tool output over 1,200 chars is cut at a fixed limit (#790).
- With `output_type` set, declining an approval raises `AgentOutputValidationError` instead of returning a
  typed result.
- Handoff targets made with `subagent()` share the parent runtime and deadlock with `@tool`; handoff targets
  run without the parent's approval callback.

## Corrections to earlier notes

- The instructions limit is 640, not "about 860" as an earlier note said.
- Bug C does not happen at recall, and not on every later step either: it happens when OpenMinion's closure
  judge says "continue" and the conversation is rebuilt from stored events.
