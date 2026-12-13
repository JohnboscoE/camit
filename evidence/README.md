# Evidence

Produced on 2026-12-12, with `tests.txt`, `cli.txt`, `agent_selftest.txt`, `mutation.txt` and `reports/` refreshed on
2026-12-13 for the helper-agent checks, by copying this package into an empty directory and running the commands below in a
virtualenv created that day with `pip install -r requirements.txt` (openminion 0.1.26). Ubuntu 24.04 on WSL 2,
Python 3.12.3. Earlier attempts on this low-memory machine were interrupted (one by the 180 s limit on
`openminion setup`); the files here are complete runs of one version of the code. Except for `real-model-run.txt` and `real-runs/`, no model and no network were used: all runs go through Camit's recording stand-in provider.

| File | Command |
|---|---|
| `tests.txt` | `pytest tests` and `CAMIT_INTEGRATION=1 pytest tests` |
| `cli.txt` | `python -m camit limits`, `python -m camit audit ...`, exit codes captured directly |
| `agent_selftest.txt` | `python scripts/agent_selftest.py` (scripted stand-in model, not a real model) |
| `judge-rewrite-repro.txt` | `python scripts/repro_judge_rewrite.py` (offline repro of openminion issue #720) |
| `mutation.txt` | twelve deliberate breakages of `measure.py`, `netguard.py` and `__main__.py`, each must fail the tests |
| `limits-openminion-0.1.26.json` | raw measured channel limits |
| `reports/` | Markdown reports from the audits in `cli.txt` |

`real-runs/2026-12-13-094637/` holds five real-model runs of `python scripts/real_runs.py --runs 5`, all of them, scored
by code: 2 of 5 passed every check. Runs 1 to 3 failed only "gave the specific fix for every HIGH finding". That check
counts shared words, so it can mark down a correct paraphrase, and it does not read the causes the model writes. Some
of those were loose: run 2 says the output fields "are not requested by the model", when the fact is that the model
is never told about them. The check was written before the runs and was not changed after them.

`real-model-run.txt` is one earlier run on a real model, before the model was given the fixes: provider, model, command and full
output are in the file. The audits inside it still ran against the recorder.
