# Manifest for the #1125 `storagectl restore` failure attachments

Requested on #1125 (comment 7766683162). Nothing here was rerun to get a pass, and no run-1 file was rebuilt.

## Code
- `dev`: `6a5726ae23e00e02731cf2b9dc775eec22744cbd`, for both checkouts.
- Proposal: `dev` plus `upstream/fix-skip-snapshot-when-current.patch` (sha256
  `cf355f078dd3f8e18d9f2b5cbd50df1b0511add95bdbd90f6e09d7bc52ea42df`). This is byte-identical to `git diff -- src` in the
  proposal checkout. The only modified tracked file is `src/openminion/modules/storage/migrations/runner.py`.
  `tests/storage/test_storagectl_restore.py` is unmodified from `dev`. The untracked `tests/storage/test_current_head_controls.py`
  is not in chunk B.
- The file times on the WSL clock put the last change to `runner.py` before run 1.

## Command
`attachments/chunk.sh`, as recorded, called from Windows Git Bash as `wsl bash -l chunk.sh om-v5 B` for both runs.
Before run 4, run 1's log was copied aside and the same script was run again unchanged. pytest options come from
`pyproject.toml`: `addopts = "--import-mode=importlib"`. `timeout = 60` has no effect, because pytest-timeout is not
installed (see the warning in the log). The only per-run limit is the shell's `timeout 580`.

## Environment
- Host times (UTC, from the session record): run 1 from 2026-12-15 10:21:56 to 10:25:52, and run 4 from 2026-12-16
  04:52:30 until it was killed at about 05:02:23. The WSL clock was offset from the host. Times inside the tarball and the
  logs are WSL-clock times; for example, run 4's files say 2026-12-15 15:57–15:58 +0100.
- WSL2, kernel `5.10.16.3-microsoft-standard-WSL2`, Ubuntu 24.04.1 LTS, 4 CPUs, 6,269 MiB RAM. `/tmp` is on the ext4
  root filesystem.
- Python 3.12.3 (GCC 13.3.0). The `sqlite3` module comes from `/usr/lib/python3.12`, with runtime SQLite 3.45.1.
- pytest 9.2.0 and pluggy 1.7.0. The full venv is in `attachments/pip-freeze.txt`. `faker` 40.69.0 and `web3` 8.0.0 came
  from local directories on `PYTHONPATH`.
- `PYTHONPATH=src:<faker dir>:<web3 dir>`. `openminion` was imported from the checkout's `src`. A separate
  `openminion==0.1.26` in the venv's site-packages is shadowed by it.
- **Not recorded at run time.** The versions above were read afterwards from the same venv, whose site-packages last
  changed on 2026-12-12 (WSL clock), before both runs. Nothing recorded which other processes were running during the
  runs. Earlier the same day, background test runs had been stopped by a low-memory monitor; runs 1 and 4 ran in the
  foreground.

## Attachments (`attachments/`, hashes in `SHA256SUMS`)
- `run1-original.log`: run 1's log. The only change from the original is that the home directory is replaced with `~`
  and the user name in paths with `<user>`. The unedited original is kept, with sha256
  `4d6178aaaa98c4b37cb585d9c7e0ebac1ba376ab5a4c0afe213f2f7be88e1a21`. Run 1's temporary directory (`pytest-79`) was
  removed by pytest's retention and is not available.
- `run4-killed.log`: run 4's log, byte-identical to the original.
- `run4-test_storagectl_restore_replac0.tar.gz`: the failing test's temporary directory from run 4, exactly as pytest
  left it when the run was killed. Owners are numeric (0/0), and file times are kept. Inside it:
  - `session.db`: sha256 `016fe5b9d68d03f6e484b384588072756622322453a9d046172811a80af7122f`.
  - The snapshot: sha256 `00c42d4a983727223d6d5078b35b4e56b6d50aea943fec15aa4ade43c53d9a02`.
  - `session.db.bak/...-none.sqlite`: sha256 `59f72330435d3b89dc7a4e497b9730b7121b81e04ae71595a6c8ddaed1df7f5c`.

  The copy and the original directory, which is still in WSL `/tmp`, are identical under `diff -r`.
- `chunk-B-collection-order.txt`: chunk B's collection order, produced afterwards with `--collect-only` on the same
  checkout. Line 144 is `test_storagectl_restore_replaces_the_target_with_the_snapshot[existing-target]`.
- `pip-freeze.txt` and `chunk.sh`.

## Synthetic data check
**Corrected 2026-12-17.** An earlier version of this section said that all three databases contain the test's
`probe_marker` row. That was wrong for `0-none.sqlite`, as the maintainer found
([#1125 comment 7793792078](https://github.com/openminion/openminion/issues/1125#issuecomment-7793792078)). Read-only
inspection of the files in the tarball gives:

- `session.db` (target) and the snapshot each contain the session schema (25 tables), `alembic_version`, `om_meta`
  (`module_id`, `schema_head`, `last_migrated_at`) and one `probe_marker` row: `after-backup` in the target and
  `before-backup` in the snapshot. Every other table has 0 rows.
- `0-none.sqlite` contains only three tables, `core_events`, `core_sidecar_rows` and `sidecar_ingest_log`, all with 0
  rows. It has no `probe_marker`, `alembic_version` or `om_meta` table and no free pages, and neither marker string
  occurs in its bytes.
- All three pass `PRAGMA integrity_check`.

A strings search over the files, free pages included, found only schema text, migration metadata and the
`before-backup`/`after-backup` markers, the markers only in the target and the snapshot. No user name, home path,
`/tmp` path or other host detail appears in any attachment.
