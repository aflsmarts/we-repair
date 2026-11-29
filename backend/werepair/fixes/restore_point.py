"""System Restore point creation (Windows)."""
from __future__ import annotations

import logging
from dataclasses import dataclass

from werepair.core.platform import IS_WINDOWS
from werepair.fixes.base import ExecutionContext

log = logging.getLogger(__name__)

CREATE_PS = r"""
$ErrorActionPreference = 'Stop'
$before = (Get-ComputerRestorePoint | Sort-Object SequenceNumber -Descending | Select-Object -First 1).SequenceNumber
Checkpoint-Computer -Description '{desc}' -RestorePointType 'MODIFY_SETTINGS' -WarningAction SilentlyContinue
$last = Get-ComputerRestorePoint | Sort-Object SequenceNumber -Descending | Select-Object -First 1
if ($last.SequenceNumber -ne $before) {{ "CREATED|" + $last.Description }}
elseif ($last) {{ "RECENT|" + $last.Description + "|" + $last.CreationTime }}
else {{ "NONE" }}
"""


@dataclass
class RestorePointResult:
    ok: bool
    message: str


def create_restore_point(description: str, ctx: ExecutionContext) -> RestorePointResult:
    """Create a restore point. Windows allows one per 24 h by default; a recent one counts as success."""
    desc = description.replace("'", "")[:60]
    if not IS_WINDOWS:
        ctx.actions.append(f"restore point: '{desc}' (skipped: System Restore exists only on Windows)")
        return RestorePointResult(True, "System Restore is not available on this OS; skipped.")
    if ctx.dry_run:
        ctx.actions.append(f"restore point: create '{desc}'")
        return RestorePointResult(True, "Would create a restore point.")
    try:
        out = ctx.run_ps(CREATE_PS.format(desc=desc), timeout=300).stdout.strip()
    except Exception as exc:  # noqa: BLE001
        log.warning("Restore point failed: %s", exc)
        return RestorePointResult(False, "Could not create a restore point. System Protection may be turned off for "
                                         f"drive C: ({str(exc)[:200]})")
    if out.startswith("CREATED"):
        return RestorePointResult(True, "Restore point created.")
    if out.startswith("RECENT"):
        return RestorePointResult(True, "Windows created a restore point in the last 24 hours, so it was reused: "
                                        + out.split("|", 1)[1])
    return RestorePointResult(False, "No restore point could be created. Turn on System Protection for drive C:.")
