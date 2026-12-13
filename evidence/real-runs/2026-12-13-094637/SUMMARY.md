# Repeated real-model runs

Model: `openrouter: openai/gpt-4.1-mini`. OpenMinion 0.1.26. Started 2026-12-13T09:46:37+01:00.

Targets: `examples.targets:payee_coordinator_v1`, `examples.targets:support_ok`, `examples.targets:support_team`

**2 of 5 runs passed every check.** Code scores the runs; no model judges them. Every run is listed, including failed ones.

| Check | Passed |
|---|---|
| finished without an error | 5 of 5 |
| audited exactly the targets asked for | 5 of 5 |
| listed every HIGH finding | 5 of 5 |
| most severe first | 5 of 5 |
| invented no finding | 5 of 5 |
| asked for no approval | 5 of 5 |
| gave the specific fix for every HIGH finding | 2 of 5 |

| Run | Seconds | Failed checks | Error |
|---|---|---|---|
| 1 | 156 | gave the specific fix for every HIGH finding | none |
| 2 | 185 | gave the specific fix for every HIGH finding | none |
| 3 | 125 | gave the specific fix for every HIGH finding | none |
| 4 | 121 | none | none |
| 5 | 117 | none | none |

"Gave the specific fix" means the model's notes contain at least half of the key words and numbers in the fix that code wrote for each HIGH finding.
