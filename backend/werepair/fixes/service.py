"""Fix pipeline: preview -> confirm -> (restore point) -> apply -> log -> undo."""
from __future__ import annotations

import logging
from typing import Any, Protocol

from werepair.core.platform import is_admin
from werepair.fixes.actions import all_fixes
from werepair.fixes.base import ExecutionContext, FixAction, FixResult
from werepair.fixes.elevation import ElevationCancelled, ElevationUnavailable, run_elevated
from werepair.fixes.restore_point import create_restore_point

log = logging.getLogger(__name__)


class ConfirmationRequired(Exception):
    """A real (non dry-run) fix was requested without explicit confirmation."""


class UnknownFix(KeyError):
    pass


class ActionStore(Protocol):
    def log_action(self, record: dict[str, Any]) -> int: ...
    def get_action(self, action_id: int) -> dict[str, Any] | None: ...
    def mark_undone(self, action_id: int, result: dict[str, Any]) -> None: ...


class FixService:
    """Runs fixes with the safety contract. ``store`` persists the action log (None in the helper)."""

    def __init__(self, store: ActionStore | None, fixes: list[FixAction] | None = None) -> None:
        self.store = store
        self.fixes = {f.id: f for f in (fixes or all_fixes())}

    # ---------------------------------------------------------------- catalog / preview
    def get(self, fix_id: str) -> FixAction:
        try:
            return self.fixes[fix_id]
        except KeyError as exc:
            raise UnknownFix(fix_id) from exc

    def catalog(self) -> list[dict[str, Any]]:
        return [f.info() for f in self.fixes.values()]

    def preview(self, fix_id: str, params: dict[str, Any]) -> dict[str, Any]:
        fix = self.get(fix_id)
        clean = fix.validate(params)
        plan = fix.plan(clean).to_dict()
        plan["supported"] = fix.supported()
        plan["safe_auto"] = fix.is_safe_auto(clean)
        plan["params"] = clean
        plan["will_prompt_uac"] = plan["requires_admin"] and not is_admin()
        return plan

    # ---------------------------------------------------------------- execute
    def execute(self, fix_id: str, params: dict[str, Any], *, dry_run: bool, confirmed: bool,
                allow_no_restore_point: bool = False, issue_id: str | None = None) -> dict[str, Any]:
        """Run a fix through the full pipeline and log it. Returns the result dict (with ``action_id``)."""
        fix = self.get(fix_id)
        clean = fix.validate(params)
        if not fix.supported() and not dry_run:
            return self._log(fix, clean, FixResult(False, "This fix is not available on this operating system.",
                                                   dry_run, status="unsupported"), issue_id)
        if not dry_run and not confirmed and not fix.plan(clean).harmless:
            raise ConfirmationRequired("Confirm the fix (or use dry-run) before it can run.")
        if fix.needs_admin(clean) and not is_admin() and not dry_run:
            try:
                raw = run_elevated({"op": "apply", "fix_id": fix_id, "params": clean,
                                    "allow_no_restore_point": allow_no_restore_point})
                result = FixResult(**raw)
            except ElevationCancelled as exc:
                result = FixResult(False, str(exc), status="uac_cancelled")
            except ElevationUnavailable as exc:
                result = FixResult(False, str(exc), status="needs_admin")
        else:
            result = self.apply_local(fix_id, clean, dry_run=dry_run, allow_no_restore_point=allow_no_restore_point)
        return self._log(fix, clean, result, issue_id)

    def apply_local(self, fix_id: str, params: dict[str, Any], *, dry_run: bool,
                    allow_no_restore_point: bool = False) -> FixResult:
        """Run in this process (already elevated if needed). Creates the restore point first."""
        fix = self.get(fix_id)
        clean = fix.validate(params)
        plan = fix.plan(clean)
        ctx = ExecutionContext(dry_run=dry_run)
        notes: list[str] = []
        if plan.restore_point:
            rp = create_restore_point(f"We Repair: {plan.title}", ctx)
            notes.append(rp.message)
            if not rp.ok and not allow_no_restore_point:
                return FixResult(False, rp.message + " The fix was not applied. You can retry and choose to continue "
                                 "without a restore point.", dry_run, ctx.actions, status="restore_point_failed")
        try:
            result = fix.apply(clean, ctx)
        except Exception as exc:  # noqa: BLE001
            log.exception("Fix %s failed", fix_id)
            result = FixResult(False, f"The fix failed: {exc}", dry_run, ctx.actions, output="\n".join(ctx.output),
                               status="error")
        if dry_run and result.ok:
            result.message = f"Simulation only, nothing was changed. Expected result: {result.message}"
        if notes:
            result.message = f"{result.message} ({' '.join(notes)})"
        result.reboot_required = result.reboot_required or plan.reboot_required and result.ok and not dry_run
        return result

    # ---------------------------------------------------------------- undo
    def undo(self, action_id: int) -> dict[str, Any]:
        if self.store is None:
            raise RuntimeError("No action store")
        rec = self.store.get_action(action_id)
        if not rec:
            raise KeyError(action_id)
        if rec.get("undone"):
            return {"ok": False, "message": "This action was already undone."}
        if rec.get("dry_run") or not rec.get("ok") or rec.get("undo_data") is None:
            return {"ok": False, "message": "This action cannot be undone."}
        fix = self.get(rec["fix_id"])
        if fix.needs_admin(rec.get("params") or {}) and not is_admin():
            try:
                result = FixResult(**run_elevated({"op": "undo", "fix_id": fix.id, "undo_data": rec["undo_data"]}))
            except (ElevationCancelled, ElevationUnavailable) as exc:
                result = FixResult(False, str(exc))
        else:
            result = self.undo_local(fix.id, rec["undo_data"])
        if result.ok:
            self.store.mark_undone(action_id, result.to_dict())
        log.info("undo action %s (%s): %s", action_id, fix.id, result.message)
        return result.to_dict()

    def undo_local(self, fix_id: str, undo_data: dict[str, Any]) -> FixResult:
        ctx = ExecutionContext(dry_run=False)
        try:
            return self.get(fix_id).undo(undo_data, ctx)
        except Exception as exc:  # noqa: BLE001
            log.exception("Undo of %s failed", fix_id)
            return FixResult(False, f"Undo failed: {exc}", actions=ctx.actions)

    # ---------------------------------------------------------------- logging
    def _log(self, fix: FixAction, params: dict[str, Any], result: FixResult, issue_id: str | None) -> dict[str, Any]:
        d = result.to_dict()
        log.info("fix %s dry_run=%s ok=%s: %s | %s", fix.id, result.dry_run, result.ok, result.message,
                 "; ".join(result.actions))
        if self.store is not None:
            d["action_id"] = self.store.log_action({
                "fix_id": fix.id, "title": fix.title, "params": params, "issue_id": issue_id,
                "dry_run": result.dry_run, "ok": result.ok, "message": result.message, "actions": result.actions,
                "output": result.output[-8000:], "undo_data": result.undo_data,
                "reversible": fix.plan(params).reversible and result.undo_data is not None,
                "status": result.status})
        return d
