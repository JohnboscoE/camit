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

The patch was made and tested against `dev` at `8744a8a` (2026-12-13). If `dev` moved, re-run the tests before opening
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
`_sqlite_is_current` decides whether a migration to `head` would change anything but its timestamp. When it would
not, `_migrate_impl` skips the backup and the upgrade and continues through the existing verification, report and
telemetry code. It says yes only when the revision, `schema_head`, `module_id`, `application_id` and `user_version`
all match and `last_migrated_at` is present. A runner without `target_user_version`, an unreadable script directory or
a failed verification keeps the existing path.

### Contract
`MigrationReport.backup` is `None`, and `null` in `to_dict()`, when no backup was taken. No artifact, path, timestamp
or `backup` telemetry event is made up for it. The PostgreSQL path is not changed.

### Validation
- `tests/storage/test_current_head_controls.py`: 22 pass; 5 fail without the change, all of them this bug.
- `tests/storage` and the `storage migrate` CLI tests: same result with and without the change (427 passed, 25 skipped,
  2 failed because `docs/trackers/artifacts/storage-benchmarks/baseline.json` is not in the repo).
- `run_migrations` three times for each of the 17 modules that use it: 1 backup in total per module.
- Three `Agent.run` calls: 4 snapshots per database before, 1 after.
- Not run against a PostgreSQL server.
