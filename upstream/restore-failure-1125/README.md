# `storagectl restore` failure seen during the #1125 wider runs

Retained at the maintainer's request on #1125 (comment 7760037267). The cause is not known. It is not
established that this is the WAL restore defect in #1200.

- `first-run.log`: run 1, chunk B with the #1125 opt-in diff on `dev` `6a5726a`, exactly as logged
  except that the home directory and user name in paths are replaced. Its temporary directory (`pytest-79`)
  was removed by pytest's retention and was not kept.
- `repeat-run-killed.log`: run 4, the same command again. `F` at test 144 (the same test), then killed by
  `timeout 580` (exit 124) before a summary.

Run 4's temporary directory is kept unchanged, outside this repo, at
`~/camit-work/restore-evidence/pytest-86/` in WSL. In `test_storagectl_restore_replac0`:

| File | Size | sha256 |
|---|---|---|
| `session.db` (target, WAL header) | 380,928 | `016fe5b9d68d03f6e484b384588072756622322453a9d046172811a80af7122f` |
| `snapshots/session.db.bak/20261215T145813710231Z-0-0005_cron_scheduler_control.sqlite` | 380,928 | `00c42d4a983727223d6d5078b35b4e56b6d50aea943fec15aa4ade43c53d9a02` |
| `session.db.bak/20261215T145745452155Z-0-none.sqlite` | 61,440 | `59f72330435d3b89dc7a4e497b9730b7121b81e04ae71595a6c8ddaed1df7f5c` |

No `-wal`, `-shm`, `-journal` or `*.restore.tmp` files were present when it was copied, which was after the
process was killed. The target's dump differs from the snapshot's in one row: `probe_marker` is
`after-backup` (the live value), not `before-backup`.

Runs, in order: 1 chunk B with the diff, failed; 2 the restore file alone, 4 passed, twice on each checkout;
3 chunk B on `dev`, passed; 4 chunk B with the diff, `F` then killed; 5 chunk B with the diff split in two,
passed. All in the foreground, one after another.

## Attachments (2026-12-16)
At the maintainer's request ([#1125 comment 7766683162](https://github.com/openminion/openminion/issues/1125#issuecomment-7766683162)), `attachments/` holds run 4's failing test directory as a tarball, the logs, the command, the package list and the hashes. `MANIFEST.md` gives the commits, the environment and the synthetic-data check.
