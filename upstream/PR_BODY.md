# How to submit (from your fork, only after the maintainer lifts the hold on #1125)

```bash
git clone https://github.com/<you>/openminion.git && cd openminion
git remote add upstream https://github.com/openminion/openminion.git
git fetch upstream dev && git checkout -b fix/skip-snapshot-when-current upstream/dev
git apply ../camit/upstream/fix-skip-snapshot-when-current.patch
cp ../camit/upstream/test_current_head_controls.py tests/storage/
make dev-install && make hooks-install          # per CONTRIBUTING.md
pytest tests/storage -q
git add tests/storage/test_current_head_controls.py
git commit -am "storage: skip the pre-migration snapshot when a SQLite module is already current"
git push -u origin fix/skip-snapshot-when-current   # open the PR against `dev`
```

The patch was made and tested against `dev` at `9d06c02` (2026-12-14). If `dev` moved, re-run the tests before opening
the PR. CONTRIBUTING.md also requires the self-review in CODE_QUALITY.md; do it and paste its evidence.

---

# PR body

**storage: skip the pre-migration snapshot when a SQLite module is already current**

Refs #1125

### Problem
`MigrationRunner._migrate_impl` always calls `self.backup()` before `_apply_alembic_upgrade`. Every `Agent.run`
migrates `policy` and the authored-tools store to `head`, so a database that is already at head is copied into
`<db>.bak/` each time. Nothing prunes the copies.

### Change
`_sqlite_is_current` decides whether a bundled module at `head` has only `last_migrated_at` left to rewrite. If so,
`_migrate_impl` skips the backup and the upgrade and continues through the existing verification, report and telemetry
code. It says yes only when the only `alembic_version` row is the head, and `schema_head`, `module_id`,
`application_id` and `user_version` match. Runners with supplied scripts, a verifier hook or no
`target_user_version` never skip, because those can write anything.

Failures at head keep their existing result: the same report or exception, a backup, and rollback. If verification
fails or raises, the backup is taken before the outcome is reported.

### Differences to approve
1. `MigrationReport.backup` is `None`, and `null` in `to_dict()`, when a current database passes verification.
2. The first `quick_check` runs before the backup when a bundled module looks current. If it fails or raises, the
   `verify` and `backup` telemetry events swap order.
3. `env.py` does not run and `last_migrated_at` is not rewritten when nothing is pending.

The PostgreSQL path is not changed.

### Validation
- `tests/storage/test_current_head_controls.py`: 76 pass; 23 fail without the change: 22 because `dev` takes a backup
  or rewrites a current database, and 1 because it checks the swapped event order in difference 2.
- Six faults at head, through five consumers each: the same result, database, backups and set of telemetry events with
  the skip on and off.
- Each of the 17 modules through its own `run_migrations`: no backup at head, and the skipped work changes only
  `last_migrated_at`.
- `tests/storage`, the `storage migrate` CLI tests and the wallet policy tests: same result with and without the change
  (444 passed, 25 skipped, 2 failed because `docs/trackers/artifacts/storage-benchmarks/baseline.json` is not in the repo).
- Not run against a PostgreSQL server.
