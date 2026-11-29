"""Local SQLite storage: scan history, action log, search cache and settings."""
from __future__ import annotations

import json
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any

from werepair.core.platform import data_dir

SCHEMA = """
CREATE TABLE IF NOT EXISTS scans (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  started_at REAL NOT NULL,
  finished_at REAL,
  platform TEXT,
  demo INTEGER DEFAULT 0,
  health INTEGER,
  categories TEXT,
  issue_counts TEXT,
  result TEXT
);
CREATE TABLE IF NOT EXISTS actions (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  ts REAL NOT NULL,
  fix_id TEXT NOT NULL,
  title TEXT,
  issue_id TEXT,
  params TEXT,
  dry_run INTEGER,
  ok INTEGER,
  status TEXT,
  message TEXT,
  actions TEXT,
  output TEXT,
  undo_data TEXT,
  reversible INTEGER,
  undone INTEGER DEFAULT 0,
  undone_at REAL,
  undo_result TEXT
);
CREATE TABLE IF NOT EXISTS search_cache (
  key TEXT PRIMARY KEY,
  ts REAL NOT NULL,
  value TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS settings (
  key TEXT PRIMARY KEY,
  value TEXT NOT NULL
);
"""


class Database:
    """Thread-safe wrapper around one SQLite connection."""

    def __init__(self, path: Path | None = None) -> None:
        self.path = path or (data_dir() / "werepair.db")
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(self.path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        with self._lock:
            self._conn.executescript(SCHEMA)
            self._conn.commit()

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    def _exec(self, sql: str, args: tuple[Any, ...] = ()) -> sqlite3.Cursor:
        with self._lock:
            cur = self._conn.execute(sql, args)
            self._conn.commit()
            return cur

    def _all(self, sql: str, args: tuple[Any, ...] = ()) -> list[sqlite3.Row]:
        with self._lock:
            return self._conn.execute(sql, args).fetchall()

    # ------------------------------------------------------------------ scans
    def save_scan(self, scan: dict[str, Any]) -> int:
        counts = {"critical": 0, "warning": 0, "info": 0}
        for i in scan.get("issues", []):
            counts[i["severity"]] = counts.get(i["severity"], 0) + 1
        cur = self._exec(
            "INSERT INTO scans (started_at, finished_at, platform, demo, health, categories, issue_counts, result) "
            "VALUES (?,?,?,?,?,?,?,?)",
            (scan["started_at"], scan.get("finished_at"), scan.get("platform"), int(bool(scan.get("demo"))),
             scan["health"]["overall"], json.dumps(scan["health"]["categories"]), json.dumps(counts), json.dumps(scan)))
        return int(cur.lastrowid)

    def list_scans(self, limit: int = 100) -> list[dict[str, Any]]:
        rows = self._all("SELECT id, started_at, finished_at, platform, demo, health, categories, issue_counts "
                         "FROM scans ORDER BY id DESC LIMIT ?", (limit,))
        return [{**dict(r), "categories": json.loads(r["categories"] or "{}"),
                 "issue_counts": json.loads(r["issue_counts"] or "{}"), "demo": bool(r["demo"])} for r in rows]

    def get_scan(self, scan_id: int) -> dict[str, Any] | None:
        rows = self._all("SELECT id, result FROM scans WHERE id = ?", (scan_id,))
        if not rows:
            return None
        return {**json.loads(rows[0]["result"]), "id": rows[0]["id"]}

    def latest_scan(self) -> dict[str, Any] | None:
        rows = self._all("SELECT id FROM scans ORDER BY id DESC LIMIT 1")
        return self.get_scan(rows[0]["id"]) if rows else None

    def delete_scans(self) -> None:
        self._exec("DELETE FROM scans")

    def trends(self, limit: int = 60) -> list[dict[str, Any]]:
        """Per-scan health, category scores, disk free and temperatures for trend charts (oldest first)."""
        rows = self._all("SELECT id, started_at, health, categories, result FROM scans ORDER BY id DESC LIMIT ?", (limit,))
        out = []
        for r in reversed(rows):
            res = json.loads(r["result"])
            secs = {k: v.get("data", {}) for k, v in res.get("sections", {}).items()}
            vols = {v["mount"]: v["free_percent"] for v in secs.get("storage", {}).get("volumes", [])}
            gpus = secs.get("gpu", {}).get("gpus", [])
            disks = [d.get("temperature_c") for d in secs.get("storage", {}).get("physical", []) if d.get("temperature_c")]
            out.append({"id": r["id"], "ts": r["started_at"], "health": r["health"],
                        "categories": json.loads(r["categories"] or "{}"), "disk_free": vols,
                        "cpu_temp": secs.get("cpu", {}).get("temperature_c"),
                        "gpu_temp": next((g.get("temperature_c") for g in gpus if g.get("temperature_c")), None),
                        "disk_temp": max(disks) if disks else None})
        return out

    # ------------------------------------------------------------------ actions
    def log_action(self, rec: dict[str, Any]) -> int:
        cur = self._exec(
            "INSERT INTO actions (ts, fix_id, title, issue_id, params, dry_run, ok, status, message, actions, output, "
            "undo_data, reversible) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (time.time(), rec["fix_id"], rec.get("title"), rec.get("issue_id"), json.dumps(rec.get("params") or {}),
             int(bool(rec.get("dry_run"))), int(bool(rec.get("ok"))), rec.get("status") or "", rec.get("message"),
             json.dumps(rec.get("actions") or []), rec.get("output") or "",
             None if rec.get("undo_data") is None else json.dumps(rec["undo_data"]), int(bool(rec.get("reversible")))))
        return int(cur.lastrowid)

    def _action_row(self, r: sqlite3.Row) -> dict[str, Any]:
        d = dict(r)
        for k in ("params", "actions", "undo_result"):
            d[k] = json.loads(d[k]) if d.get(k) else ({} if k != "actions" else [])
        d["undo_data"] = json.loads(d["undo_data"]) if d.get("undo_data") else None
        for k in ("dry_run", "ok", "reversible", "undone"):
            d[k] = bool(d[k])
        d["can_undo"] = d["ok"] and d["reversible"] and not d["dry_run"] and not d["undone"]
        return d

    def list_actions(self, limit: int = 200) -> list[dict[str, Any]]:
        return [self._action_row(r) for r in self._all("SELECT * FROM actions ORDER BY id DESC LIMIT ?", (limit,))]

    def get_action(self, action_id: int) -> dict[str, Any] | None:
        rows = self._all("SELECT * FROM actions WHERE id = ?", (action_id,))
        return self._action_row(rows[0]) if rows else None

    def mark_undone(self, action_id: int, result: dict[str, Any]) -> None:
        self._exec("UPDATE actions SET undone = 1, undone_at = ?, undo_result = ? WHERE id = ?",
                   (time.time(), json.dumps(result), action_id))

    # ------------------------------------------------------------------ cache & settings
    def cache_get(self, key: str, max_age: float) -> Any:
        rows = self._all("SELECT ts, value FROM search_cache WHERE key = ?", (key,))
        if rows and time.time() - rows[0]["ts"] < max_age:
            return json.loads(rows[0]["value"])
        return None

    def cache_put(self, key: str, value: Any) -> None:
        self._exec("INSERT OR REPLACE INTO search_cache (key, ts, value) VALUES (?,?,?)", (key, time.time(), json.dumps(value)))

    def get_settings(self) -> dict[str, Any]:
        return {r["key"]: json.loads(r["value"]) for r in self._all("SELECT key, value FROM settings")}

    def set_settings(self, values: dict[str, Any]) -> None:
        for k, v in values.items():
            self._exec("INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)", (k, json.dumps(v)))
