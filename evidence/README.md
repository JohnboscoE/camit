# Evidence

Produced on 2026-12-12, with `tests.txt`, `cli.txt`, `agent_selftest.txt`, `mutation.txt` and `reports/` refreshed on
2026-12-13 for the helper-agent checks, by copying this package into an empty directory and running the commands below in a
virtualenv created that day with `pip install -r requirements.txt` (openminion 0.1.26). Ubuntu 24.04 on WSL 2,
Python 3.12.3. Earlier attempts on this low-memory machine were interrupted (one by the 180 s limit on
`openminion setup`); the files here are complete runs of one version of the code. Except for `real-model-run.txt`, no model and no network were used: all runs go through Camit's recording stand-in provider.

| File | Command |
|---|---|
| `tests.txt` | `pytest tests` and `CAMIT_INTEGRATION=1 pytest tests` |
| `cli.txt` | `python -m camit limits`, `python -m camit audit ...`, exit codes captured directly |
| `agent_selftest.txt` | `python scripts/agent_selftest.py` (scripted stand-in model, not a real model) |
| `judge-rewrite-repro.txt` | `python scripts/repro_judge_rewrite.py` (offline repro of openminion issue #720) |
| `mutation.txt` | twelve deliberate breakages of `measure.py`, `netguard.py` and `__main__.py`, each must fail the tests |
| `limits-openminion-0.1.26.json` | raw measured channel limits |
| `reports/` | Markdown reports from the audits in `cli.txt` |

`real-model-run.txt` is the only run that used a real model and the network: provider, model, command and full
output are in the file. The audits inside it still ran against the recorder.
