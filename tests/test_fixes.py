"""Fix pipeline safety: confirmation, dry-run, restore points, elevation, logging and undo."""
from __future__ import annotations

import os
import sys
import time

import pytest

from werepair.fixes import actions, service
from werepair.fixes.actions import ClearTempFiles, DisableStartupItem, SetPowerPlan, disabled_blob
from werepair.fixes.base import ExecutionContext, FixPlan, FixResult, FixAction, FixStep
from werepair.fixes.service import ConfirmationRequired, FixService
from werepair.storage import Database


@pytest.fixture
def db(tmp_path):
    return Database(tmp_path / "t.db")


def make_temp(tmp_path, old=3, new=1):
    d = tmp_path / "tmp"
    d.mkdir()
    for i in range(old):
        p = d / f"old{i}.tmp"
        p.write_bytes(b"x" * 1024)
        past = time.time() - 3 * 86400
        os.utime(p, (past, past))
    for i in range(new):
        (d / f"new{i}.tmp").write_bytes(b"y")
    return d


def test_clear_temp_dry_run_changes_nothing(tmp_path, db):
    d = make_temp(tmp_path)
    svc = FixService(db, [ClearTempFiles([d])])
    plan = svc.preview("clear_temp_files", {})
    assert "3 temporary files" in plan["summary"] and plan["safe_auto"] is True
    r = svc.execute("clear_temp_files", {}, dry_run=True, confirmed=False)
    assert r["ok"] and r["dry_run"] and r["message"].startswith("Simulation only")
    assert len(list(d.iterdir())) == 4


def test_real_fix_requires_confirmation(tmp_path, db):
    svc = FixService(db, [ClearTempFiles([make_temp(tmp_path)])])
    with pytest.raises(ConfirmationRequired):
        svc.execute("clear_temp_files", {}, dry_run=False, confirmed=False)


def test_clear_temp_keeps_recent_files_and_logs(tmp_path, db):
    d = make_temp(tmp_path)
    svc = FixService(db, [ClearTempFiles([d])])
    r = svc.execute("clear_temp_files", {}, dry_run=False, confirmed=True, issue_id="storage.temp.large")
    assert r["ok"] and sorted(p.name for p in d.iterdir()) == ["new0.tmp"]
    log = db.list_actions()[0]
    assert log["fix_id"] == "clear_temp_files" and log["issue_id"] == "storage.temp.large" and not log["can_undo"]


class FakeSystemFix(FixAction):
    """Records calls; needs a restore point like SFC/network reset."""

    id, title, platforms = "fake_system", "Fake system fix", frozenset({"windows", "linux", "macos"})

    def __init__(self):
        self.applied = 0

    def plan(self, params):
        return FixPlan(self.id, self.title, "x", [FixStep("command", "do", "do it")], requires_admin=False,
                       restore_point=True, reversible=True)

    def apply(self, params, ctx):
        self.applied += 1
        ctx.run([sys.executable, "-c", "print('hi')"])   # "echo" is not a program on Windows
        return FixResult(True, "done", ctx.dry_run, ctx.actions, undo_data={"v": 1})

    def undo(self, undo_data, ctx):
        return FixResult(True, f"undone {undo_data['v']}")


def test_restore_point_failure_blocks_fix(monkeypatch, db):
    from werepair.fixes.restore_point import RestorePointResult
    monkeypatch.setattr(service, "create_restore_point", lambda d, c: RestorePointResult(False, "System Protection is off."))
    fake = FakeSystemFix()
    svc = FixService(db, [fake])
    r = svc.execute("fake_system", {}, dry_run=False, confirmed=True)
    assert not r["ok"] and r["status"] == "restore_point_failed" and fake.applied == 0
    r = svc.execute("fake_system", {}, dry_run=False, confirmed=True, allow_no_restore_point=True)
    assert r["ok"] and fake.applied == 1


def test_restore_point_created_before_apply(monkeypatch, db):
    order = []
    from werepair.fixes.restore_point import RestorePointResult

    def rp(desc, ctx):
        order.append("restore_point")
        return RestorePointResult(True, "Restore point created.")
    monkeypatch.setattr(service, "create_restore_point", rp)
    fake = FakeSystemFix()
    orig = fake.apply
    fake.apply = lambda p, c: (order.append("apply"), orig(p, c))[1]
    r = FixService(db, [fake]).execute("fake_system", {}, dry_run=False, confirmed=True)
    assert order == ["restore_point", "apply"] and "Restore point created" in r["message"]


def test_undo_flow(monkeypatch, db):
    from werepair.fixes.restore_point import RestorePointResult
    monkeypatch.setattr(service, "create_restore_point", lambda d, c: RestorePointResult(True, "ok"))
    svc = FixService(db, [FakeSystemFix()])
    r = svc.execute("fake_system", {}, dry_run=False, confirmed=True)
    assert db.get_action(r["action_id"])["can_undo"]
    u = svc.undo(r["action_id"])
    assert u["ok"] and u["message"] == "undone 1"
    assert svc.undo(r["action_id"])["ok"] is False             # cannot undo twice
    dry = svc.execute("fake_system", {}, dry_run=True, confirmed=False)
    assert svc.undo(dry["action_id"])["ok"] is False           # dry runs cannot be undone


def test_admin_fix_goes_through_elevation(monkeypatch, db):
    calls = {}

    def fake_elevated(req):
        calls["req"] = req
        return FixResult(True, "elevated ok", undo_data={}).to_dict()
    monkeypatch.setattr(service, "run_elevated", fake_elevated)
    monkeypatch.setattr(service, "is_admin", lambda: False)
    fix = actions.RestartService()
    monkeypatch.setattr(fix, "platforms", frozenset({"windows", "linux", "macos"}))
    r = FixService(db, [fix]).execute("restart_service", {"name": "Spooler"}, dry_run=False, confirmed=True)
    assert r["message"] == "elevated ok" and calls["req"]["fix_id"] == "restart_service"


def test_uac_cancel_is_reported(monkeypatch, db):
    from werepair.fixes.elevation import ElevationCancelled

    def cancel(req):
        raise ElevationCancelled("Administrator permission was not granted.")
    monkeypatch.setattr(service, "run_elevated", cancel)
    monkeypatch.setattr(service, "is_admin", lambda: False)
    fix = actions.RestartService()
    monkeypatch.setattr(fix, "platforms", frozenset({"windows", "linux", "macos"}))
    r = FixService(db, [fix]).execute("restart_service", {"name": "Spooler"}, dry_run=False, confirmed=True)
    assert not r["ok"] and r["status"] == "uac_cancelled"


@pytest.mark.parametrize("fix,params", [
    (actions.RestartService(), {"name": "bad; rm -rf /"}),
    (actions.SetPowerPlan(), {"guid": "not-a-guid"}),
    (actions.ScheduleChkdsk(), {"drive": "C:\\Windows"}),
    (actions.OpenUrl(), {"url": "file:///etc/passwd"}),
    (actions.OpenSettings(), {"target": "cmd.exe"}),
])
def test_parameters_are_validated(fix, params):
    with pytest.raises(ValueError):
        fix.validate(params)


def test_dry_run_records_commands_without_running(monkeypatch):
    ran = []
    monkeypatch.setattr(actions, "IS_WINDOWS", True)
    import subprocess
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: ran.append(a))
    ctx = ExecutionContext(dry_run=True)
    r = actions.ResetNetworkStack().apply({}, ctx)
    assert r.ok and not ran
    assert "run: netsh winsock reset" in ctx.actions


def test_power_plan_undo_restores_previous(monkeypatch):
    fix = SetPowerPlan()
    monkeypatch.setattr(fix, "_current", lambda: "a1841308-3541-4fab-bc81-f71556f20b4a")
    ctx = ExecutionContext(dry_run=True)
    r = fix.apply({"guid": "381b4222-f694-41f0-9685-ff5bb260df2e"}, ctx)
    assert r.undo_data == {"previous": "a1841308-3541-4fab-bc81-f71556f20b4a"}
    ctx2 = ExecutionContext(dry_run=True)
    fix.undo(r.undo_data, ctx2)
    assert "a1841308" in ctx2.actions[0] or "power-saver" in ctx2.actions[0]


def test_startup_blob_and_admin_scope():
    b = disabled_blob(0)
    assert b[:4] == b"\x03\x00\x00\x00" and len(b) == 12
    f = DisableStartupItem()
    assert f.needs_admin({"name": "x", "scope": "HKLM"}) and not f.needs_admin({"name": "x", "scope": "HKCU"})
    assert f.is_safe_auto({"name": "x", "scope": "HKCU"}) and not f.is_safe_auto({"name": "x", "scope": "HKLM"})


def test_linux_startup_disable_and_undo(monkeypatch, tmp_path):
    monkeypatch.setattr(actions, "IS_WINDOWS", False)
    monkeypatch.setattr(actions.Path, "home", lambda: tmp_path)
    auto = tmp_path / ".config/autostart"
    auto.mkdir(parents=True)
    (auto / "app.desktop").write_text("[Desktop Entry]\nName=Chat App\nExec=chatapp\n")
    f = DisableStartupItem()
    r = f.apply({"name": "Chat App", "scope": "user"}, ExecutionContext())
    assert "Hidden=true" in (auto / "app.desktop").read_text()
    f.undo(r.undo_data, ExecutionContext())
    assert "Hidden" not in (auto / "app.desktop").read_text()


def test_catalog_lists_all_fixes(db):
    ids = {f["id"] for f in FixService(db).catalog()}
    assert {"clear_temp_files", "disable_startup_item", "flush_dns", "reset_network_stack", "run_sfc", "run_dism",
            "schedule_chkdsk", "set_power_plan", "restart_service", "open_url", "open_settings", "enable_firewall",
            "set_pagefile_auto"} <= ids
