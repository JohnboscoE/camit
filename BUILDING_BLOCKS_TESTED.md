# Building blocks tested

OpenMinion 0.1.26 (PyPI), Python 3.12.3, Ubuntu 24.04 on WSL 2. Measurements use a local stand-in provider. The
auditor agent also ran on a real model, `openai/gpt-4.1-mini` through OpenRouter. Raw output is in
[evidence/](evidence/), and details are in [FINDINGS.md](FINDINGS.md).

| Building block | How Camit used it | What worked | What did not |
|---|---|---|---|
| Agent execution | The auditor is an `Agent`; every audit and probe runs one | Runs completed on the stand-in and on the real model | Instructions over 640 characters are cut with no error for the developer (#811) |
| Models and providers | `custom-openai-compatible` for the stand-in, `openrouter` for the real run | Both work from `openminion setup` | One real audit request took 8 model calls for 3 tool calls |
| Tools | Three `READ_ONLY` tools made with `@tool` | Names, parameters and a 3,000-character description arrive complete | Tool results over 1,200 characters are cut; this one is marked for the model (#790) |
| Permissions | An approval callback that refuses everything | `READ_ONLY` tools never asked; `memory.write` did ask | Nothing new found |
| Structured output | `output_type` on an example agent | The final reply is validated | The format is never sent to the model (#853), and the closure judge can replace a valid reply (#720) |
| Memory | `memory.write` and `memory.search` in the probes | Content stored as a JSON string survives | Object content becomes `[TRUNCATED]` when a turn is continued (**#1126, reported by us, confirmed**) |
| Delegation | Handoffs to a separate `Agent` and to a `subagent()`, offered to the model; each helper also run on its own | The handoff tool is offered, and using it asks for approval first | A helper's own instructions are cut at 640 characters too, and the main agent gives no sign of it |
| Storage | Every run | Data survives between runs | Two databases are copied on every run, with no limit (**#1125, reported by us, confirmed**; our proposed fix was withdrawn after review; the maintainer owns the next step) |
| Sessions | Two turns in one session | Both turns run | Inconclusive: the first turn's text was not in the second turn's requests, but the stand-in does not do real memory extraction |

**Not tested:** skills, tasks and scheduling, a handoff carried out from start to finish (Camit's approval policy
refuses it), Cortensor Portal, Gemma4.
