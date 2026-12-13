# How to submit (from your fork, after the issue is acknowledged)

```bash
git clone https://github.com/<you>/openminion.git && cd openminion
git fetch origin dev && git checkout -b fix/skip-snapshot-when-current origin/dev
git apply ../camit/upstream/fix-skip-snapshot-when-current.patch
cp ../camit/upstream/test_current_head_controls.py tests/storage/
make dev-install && make hooks-install          # per CONTRIBUTING.md
pytest tests/storage/test_migration_sqlite_connections.py tests/storage/test_migrations_runner.py \
  tests/storage/test_current_head_controls.py -q
git add tests/storage/test_current_head_controls.py
git commit -am "storage: skip pre-migration snapshot when a SQLite module is already current"
git push -u origin fix/skip-snapshot-when-current   # open the PR against `dev`
```

The patch was made against `dev` at `8b62705` (2026-12-11) and re-tested at `8744a8a` (2026-12-13). If `dev` moved, re-run the tests before opening
the PR. CONTRIBUTING.md also requires the self-review in CODE_QUALITY.md; do it and paste its evidence.

---

# PR body

**storage: skip pre-migration snapshot when a SQLite module is already current**

Refs #1125

### Problem
`MigrationRunner._migrate_impl` always calls `self.backup()` before `_apply_alembic_upgrade`. Runtime
startup migrates modules to `head` on every run, so a database that is already at head is copied into
`<db>.bak/` each time. On 0.1.26 one `Agent(...).run("hi")` adds one snapshot to `policy/policy.db.bak/` and
one to `authored_tools/store.sqlite.bak/`; I saw 36 per directory (~5.7 MB) after ~20 minutes of use.
Nothing prunes them.

### Change
Before snapshotting, `_sqlite_noop_report_if_current` checks whether the database already carries every
marker the migration would write: alembic revision equals the resolved target head, `application_id`,
`user_version` (when a target is set), and `om_meta` `module_id` and `schema_head`. If all match and quick
verification passes, it returns a successful `MigrationReport` with no snapshot and no upgrade. The
`BackupArtifact` uses `mode="skipped-already-current"` and an empty `snapshot_path`, the same shape the
PostgreSQL path already uses (`mode="transactional_ddl"`, `snapshot_path=""`), so `MigrationReport` and its
consumers are unchanged. Any mismatch or failed verification falls through to the existing path.

### Validation
- New: `test_migrate_snapshots_only_when_a_migration_is_pending`: first migrate takes 1 snapshot; two
  more migrates take none and report `skipped-already-current`.
- New: `test_migrate_still_snapshots_when_metadata_is_stale`: a stale `schema_head` still goes through the
  normal path (second snapshot taken, metadata repaired).
- Red/green: without the runner change the first new test fails at the "already current" assertion; with
  it both pass.
- `pytest tests/storage/test_migration_sqlite_connections.py tests/storage/test_migrations_runner.py`:
  17 passed, 3 skipped (PostgreSQL), on Python 3.12.3.
- End to end on an installed 0.1.26 with the same change: three consecutive `Agent.run` calls added 0
  snapshots (before: +1 per run per database).
