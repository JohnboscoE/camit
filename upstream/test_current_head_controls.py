"""Controls for skipping the snapshot when a SQLite module is already current (#1125)."""
import sqlite3
from contextlib import closing
from pathlib import Path

import pytest

from openminion.modules.storage.migrations import MigrationRunner
from openminion.modules.storage.migrations.errors import DbIdentityError, MigrationApplyError
from openminion.modules.storage.migrations.module_ids import get_module_application_id


def _runner(tmp_path: Path, module: str, **kwargs) -> MigrationRunner:
    db = tmp_path / f"{module}.db"
    if not db.exists():
        db.touch()
    return MigrationRunner(module_id=module, db_path=db, module_application_id=get_module_application_id(module),
                           snapshot_root=tmp_path / "snapshots", **kwargs)


def _snaps(tmp_path: Path) -> list[Path]:
    return sorted((tmp_path / "snapshots").rglob("*.sqlite"))


def _sql(path: Path, *statements: str):
    with closing(sqlite3.connect(str(path))) as conn, conn:
        return [conn.execute(s).fetchall() for s in statements][-1]


@pytest.mark.parametrize("module", ["policy", "authoring", "secret"])
def test_healthy_current_head_takes_no_snapshot_and_keeps_report_shape(tmp_path, module):
    runner = _runner(tmp_path, module)
    first = runner.migrate(target="head")
    before = runner.db_path.read_bytes()
    second, third = runner.migrate(target="head"), runner.migrate(target="head")
    assert first.success and second.success and third.success
    assert len(_snaps(tmp_path)) == 1
    assert runner.db_path.read_bytes() == before
    assert second.to_dict().keys() == first.to_dict().keys()
    assert second.backup.to_dict().keys() == first.backup.to_dict().keys()
    assert second.verification.ok and second.after.alembic_revision == first.after.alembic_revision


def test_corrupt_current_head_is_not_reported_as_success(tmp_path):
    runner = _runner(tmp_path, "policy")
    assert runner.migrate(target="head").success
    page = _sql(runner.db_path, "PRAGMA page_size")[0][0]
    root = _sql(runner.db_path, "SELECT rootpage FROM sqlite_master WHERE type='index' AND rootpage>2 ORDER BY rootpage DESC LIMIT 1")[0][0]
    raw = bytearray(runner.db_path.read_bytes())
    raw[(root - 1) * page:(root - 1) * page + 64] = b"\xff" * 64
    runner.db_path.write_bytes(raw)
    assert runner.verify(level="quick").ok is False
    report = runner.migrate(target="head")
    assert report.success is False and report.error
    assert len(_snaps(tmp_path)) == 2  # unchanged path: snapshot first


def test_failing_module_verifier_at_head_is_not_reported_as_success(tmp_path):
    from openminion.modules.storage.migrations.models import Finding
    assert _runner(tmp_path, "policy").migrate(target="head").success
    strict = _runner(tmp_path, "policy", verifier_hook=lambda _c: [Finding(severity="fatal", code="x", message="x")])
    report = strict.migrate(target="head")
    assert report.success is False and report.rolled_back is True


def test_wrong_identity_at_head_is_refused_without_snapshot(tmp_path):
    runner = _runner(tmp_path, "policy")
    assert runner.migrate(target="head").success
    _sql(runner.db_path, "PRAGMA application_id=12345")
    with pytest.raises(DbIdentityError):
        runner.migrate(target="head")
    assert len(_snaps(tmp_path)) == 1


@pytest.mark.parametrize("damage", [
    "PRAGMA application_id=0",
    "UPDATE om_meta SET value='stale' WHERE key='schema_head'",
    "UPDATE om_meta SET value='other' WHERE key='module_id'",
    "DELETE FROM om_meta",
])
def test_incomplete_metadata_at_head_is_still_reconciled(tmp_path, damage):
    runner = _runner(tmp_path, "policy")
    good = runner.migrate(target="head").after
    _sql(runner.db_path, damage)
    report = runner.migrate(target="head")
    assert report.success and len(_snaps(tmp_path)) == 2
    assert report.after.application_id == good.application_id
    for key in ("module_id", "schema_head"):
        assert report.after.om_meta[key] == good.om_meta[key]
    assert runner.migrate(target="head").success


def test_target_user_version_is_still_applied(tmp_path):
    assert _runner(tmp_path, "policy").migrate(target="head").success
    report = _runner(tmp_path, "policy", target_user_version=7).migrate(target="head")
    assert report.success and report.after.user_version == 7 and len(_snaps(tmp_path)) == 2


def test_real_upgrade_takes_exactly_one_snapshot_of_the_old_revision(tmp_path):
    runner = _runner(tmp_path, "policy")
    assert runner.migrate(target="0001_baseline").success
    n = len(_snaps(tmp_path))
    report = runner.migrate(target="head")
    assert report.success and report.after.alembic_revision == "0002_blockchain_confirmations"
    new = _snaps(tmp_path)
    assert len(new) == n + 1 and report.backup.snapshot_path
    assert _sql(Path(report.backup.snapshot_path), "SELECT version_num FROM alembic_version") == [("0001_baseline",)]


def test_failed_upgrade_rolls_back_to_the_old_revision(tmp_path, monkeypatch):
    runner = _runner(tmp_path, "policy")
    assert runner.migrate(target="0001_baseline").success
    real = runner._apply_alembic_upgrade
    def fail(**kwargs):
        real(**kwargs)
        raise MigrationApplyError("forced")
    monkeypatch.setattr(runner, "_apply_alembic_upgrade", fail)
    report = runner.migrate(target="head")
    assert report.success is False and report.rolled_back is True and report.backup.snapshot_path
    assert runner.detect().alembic_revision == "0001_baseline"


def test_postgres_never_reaches_the_sqlite_check(tmp_path, monkeypatch):
    runner = _runner(tmp_path, "policy")
    runner.backend_type = "postgres"
    sentinel = type("R", (), {"success": True, "error": None})()
    monkeypatch.setattr(runner, "_migrate_postgres", lambda **_: sentinel)
    monkeypatch.setattr(runner, "_sqlite_noop_report_if_current", lambda **_: pytest.fail("sqlite path"), raising=False)
    assert runner.migrate(target="head") is sentinel
