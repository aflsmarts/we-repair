"""Low-overhead live metrics sampler (shared by all Live Monitor clients)."""
from __future__ import annotations

import threading
import time
from collections import deque
from typing import Any

import psutil

from werepair.collectors import sensors


class LiveMonitor:
    """Samples CPU/RAM/disk/network once per second while at least one client is subscribed.

    Temperatures are read every ``temp_interval`` seconds only, because on Windows they come from
    WMI and are comparatively expensive.
    """

    def __init__(self, interval: float = 1.0, temp_interval: float = 5.0, history: int = 120) -> None:
        self.interval, self.temp_interval = interval, temp_interval
        self.history: deque[dict[str, Any]] = deque(maxlen=history)
        self._subscribers = 0
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None
        self._cond = threading.Condition()
        self._temp: float | None = None
        self._gpu_temp: float | None = None
        self._last_temp = 0.0

    def subscribe(self) -> None:
        with self._lock:
            self._subscribers += 1
            if self._thread is None or not self._thread.is_alive():
                self._thread = threading.Thread(target=self._loop, daemon=True, name="live-monitor")
                self._thread.start()

    def unsubscribe(self) -> None:
        with self._lock:
            self._subscribers = max(0, self._subscribers - 1)

    def wait_next(self, after_ts: float, timeout: float = 3.0) -> dict[str, Any] | None:
        with self._cond:
            self._cond.wait_for(lambda: self.history and self.history[-1]["ts"] > after_ts, timeout=timeout)
            return self.history[-1] if self.history and self.history[-1]["ts"] > after_ts else None

    def _loop(self) -> None:
        psutil.cpu_percent(None)
        prev_disk = psutil.disk_io_counters()
        prev_net = psutil.net_io_counters()
        prev_t = time.time()
        while True:
            with self._lock:
                if self._subscribers == 0:
                    self._thread = None
                    return
            time.sleep(self.interval)
            now = time.time()
            dt = max(1e-3, now - prev_t)
            disk = psutil.disk_io_counters()
            net = psutil.net_io_counters()
            if now - self._last_temp >= self.temp_interval:
                self._temp = sensors.cpu_temperature()
                gt = sensors.gpu_temperatures()
                self._gpu_temp = gt[0] if gt else None
                self._last_temp = now
            vm = psutil.virtual_memory()
            sample = {
                "ts": now,
                "cpu": psutil.cpu_percent(None),
                "per_core": psutil.cpu_percent(None, percpu=True),
                "ram": vm.percent,
                "ram_used_gb": round(vm.used / 1024**3, 2),
                "disk_read_mbs": round(((disk.read_bytes - prev_disk.read_bytes) / dt) / 1024**2, 2) if disk and prev_disk else None,
                "disk_write_mbs": round(((disk.write_bytes - prev_disk.write_bytes) / dt) / 1024**2, 2) if disk and prev_disk else None,
                "net_down_mbps": round(((net.bytes_recv - prev_net.bytes_recv) * 8 / dt) / 1e6, 3),
                "net_up_mbps": round(((net.bytes_sent - prev_net.bytes_sent) * 8 / dt) / 1e6, 3),
                "cpu_temp": self._temp,
                "gpu_temp": self._gpu_temp,
            }
            prev_disk, prev_net, prev_t = disk, net, now
            with self._cond:
                self.history.append(sample)
                self._cond.notify_all()
