"""Collector framework.

A collector gathers one *section* of system information (e.g. ``cpu`` or ``security``) and
returns a plain dict. Collectors never raise to the caller: the runner converts failures into
``unavailable`` / ``error`` sections so a broken sensor never stops a scan.

Missing individual values are reported as ``None`` and rendered by the UI as "Not available".
"""
from __future__ import annotations

import logging
import time
from abc import ABC, abstractmethod
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeout
from typing import Any, Callable, Iterable

from werepair.core.models import SectionResult, SectionStatus

log = logging.getLogger(__name__)


class NotAvailable(Exception):
    """Raised by a collector when its data source does not exist on this machine."""


class Collector(ABC):
    """Base class for all collectors."""

    #: section key used in scan results and rules (``cpu``, ``storage`` ...)
    name: str = ""
    #: human-readable label shown in the scan progress list
    label: str = ""
    #: platforms this collector supports: subset of {"windows", "linux", "macos"}
    platforms: frozenset[str] = frozenset({"windows", "linux", "macos"})
    #: seconds before the runner gives up on this collector
    timeout: float = 30.0
    #: only run when the user asks for it (e.g. network speed test)
    optional: bool = False

    @abstractmethod
    def collect(self) -> dict[str, Any]:
        """Return the section data. Raise :class:`NotAvailable` if it does not apply."""

    def run(self) -> SectionResult:
        """Run :meth:`collect` and wrap the outcome in a :class:`SectionResult`."""
        started = time.perf_counter()
        try:
            data = self.collect()
            status = SectionStatus.PARTIAL if _has_missing(data) else SectionStatus.OK
            return SectionResult(self.name, self.label, status, data, None, _ms(started))
        except NotAvailable as exc:
            return SectionResult(self.name, self.label, SectionStatus.UNAVAILABLE, {}, str(exc) or "Not available",
                                 _ms(started))
        except Exception as exc:  # noqa: BLE001 - collectors must never crash a scan
            log.exception("Collector %s failed", self.name)
            return SectionResult(self.name, self.label, SectionStatus.ERROR, {}, f"{type(exc).__name__}: {exc}",
                                 _ms(started))


def _ms(started: float) -> int:
    return int((time.perf_counter() - started) * 1000)


def _has_missing(data: Any, depth: int = 0) -> bool:
    """True if any top-level scalar value is None (shown as 'Not available')."""
    if depth > 0 or not isinstance(data, dict):
        return False
    return any(v is None for v in data.values())


ProgressCallback = Callable[[str, str, int, int, SectionResult | None], None]


def run_collectors(collectors: Iterable[Collector], progress: ProgressCallback | None = None,
                   max_workers: int = 4) -> dict[str, SectionResult]:
    """Run collectors in a small thread pool, honouring each collector's timeout.

    ``progress(event, name, done, total, result)`` is called with ``event`` in
    ``{"start", "done"}`` so the UI can show a live progress bar.
    """
    items = list(collectors)
    total = len(items)
    results: dict[str, SectionResult] = {}
    done = 0
    pool = ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix="collector")

    def start_and_run(c: Collector) -> SectionResult:
        if progress:
            progress("start", c.name, 0, total, None)
        return c.run()

    try:
        futures = [(c, pool.submit(start_and_run, c)) for c in items]
        for c, fut in futures:
            try:
                res = fut.result(timeout=c.timeout)
            except FutureTimeout:
                # The worker thread may keep running; we stop waiting and never block the scan on it.
                res = SectionResult(c.name, c.label, SectionStatus.ERROR, {}, f"Timed out after {c.timeout:.0f}s")
            results[c.name] = res
            done += 1
            if progress:
                progress("done", c.name, done, total, res)
    finally:
        pool.shutdown(wait=False, cancel_futures=True)
    return results
