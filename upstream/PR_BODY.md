> **Withdrawn (2026-12-16).** The maintainer asked not to add an option for a design they have not selected; they
> keep the caller and contract decision ([#1125 comment](https://github.com/openminion/openminion/issues/1125#issuecomment-7760037267)).
> Do not submit this. It is kept only as a record of what was proposed.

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
git commit -am "storage: add an opt-in skip of the pre-migration snapshot when a SQLite module is already current"
git push -u origin fix/skip-snapshot-when-current   # open the PR against `dev`
```

The patch was made and tested against `dev` at `6a5726a` (2026-12-16). If `dev` moved, re-run the tests before opening
the PR. CONTRIBUTING.md also requires the self-review in CODE_QUALITY.md; do it and paste its evidence.

---

# PR body

**storage: add an opt-in skip of the pre-migration snapshot when a SQLite module is already current**

Refs #1125

### Problem
`MigrationRunner._migrate_impl` always calls `self.backup()` before `_apply_alembic_upgrade`. Every `Agent.run`
migrates `policy` and the authored-tools store to `head`, so a database that is already at head is copied into
`<db>.bak/` each time. Nothing prunes the copies.

### Change
`MigrationRunner` takes `skip_if_current: bool = False`. With it off, which is the default, `_migrate_impl` runs the
existing order: backup, verify, upgrade, metadata, verify. No caller in this change turns it on.

With it on, `_sqlite_is_current` decides whether a bundled module at `head` has only `last_migrated_at` left to rewrite:
the only `alembic_version` row is the head, and `schema_head`, `module_id`, `application_id` and `user_version` match.
Runners with supplied scripts, a verifier hook or no `target_user_version` never skip. A database that qualifies is
verified first. If that passes, the run is reported without a backup or an upgrade. If it fails or raises, the backup is
taken next and the default path continues. `MigrationReport` is not changed, and no exception is caught.

### Differences with the option on, to approve
1. The report names no backup file: `snapshot_path=""`, `mode="not-taken"`.
2. No `backup` telemetry event in that case.
3. Verification runs before the backup when the database looks current, so `verify` comes before `backup`.
4. `env.py` does not run and `last_migrated_at` is not rewritten.
5. A backup that would fail is not attempted when a current database passes verification.
6. Unreadable bundled scripts raise before any backup, instead of a failed report after one.
7. When verification raises and then the backup raises, the `BackupError` carries the verification error as `__context__`.
8. Which callers turn the option on, if any.

The PostgreSQL path is not changed.

### Validation
- `tests/storage/test_current_head_controls.py`: 122 pass. On `dev`, the 23 tests that use only the default path pass
  too; the other 99 fail on `dev` only because the parameter does not exist (98 by `TypeError`, one by a wrong import in
  the test, since fixed). They show an API difference, not a behaviour change.
- Ten faults at head, through five consumers each, with the option off and on: telemetry events compared in order, and
  every difference in result, database and backups listed.
- Each of the 17 modules through its own `run_migrations`: the default still backs up and rewrites only
  `last_migrated_at`; with the option on, nothing changes and no backup is taken.
- `tests/storage`, the `storage migrate` CLI tests and the wallet policy tests: same result with and without the change
  (444 passed, 25 skipped, 2 failed because `docs/trackers/artifacts/storage-benchmarks/baseline.json` is not in the repo).
- Not run against a PostgreSQL server. The PostgreSQL test only shows that branch is chosen.
- One wider run with the diff failed `test_storagectl_restore_replaces_the_target_with_the_snapshot[existing-target]`, and a
  repeat of the same command failed it again before a timeout; the cause is not known. See `restore-failure-1125/`.
