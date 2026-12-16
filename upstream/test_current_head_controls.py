"""Controls for the opt-in skip of the snapshot at a current SQLite head (#1125).

The default keeps the existing order: backup, verify, upgrade, metadata, verify. The
tests in the first section pass no new argument, so they also run unchanged on ``dev``.
"""

import dataclasses
import importlib
import json
import re
import shutil
import sqlite3
from contextlib import closing
from pathlib import Path

import pytest
from alembic.script import ScriptDirectory
from alembic.util import CommandError

from openminion.modules.storage.migrations import MigrationRunner
from openminion.modules.storage.migrations import runner as runner_module
from openminion.modules.storage.migrations.alembic import discover_module_alembic_paths
from openminion.modules.storage.migrations.errors import (
    BackupError,
    DbIdentityError,
    MigrationApplyError,
)
from openminion.modules.storage.migrations.models import (
    BackupArtifact,
    Finding,
    MigrationReport,
)
from openminion.modules.storage.migrations.module_ids import get_module_application_id
from openminion.modules.storage.runtime.module_ops import StorageModuleOps
from openminion.modules.storage.telemetry import NoopStorageTelemetryHook
from tests.storage.test_module_alembic_onboarding import (
    MODULE_IMPORT_PATHS,
    ONBOARDED_MODULES,
)

STAMP = "UPDATE om_meta SET value='old' WHERE key='last_migrated_at'"
OPTION = {"skip_if_current": True}


def _runner(tmp_path: Path, module: str, **kwargs) -> MigrationRunner:
    kwargs.setdefault(
        "target_user_version", 0
    )  # what every module's run_migrations passes
    db = tmp_path / f"{module}.db"
    if not db.exists():
        db.touch()
    return MigrationRunner(
        module_id=module,
        db_path=db,
        module_application_id=get_module_application_id(module),
        snapshot_root=tmp_path / "snapshots",
        **kwargs,
    )


def _opted_in(tmp_path: Path, module: str, **kwargs) -> MigrationRunner:
    return _runner(tmp_path, module, **OPTION, **kwargs)


def _opt_in_everywhere(monkeypatch) -> None:
    """What a caller that builds its own runner would see if it turned the option on."""
    init = MigrationRunner.__init__

    def opted_in(self, *args, **kwargs):
        init(self, *args, **{**OPTION, **kwargs})

    monkeypatch.setattr(MigrationRunner, "__init__", opted_in)


def _snaps(tmp_path: Path) -> list[Path]:
    return sorted((tmp_path / "snapshots").rglob("*.sqlite"))


def _count(root: Path) -> int:
    return len(list(root.rglob("*.sqlite")))


def _sql(path: Path, *statements: str):
    with closing(sqlite3.connect(str(path))) as conn, conn:
        return [conn.execute(s).fetchall() for s in statements][-1]


def _dump(path: Path) -> object:
    try:
        with closing(sqlite3.connect(str(path))) as conn:
            names = ("application_id", "user_version", "journal_mode")
            pragmas = [conn.execute(f"PRAGMA {n}").fetchone()[0] for n in names]
            return pragmas, list(conn.iterdump())
    except sqlite3.DatabaseError:
        return path.read_bytes()


def _migrations(module: str):
    default = f"openminion.modules.{module}.storage.migrations"
    paths = MODULE_IMPORT_PATHS | {
        "commerce": "openminion.tools.commerce.storage.migrations"
    }
    return importlib.import_module(paths.get(module, default))


class _Hook(NoopStorageTelemetryHook):
    def __init__(self):
        self.ends = []

    def on_migration_end(
        self, token, module_id, operation, duration_ms, success, error
    ):
        self.ends.append((operation, success, error))


def _ops(db: Path) -> StorageModuleOps:
    return StorageModuleOps(
        module_id="policy",
        db_path=db,
        module_application_id=get_module_application_id("policy"),
        target_user_version=0,
    )


# The default is the existing order. No test here passes the new argument.


@pytest.mark.parametrize("module", ["policy", "authoring", "secret"])
def test_default_backs_up_a_current_database_on_every_run(tmp_path, module):
    hook = _Hook()
    runner = _runner(tmp_path, module, telemetry_hook=hook)
    reports = [runner.migrate(target="head") for _ in range(3)]
    assert all(report.success for report in reports)
    assert len(_snaps(tmp_path)) == 3
    assert all(Path(report.backup.snapshot_path).is_file() for report in reports)
    assert [operation for operation, *_ in hook.ends] == [
        "backup",
        "verify",
        "verify",
        "migrate",
    ] * 3


@pytest.mark.parametrize("module", [*ONBOARDED_MODULES, "commerce"])
def test_default_module_caller_backs_up_and_rewrites_the_timestamp(tmp_path, module):
    db, run = tmp_path / f"{module}.db", _migrations(module).run_migrations
    run(db)
    _sql(db, "CREATE TABLE kept (n)", "INSERT INTO kept VALUES (1)", STAMP)
    before, taken = _dump(db), _count(tmp_path)
    run(db)
    assert _count(tmp_path) == taken + 1
    assert _dump(db) != before
    _sql(db, STAMP)
    assert _dump(db) == before  # only last_migrated_at was rewritten


def test_default_envelope_and_failed_verification_order(tmp_path, monkeypatch):
    db = tmp_path / "policy.db"
    db.touch()
    hook = _Hook()
    monkeypatch.setattr(runner_module, "NoopStorageTelemetryHook", lambda: hook)
    ops = _ops(db)
    for envelope in (ops.migrate_envelope(), ops.migrate_envelope()):
        assert envelope.ok and Path(envelope.data["backup"]["snapshot_path"]).is_file()
    _corrupt_index(db, monkeypatch)
    hook.ends.clear()
    assert ops.migrate_envelope().ok is False
    assert [operation for operation, *_ in hook.ends][:2] == ["backup", "verify"]


def test_report_backup_field_is_unchanged():
    (field,) = [f for f in dataclasses.fields(MigrationReport) if f.name == "backup"]
    assert field.type in ("BackupArtifact", BackupArtifact)


# With the option on: a healthy current database is verified and not copied.


@pytest.mark.parametrize("module", ["policy", "authoring", "secret"])
def test_option_healthy_current_head_takes_no_snapshot(tmp_path, module):
    hook = _Hook()
    runner = _opted_in(tmp_path, module, telemetry_hook=hook)
    first = runner.migrate(target="head")
    before = runner.db_path.read_bytes()
    hook.ends.clear()
    second, third = runner.migrate(target="head"), runner.migrate(target="head")
    assert first.success and second.success and third.success
    assert len(_snaps(tmp_path)) == 1
    assert runner.db_path.read_bytes() == before
    assert Path(first.backup.snapshot_path).is_file()
    assert hook.ends == [("verify", True, None), ("migrate", True, None)] * 2
    assert (
        second.verification.ok
        and second.after.alembic_revision == first.after.alembic_revision
    )


def test_option_report_keeps_its_shape_and_names_no_snapshot(tmp_path):
    runner = _opted_in(tmp_path, "policy")
    first, second = runner.migrate(target="head"), runner.migrate(target="head")
    assert isinstance(second.backup, BackupArtifact)
    assert second.backup.snapshot_path == "" and second.backup.mode == "not-taken"
    old, new = first.to_dict(), json.loads(json.dumps(second.to_dict()))
    assert old.keys() == new.keys() and old["backup"].keys() == new["backup"].keys()
    assert new["backup"]["schema_head"] == first.after.alembic_revision


def test_option_envelope_reports_the_artifact_without_a_file(tmp_path, monkeypatch):
    db = tmp_path / "policy.db"
    db.touch()
    _opt_in_everywhere(monkeypatch)
    ops = _ops(db)
    first, second = ops.migrate_envelope(), ops.migrate_envelope()
    assert first.ok and Path(first.data["backup"]["snapshot_path"]).is_file()
    assert second.ok and second.data["backup"]["snapshot_path"] == ""
    assert second.data["backup"]["mode"] == "not-taken"


def test_option_verified_migrate_uses_the_same_rule(tmp_path):
    assert _opted_in(tmp_path, "policy").migrate(target="head").success
    report = _opted_in(tmp_path, "policy").migrate_with_verify(target="head")
    assert report.success and report.backup.snapshot_path == ""
    assert len(_snaps(tmp_path)) == 1


@pytest.mark.parametrize("module", [*ONBOARDED_MODULES, "commerce"])
def test_option_module_caller_at_head_changes_nothing(tmp_path, monkeypatch, module):
    db, run = tmp_path / f"{module}.db", _migrations(module).run_migrations
    run(db)
    _sql(db, "CREATE TABLE kept (n)", "INSERT INTO kept VALUES (1)", STAMP)
    before, taken = _dump(db), _count(tmp_path)
    _opt_in_everywhere(monkeypatch)
    run(db)
    assert _dump(db) == before and _count(tmp_path) == taken


def test_storage_migrate_command_never_skips_even_with_the_option(
    tmp_path, monkeypatch
):
    from openminion.cli.commands.storage import _make_runner, _run_migrate_apply

    db = tmp_path / "policy.db"
    _migrations("policy").run_migrations(db)
    taken = _count(tmp_path)
    _opt_in_everywhere(monkeypatch)
    for verify_after in (False, True):
        runner = _make_runner("policy", str(db))
        assert runner.skip_if_current and runner.target_user_version is None
        result = _run_migrate_apply(
            "policy", runner, verify_after=verify_after, as_json=True
        )
        assert result["success"] is True
    assert _count(tmp_path) == taken + 2


def test_option_postgres_never_reaches_the_sqlite_check(tmp_path, monkeypatch):
    runner = _opted_in(tmp_path, "policy")
    runner.backend_type = "postgres"
    sentinel = type("R", (), {"success": True, "error": None})()
    monkeypatch.setattr(runner, "_migrate_postgres", lambda **_: sentinel)
    monkeypatch.setattr(
        runner, "_sqlite_is_current", lambda *_: pytest.fail("sqlite path")
    )
    assert runner.migrate(target="head") is sentinel


# With the option on: anything that is not a healthy current database keeps the
# existing path.


def test_option_corrupt_current_head_is_not_reported_as_success(tmp_path):
    runner = _opted_in(tmp_path, "policy")
    assert runner.migrate(target="head").success
    _corrupt_index(runner.db_path, None)
    assert runner.verify(level="quick").ok is False
    report = runner.migrate(target="head")
    assert report.success is False and report.error and report.rolled_back is True
    assert len(_snaps(tmp_path)) == 2


def test_option_failing_module_verifier_is_not_reported_as_success(tmp_path):
    assert _opted_in(tmp_path, "policy").migrate(target="head").success
    strict = _opted_in(
        tmp_path,
        "policy",
        verifier_hook=lambda _c: [Finding(severity="fatal", code="x", message="x")],
    )
    report = strict.migrate(target="head")
    assert report.success is False and report.rolled_back is True


def test_option_wrong_identity_is_refused_without_snapshot(tmp_path):
    runner = _opted_in(tmp_path, "policy")
    assert runner.migrate(target="head").success
    _sql(runner.db_path, "PRAGMA application_id=12345")
    with pytest.raises(DbIdentityError):
        runner.migrate(target="head")
    assert len(_snaps(tmp_path)) == 1


@pytest.mark.parametrize(
    "damage",
    [
        "PRAGMA application_id=0",
        "UPDATE om_meta SET value='stale' WHERE key='schema_head'",
        "UPDATE om_meta SET value='other' WHERE key='module_id'",
        "DELETE FROM om_meta WHERE key='last_migrated_at'",
        "DELETE FROM om_meta",
        "DROP TABLE om_meta",
        "PRAGMA user_version=9",
    ],
)
def test_option_incomplete_metadata_is_still_reconciled(tmp_path, damage):
    runner = _opted_in(tmp_path, "policy")
    good = runner.migrate(target="head").after
    _sql(runner.db_path, damage)
    report = runner.migrate(target="head")
    assert report.success and len(_snaps(tmp_path)) == 2
    assert report.after.application_id == good.application_id
    assert (
        report.after.user_version == good.user_version
        and report.after.om_meta["last_migrated_at"]
    )
    for key in ("module_id", "schema_head"):
        assert report.after.om_meta[key] == good.om_meta[key]
    assert runner.migrate(target="head").success


def test_option_target_user_version_is_still_applied(tmp_path):
    assert _opted_in(tmp_path, "policy").migrate(target="head").success
    report = _opted_in(tmp_path, "policy", target_user_version=7).migrate(target="head")
    assert report.success and report.after.user_version == 7
    assert len(_snaps(tmp_path)) == 2


def test_option_runner_without_a_target_user_version_backs_up(tmp_path):
    assert _opted_in(tmp_path, "policy").migrate(target="head").success
    _sql(tmp_path / "policy.db", "PRAGMA user_version=9")
    report = _opted_in(tmp_path, "policy", target_user_version=None).migrate(
        target="head"
    )
    assert report.success and Path(report.backup.snapshot_path).is_file()
    assert report.after.user_version == 0  # the module's env.py still reconciles it
    assert len(_snaps(tmp_path)) == 2


def test_option_revision_unknown_to_the_scripts_is_not_reported_as_success(tmp_path):
    assert _opted_in(tmp_path, "policy").migrate(target="head").success
    _unknown_revision(tmp_path / "policy.db", None)
    for target in ("head", "9999_gone"):
        report = _opted_in(tmp_path, "policy").migrate(target=target)
        assert report.success is False and report.error and report.rolled_back is True


def test_option_second_revision_row_is_not_reported_as_success(tmp_path):
    runner = _opted_in(tmp_path, "policy")
    assert runner.migrate(target="head").success
    _second_revision_row(runner.db_path, None)
    report = runner.migrate(target="head")
    assert report.success is False and report.rolled_back is True


def test_option_supplied_script_directory_is_reported_by_the_upgrade(tmp_path):
    assert _opted_in(tmp_path, "policy").migrate(target="head").success
    report = _opted_in(
        tmp_path, "policy", alembic_script_location=tmp_path / "missing"
    ).migrate(target="head")
    assert report.success is False and report.error and report.rolled_back is True


def test_option_supplied_env_still_runs_after_a_backup(tmp_path):
    scripts = tmp_path / "scripts"
    shutil.copytree(discover_module_alembic_paths("policy")[1], scripts)
    with (scripts / "env.py").open("a") as env:
        env.write(
            "\nimport sqlite3\nfrom alembic import context\n"
            "url = context.config.get_main_option('sqlalchemy.url')\n"
            "with sqlite3.connect(url.removeprefix('sqlite:///')) as conn:\n"
            "    conn.execute('CREATE TABLE IF NOT EXISTS env_runs (n)')\n"
            "    conn.execute('INSERT INTO env_runs VALUES (1)')\n"
        )
    for expected in (1, 2):
        report = _opted_in(tmp_path, "policy", alembic_script_location=scripts).migrate(
            target="head"
        )
        assert report.success and Path(report.backup.snapshot_path).is_file()
        assert _sql(tmp_path / "policy.db", "SELECT count(*) FROM env_runs") == [
            (expected,)
        ]
    assert len(_snaps(tmp_path)) == 2


@pytest.mark.parametrize("revision", ["0001_baseline", "head"])
def test_option_writing_hook_runs_after_the_backup(tmp_path, revision):
    assert _opted_in(tmp_path, "policy").migrate(target=revision).success

    def hook(conn):
        conn.execute("CREATE TABLE IF NOT EXISTS hook_wrote (n)")
        return []

    report = _opted_in(tmp_path, "policy", verifier_hook=hook).migrate(target="head")
    query = "SELECT name FROM sqlite_master WHERE name='hook_wrote'"
    assert report.success and _sql(tmp_path / "policy.db", query)
    assert _sql(Path(report.backup.snapshot_path), query) == []


@pytest.mark.parametrize("revision", ["0001_baseline", "head"])
def test_option_raising_hook_still_leaves_a_backup(tmp_path, revision):
    assert _opted_in(tmp_path, "policy").migrate(target=revision).success
    before = _dump(tmp_path / "policy.db")

    def hook(conn):
        raise RuntimeError("hook failed")

    with pytest.raises(RuntimeError, match="hook failed"):
        _opted_in(tmp_path, "policy", verifier_hook=hook).migrate(target="head")
    snapshots = _snaps(tmp_path)
    assert len(snapshots) == 2 and before in [_dump(path) for path in snapshots]


def test_option_real_upgrade_takes_exactly_one_snapshot_of_the_old_revision(tmp_path):
    runner = _opted_in(tmp_path, "policy")
    assert runner.migrate(target="0001_baseline").success
    taken = len(_snaps(tmp_path))
    report = runner.migrate(target="head")
    assert report.success
    assert report.after.alembic_revision == "0002_blockchain_confirmations"
    assert len(_snaps(tmp_path)) == taken + 1
    assert _sql(
        Path(report.backup.snapshot_path), "SELECT version_num FROM alembic_version"
    ) == [("0001_baseline",)]


@pytest.mark.parametrize("option", [False, True])
def test_pending_upgrade_order_and_restored_content(tmp_path, monkeypatch, option):
    hook = _Hook()
    kwargs = OPTION if option else {}
    runner = _runner(tmp_path, "policy", telemetry_hook=hook, **kwargs)
    assert runner.migrate(target="0001_baseline").success
    before = _dump(runner.db_path)
    hook.ends.clear()
    real = runner._update_metadata_after_migration

    def fail(**kw):
        real(**kw)
        raise MigrationApplyError("forced")

    monkeypatch.setattr(runner, "_update_metadata_after_migration", fail)
    report = runner.migrate(target="head")
    assert report.success is False and report.rolled_back is True
    assert _dump(runner.db_path) == before
    assert [operation for operation, *_ in hook.ends] == [
        "backup",
        "verify",
        "verify",
        "migrate",
    ]


# Default and option compared at head, on copies of the same database. The
# telemetry events are compared in order. Anything not listed as a difference
# must be equal; anything listed must differ.


def _corrupt_index(db: Path, _monkeypatch) -> None:
    page = _sql(db, "PRAGMA page_size")[0][0]
    root = _sql(
        db,
        "SELECT rootpage FROM sqlite_master WHERE type='index' AND rootpage>2 "
        "ORDER BY rootpage DESC LIMIT 1",
    )[0][0]
    raw = bytearray(db.read_bytes())
    raw[(root - 1) * page : (root - 1) * page + 64] = b"\xff" * 64
    db.write_bytes(raw)


def _verification_raises(_db: Path, monkeypatch) -> None:
    def fail(**_kwargs):
        raise sqlite3.DatabaseError("cannot verify")

    monkeypatch.setattr(runner_module, "run_verification", fail)


def _backup_raises(_db: Path, monkeypatch) -> None:
    def fail(**_kwargs):
        raise BackupError("no space left on device")

    monkeypatch.setattr(runner_module, "create_snapshot", fail)


def _unreadable_scripts(_db: Path, monkeypatch) -> None:
    def fail(*_args, **_kwargs):
        raise CommandError("cannot read scripts")

    monkeypatch.setattr(ScriptDirectory, "from_config", fail)


def _second_revision_row(db: Path, _monkeypatch) -> None:
    _sql(db, "INSERT INTO alembic_version VALUES ('zzzz_unknown')")


def _unknown_revision(db: Path, _monkeypatch) -> None:
    _sql(
        db,
        "UPDATE alembic_version SET version_num='9999_gone'",
        "UPDATE om_meta SET value='9999_gone' WHERE key='schema_head'",
    )


def _foreign_identity(db: Path, _monkeypatch) -> None:
    _sql(db, "PRAGMA application_id=12345")


FAULTS = {
    "healthy": (),
    "verification_fails": (_corrupt_index,),
    "verification_raises": (_verification_raises,),
    "backup_raises": (_backup_raises,),
    "backup_raises_verification_fails": (_backup_raises, _corrupt_index),
    "backup_raises_verification_raises": (_backup_raises, _verification_raises),
    "unreadable_scripts": (_unreadable_scripts,),
    "second_revision_row": (_second_revision_row,),
    "unknown_revision": (_unknown_revision,),
    "foreign_identity": (_foreign_identity,),
}

# fault: (events with the default, events with the option). "migrate" also stands
# for migrate_with_verify; + is success, - is failure.
EVENTS = {
    "healthy": (
        ["backup+", "verify+", "verify+", "migrate+"],
        ["verify+", "migrate+"],
    ),
    "verification_fails": (
        ["backup+", "verify-", "verify-", "verify-", "migrate-"],
        ["verify-", "backup+", "verify-", "verify-", "migrate-"],
    ),
    "verification_raises": (
        ["backup+", "verify-", "migrate-"],
        ["verify-", "backup+", "migrate-"],
    ),
    "backup_raises": (["backup-", "migrate-"], ["verify+", "migrate+"]),
    "backup_raises_verification_fails": (
        ["backup-", "migrate-"],
        ["verify-", "backup-", "migrate-"],
    ),
    "backup_raises_verification_raises": (
        ["backup-", "migrate-"],
        ["verify-", "backup-", "migrate-"],
    ),
    "unreadable_scripts": (
        ["backup+", "verify+", "verify+", "migrate-"],
        ["migrate-"],
    ),
    "second_revision_row": (
        ["backup+", "verify+", "verify+", "migrate-"],
        ["backup+", "verify+", "verify+", "migrate-"],
    ),
    "unknown_revision": (
        ["backup+", "verify+", "verify+", "migrate-"],
        ["backup+", "verify+", "verify+", "migrate-"],
    ),
    "foreign_identity": (["migrate-"], ["migrate-"]),
}

CONSUMERS = {
    "run_migrations": lambda db: _migrations("policy").run_migrations(db),
    "migrate": lambda db: _ops(db)._runner.migrate().to_dict(),
    "migrate_with_verify": lambda db: _ops(db)._runner.migrate_with_verify().to_dict(),
    "no_rollback": lambda db: (
        _ops(db)._runner.migrate_with_verify(auto_rollback=False).to_dict()
    ),
    "migrate_envelope": lambda db: repr(_ops(db).migrate_envelope()),
}


def _differences(fault: str, consumer: str) -> set[str]:
    """What the option changes, beyond the event order above."""
    if fault == "healthy":  # run_migrations returns None either way
        return {"database", "backups"} | (
            set() if consumer == "run_migrations" else {"result"}
        )
    if fault == "backup_raises":
        return {"result"}  # the default raises; the option succeeds
    if fault == "unreadable_scripts":
        return {"result", "backups"}  # the option raises before any backup
    return set()


def _without_times(value: object) -> str:
    """Timestamps and durations differ between any two runs, including two defaults."""
    seen = re.sub(r"\d{4}-?\d\d-?\d\dT[\d:]+([+]00:00|Z)", "<time>", repr(value))
    return re.sub(r"duration_ms\W+\d+", "<duration>", seen)


@pytest.mark.parametrize("consumer", CONSUMERS)
@pytest.mark.parametrize("fault", FAULTS)
def test_default_and_option_at_head(tmp_path, fault, consumer):
    healthy = tmp_path / "healthy.db"
    _migrations("policy").run_migrations(healthy)
    _sql(healthy, STAMP)
    work = tmp_path / "work"

    def outcome(*, option: bool) -> dict[str, object]:
        shutil.rmtree(work, ignore_errors=True)
        work.mkdir()
        db = work / "policy.db"
        shutil.copyfile(healthy, db)
        hook = _Hook()
        with pytest.MonkeyPatch.context() as patch:
            patch.setattr(runner_module, "NoopStorageTelemetryHook", lambda: hook)
            for apply in FAULTS[fault]:
                apply(db, patch)
            if option:
                _opt_in_everywhere(patch)
            try:
                result = CONSUMERS[consumer](db)
            except Exception as exc:
                result = (type(exc), str(exc))
        return {
            "result": _without_times(result),
            "database": _without_times(_dump(db)),
            "backups": [
                _without_times(_dump(path)) for path in sorted(work.rglob("*.sqlite"))
            ],
            "events": [
                ("migrate" if op.startswith("migrate") else op) + "-+"[ok]
                for op, ok, _ in hook.ends
            ],
        }

    default, option = outcome(option=False), outcome(option=True)
    assert (default["events"], option["events"]) == EVENTS[fault]
    differ = {k for k in ("result", "database", "backups") if default[k] != option[k]}
    assert differ == _differences(fault, consumer)


def test_option_backup_error_carries_the_verification_error(tmp_path, monkeypatch):
    assert _runner(tmp_path, "policy").migrate(target="head").success
    _verification_raises(None, monkeypatch)
    _backup_raises(None, monkeypatch)
    with pytest.raises(BackupError, match="no space") as default:
        _runner(tmp_path, "policy").migrate(target="head")
    with pytest.raises(BackupError, match="no space") as option:
        _opted_in(tmp_path, "policy").migrate(target="head")
    assert default.value.__context__ is None
    assert isinstance(option.value.__context__, sqlite3.DatabaseError)


def test_option_failed_verification_backs_up_before_the_upgrade(tmp_path, monkeypatch):
    runner = _opted_in(tmp_path, "policy")
    assert runner.migrate(target="head").success
    _corrupt_index(runner.db_path, monkeypatch)
    order = []
    real = runner._apply_alembic_upgrade
    monkeypatch.setattr(
        runner,
        "_apply_alembic_upgrade",
        lambda **kwargs: (order.append(len(_snaps(tmp_path))), real(**kwargs)),
    )
    report = runner.migrate(target="head")
    assert report.success is False and report.rolled_back is True and order == [2]
