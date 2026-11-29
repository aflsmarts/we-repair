"""Smoke-test a built executable: start it headless, run a REAL scan of this machine, export reports.

Used by CI on a Windows runner, so the Windows collectors run against real WMI/PowerShell.

    python scripts/ci_exe_smoke.py dist/WeRepair.exe --out dist
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from pathlib import Path

import httpx

CORE = ("cpu", "memory", "storage", "os", "network", "processes")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("exe")
    ap.add_argument("--out", default="dist")
    ap.add_argument("--port", type=int, default=8799)
    args = ap.parse_args()
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    base = f"http://127.0.0.1:{args.port}"
    headers = {"x-wr-token": "ci"}
    proc = subprocess.Popen([args.exe, "--server-only", "--port", str(args.port), "--token", "ci"])
    try:
        for _ in range(180):
            try:
                if httpx.get(f"{base}/api/health", timeout=1).status_code == 200:
                    break
            except httpx.HTTPError:
                pass
            time.sleep(0.5)
        else:
            print("Executable did not start within 90 s")
            return 1
        print("Started:", httpx.get(f"{base}/api/system", headers=headers).json())
        assert "window.__WR_TOKEN__" in httpx.get(f"{base}/").text, "UI not bundled"

        job = httpx.post(f"{base}/api/scan", headers=headers, json={"include_benchmarks": True}).json()
        started = time.time()
        while True:
            snap = httpx.get(f"{base}/api/scan/jobs/{job['job_id']}", headers=headers).json()
            if snap["state"] != "running":
                break
            if time.time() - started > 420:
                print("Scan did not finish in 7 minutes")
                return 1
            time.sleep(1)
        print(f"Scan state: {snap['state']} in {time.time() - started:.0f}s")
        if snap["state"] != "done":
            print(snap.get("error"))
            return 1
        scan = httpx.get(f"{base}/api/scans/{snap['scan_id']}", headers=headers).json()
        print(f"\nHealth score: {scan['health']['overall']}  {scan['health']['categories']}\n")
        print(f"{'section':12} {'status':12} {'ms':>7}  error")
        failures = []
        for name, sec in scan["sections"].items():
            err = " ".join((sec["error"] or "").split())[:400]
            print(f"{name:12} {sec['status']:12} {sec['duration_ms']:7}  {err}")
            if name in CORE and sec["status"] not in ("ok", "partial"):
                failures.append(name)
        print(f"\n{len(scan['issues'])} issues:")
        for i in scan["issues"]:
            print(f"  [{i['severity']:8}] {i['title']}")
        for fmt in ("json", "html", "pdf"):
            r = httpx.get(f"{base}/api/reports/{scan['id']}.{fmt}", headers=headers, timeout=60)
            r.raise_for_status()
            (out / f"ci-scan-report.{fmt}").write_bytes(r.content)
        dry = httpx.post(f"{base}/api/fixes/flush_dns/run", headers=headers, json={"dry_run": True}).json()
        print("\nDry-run fix:", dry["message"], dry["actions"])
        (out / "ci-sections.json").write_text(json.dumps({k: v["data"] for k, v in scan["sections"].items()}, indent=1))
        if failures:
            print("Core collectors failed:", failures)
            return 1
        return 0
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()


if __name__ == "__main__":
    sys.exit(main())
