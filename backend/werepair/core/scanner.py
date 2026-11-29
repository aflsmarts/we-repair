"""Scan orchestration: run collectors, evaluate rules, score, persist. Tracks live progress."""
from __future__ import annotations

import logging
import threading
import time
import uuid
from dataclasses import dataclass, field
from typing import Any

from werepair import __version__
from werepair.collectors.base import run_collectors
from werepair.collectors.registry import get_collectors
from werepair.core.models import SectionResult, SectionStatus
from werepair.core.platform import is_admin, platform_key
from werepair.rules import RulesEngine, default_engine
from werepair.rules.scoring import score
from werepair.storage import Database

log = logging.getLogger(__name__)


@dataclass
class ScanJob:
    job_id: str
    state: str = "running"     # running | done | error
    total: int = 0
    done: int = 0
    current: list[str] = field(default_factory=list)
    steps: list[dict[str, Any]] = field(default_factory=list)
    scan_id: int | None = None
    error: str | None = None
    started: float = field(default_factory=time.time)
    events: threading.Condition = field(default_factory=threading.Condition)
    version: int = 0

    def snapshot(self) -> dict[str, Any]:
        return {"job_id": self.job_id, "state": self.state, "total": self.total, "done": self.done,
                "percent": round(100 * self.done / self.total) if self.total else 0, "current": list(self.current),
                "steps": list(self.steps), "scan_id": self.scan_id, "error": self.error,
                "elapsed": round(time.time() - self.started, 1), "version": self.version}

    def bump(self) -> None:
        with self.events:
            self.version += 1
            self.events.notify_all()


def build_scan(results: dict[str, SectionResult], engine: RulesEngine, started: float, demo: bool) -> dict[str, Any]:
    """Turn collector results into a complete scan document."""
    collected = {k: r.data for k, r in results.items() if r.status in (SectionStatus.OK, SectionStatus.PARTIAL)}
    issues = engine.evaluate(collected)
    health = score(issues, set(collected))
    return {
        "version": __version__,
        "started_at": started,
        "finished_at": time.time(),
        "platform": "windows" if demo else platform_key(),
        "demo": demo,
        "elevated": is_admin(),
        "sections": {k: r.to_dict() for k, r in results.items()},
        "issues": [i.to_dict() for i in issues],
        "health": health.to_dict(),
    }


class ScanManager:
    """Starts scans in background threads and exposes their progress."""

    def __init__(self, db: Database, demo: bool = False, engine: RulesEngine | None = None) -> None:
        self.db = db
        self.demo = demo
        self.engine = engine or default_engine()
        self.jobs: dict[str, ScanJob] = {}
        self._lock = threading.Lock()

    def running(self) -> ScanJob | None:
        return next((j for j in self.jobs.values() if j.state == "running"), None)

    def start(self, include_benchmarks: bool = True, include_speedtest: bool = False) -> ScanJob:
        with self._lock:
            if (job := self.running()) is not None:
                return job
            job = ScanJob(uuid.uuid4().hex[:12])
            self.jobs[job.job_id] = job
        cols = get_collectors(include_benchmarks=include_benchmarks, include_speedtest=include_speedtest, demo=self.demo)
        job.total = len(cols)
        job.steps = [{"name": c.name, "label": c.label, "state": "pending", "status": None, "duration_ms": None}
                     for c in cols]
        threading.Thread(target=self._run, args=(job, cols), daemon=True, name=f"scan-{job.job_id}").start()
        return job

    def _run(self, job: ScanJob, cols: list[Any]) -> None:
        def progress(event: str, name: str, done: int, total: int, res: SectionResult | None) -> None:
            step = next(s for s in job.steps if s["name"] == name)
            if event == "start":
                step["state"] = "running"
                job.current.append(name)
            else:
                step.update(state="done", status=res.status.value if res else None,
                            duration_ms=res.duration_ms if res else None)
                if name in job.current:
                    job.current.remove(name)
                job.done = done
            job.bump()
        started = time.time()
        try:
            results = run_collectors(cols, progress)
            scan = build_scan(results, self.engine, started, self.demo)
            job.scan_id = self.db.save_scan(scan)
            job.state = "done"
            log.info("Scan %s finished: health %s, %d issues", job.scan_id, scan["health"]["overall"], len(scan["issues"]))
        except Exception as exc:  # noqa: BLE001
            log.exception("Scan failed")
            job.state, job.error = "error", str(exc)
        job.bump()
