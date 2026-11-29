"""API layer: token/host security, scan lifecycle, fixes, AI preview and reports (demo data)."""
from __future__ import annotations

import time

import pytest
from fastapi.testclient import TestClient

from werepair.api.app import create_app
from werepair.storage import Database

TOKEN = "test-token"


@pytest.fixture
def client(tmp_path):
    web = tmp_path / "web"
    web.mkdir()
    (web / "index.html").write_text("<html><head></head><body>ui</body></html>")
    app = create_app(db=Database(tmp_path / "api.db"), token=TOKEN, demo=True, web_dir=web)
    with TestClient(app) as c:
        c.headers["x-wr-token"] = TOKEN
        yield c


def run_scan(client) -> int:
    job = client.post("/api/scan", json={"include_benchmarks": True}).json()
    for _ in range(200):
        snap = client.get(f"/api/scan/jobs/{job['job_id']}").json()
        if snap["state"] != "running":
            break
        time.sleep(0.05)
    assert snap["state"] == "done", snap
    assert snap["percent"] == 100 and all(s["state"] == "done" for s in snap["steps"])
    return snap["scan_id"]


def test_token_and_host_required(client):
    assert client.get("/api/health").status_code == 200
    assert client.get("/api/system", headers={"x-wr-token": "wrong"}).status_code == 401
    assert client.get("/api/system", headers={"host": "evil.com"}).status_code == 403
    assert client.get("/api/system").json()["demo"] is True


def test_index_injects_token(client):
    r = client.get("/")
    assert f'window.__WR_TOKEN__="{TOKEN}"' in r.text and r.headers["cache-control"] == "no-store"


def test_scan_lifecycle_and_history(client):
    sid = run_scan(client)
    scan = client.get(f"/api/scans/{sid}").json()
    assert scan["health"]["overall"] > 0 and scan["issues"]
    assert client.get("/api/scans/latest").json()["id"] == sid
    hist = client.get("/api/scans").json()
    assert hist[0]["id"] == sid and hist[0]["issue_counts"]["critical"] >= 1
    trends = client.get("/api/trends").json()
    assert trends[-1]["disk_free"]["C:\\"] == 8.7


def test_scan_ws_progress(client):
    job = client.post("/api/scan", json={}).json()
    with client.websocket_connect(f"/api/ws/scan/{job['job_id']}?token={TOKEN}") as ws:
        msgs = []
        while True:
            m = ws.receive_json()
            msgs.append(m)
            if m["state"] != "running":
                break
    assert msgs[-1]["state"] == "done" and msgs[-1]["percent"] == 100


def test_ws_rejects_bad_token(client):
    from starlette.websockets import WebSocketDisconnect
    with pytest.raises(WebSocketDisconnect):
        with client.websocket_connect("/api/ws/monitor?token=bad") as ws:
            ws.receive_json()


def test_fix_preview_confirmation_and_dry_run(client):
    run_scan(client)
    p = client.post("/api/fixes/clear_temp_files/preview", json={"params": {}}).json()
    assert p["fix_id"] == "clear_temp_files" and p["steps"]
    assert client.post("/api/fixes/clear_temp_files/run", json={"params": {}}).status_code == 428
    r = client.post("/api/fixes/clear_temp_files/run", json={"params": {}, "dry_run": True}).json()
    assert r["ok"] and r["dry_run"]
    acts = client.get("/api/actions").json()
    assert acts[0]["fix_id"] == "clear_temp_files" and acts[0]["dry_run"] is True
    assert client.post("/api/fixes/restart_service/preview", json={"params": {"name": "a b"}}).status_code == 400
    assert client.post("/api/fixes/nope/preview", json={}).status_code == 404


def test_safe_batch(client):
    run_scan(client)
    r = client.post("/api/safe-fixes/preview")
    assert r.status_code == 200, r.text
    prev = r.json()
    ids = {i["fix_id"] for i in prev["items"]}
    assert "clear_temp_files" in ids and "flush_dns" in ids
    assert "enable_firewall" not in ids and "restart_service" not in ids     # need admin -> never batched
    assert client.post("/api/safe-fixes/run", json={"items": prev["items"]}).status_code == 428
    res = client.post("/api/safe-fixes/run", json={"items": prev["items"], "dry_run": True}).json()
    assert len(res["results"]) == len(prev["items"])


def test_ai_context_preview_redacts(client):
    run_scan(client)
    r = client.post("/api/ai/context", json={}).json()
    assert "ALEX-LAPTOP" in r["raw"] and "ALEX-LAPTOP" not in r["redacted"]
    items = r["items"]
    for i in items:
        i["redact"] = False
    assert "ALEX-LAPTOP" in client.post("/api/ai/redact", json={"text": r["raw"], "items": items}).json()["text"]
    st = client.get("/api/ai/status").json()
    assert set(st["providers"]) == {"gemini", "ollama"}


def test_ai_chat_without_key_is_clear_error(client, monkeypatch):
    from werepair.ai import providers
    monkeypatch.setattr(providers, "get_secret", lambda n: None)
    r = client.post("/api/ai/chat", json={"provider": "gemini", "messages": [{"role": "user", "content": "hi"}]})
    assert r.status_code == 502 and "API key" in r.json()["detail"]


def test_online_features_switch(client):
    client.put("/api/settings", json={"online_features": False, "not_a_setting": 1})
    s = client.get("/api/settings").json()
    assert s["online_features"] is False and "not_a_setting" not in s
    r = client.post("/api/ai/chat", json={"provider": "gemini", "messages": [{"role": "user", "content": "hi"}]})
    assert r.status_code == 409


def test_search_and_reports(client):
    sid = run_scan(client)
    scan = client.get(f"/api/scans/{sid}").json()
    issue = scan["issues"][0]
    res = client.post("/api/search", json={"query": issue["search_query"], "issue_id": issue["id"]}).json()
    assert res["results"] and res["provider"]
    for fmt, magic in (("json", b"{"), ("html", b"<!DOCTYPE"), ("pdf", b"%PDF")):
        r = client.get(f"/api/reports/{sid}.{fmt}")
        assert r.status_code == 200 and r.content.startswith(magic) and "attachment" in r.headers["content-disposition"]
    assert client.get(f"/api/reports/{sid}.exe").status_code == 400
