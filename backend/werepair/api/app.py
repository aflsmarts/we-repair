"""Local HTTP API (FastAPI) consumed by the React UI inside the pywebview window.

Security: the server listens on 127.0.0.1 only, checks the Host header (DNS-rebinding defence) and
requires a random per-launch token on every API call, so other web pages or local users' browsers
cannot trigger scans or fixes. The token is injected into index.html, which only same-origin code
can read.
"""
from __future__ import annotations

import asyncio
import logging
import secrets as pysecrets
import time
from pathlib import Path
from typing import Any

from fastapi import Body, FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import HTMLResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from werepair import APP_NAME, __version__
from werepair.ai import secrets as secret_store
from werepair.ai.context import SYSTEM_PROMPT, build_context
from werepair.ai.providers import AIError, ChatMessage, make_provider
from werepair.ai.redact import SensitiveItem, find_sensitive, redact
from werepair.core.monitor import LiveMonitor
from werepair.core.platform import data_dir, is_admin, platform_key, resource_path
from werepair.core.scanner import ScanManager
from werepair.fixes.service import ConfirmationRequired, FixService, UnknownFix
from werepair.reports import render
from werepair.search.fetch import FetchError, Fetcher
from werepair.search.providers import get_provider
from werepair.storage import Database

log = logging.getLogger(__name__)

DEFAULT_SETTINGS: dict[str, Any] = {
    "theme": "system",
    "dry_run_default": False,
    "include_benchmarks": True,
    "include_speedtest": False,
    "online_features": True,
    "ai_provider": "gemini",
    "gemini_model": "gemini-flash-latest",
    "ollama_url": "http://127.0.0.1:11434",
    "ollama_model": "llama3.2",
    "redact_defaults": {"hostname": True, "username": True, "serial": True, "mac": True, "ip": True, "ssid": True},
}


# ------------------------------------------------------------------ request models
class ScanRequest(BaseModel):
    include_benchmarks: bool | None = None
    include_speedtest: bool | None = None


class FixRequest(BaseModel):
    params: dict[str, Any] = Field(default_factory=dict)
    dry_run: bool = False
    confirmed: bool = False
    allow_no_restore_point: bool = False
    issue_id: str | None = None


class BatchItem(BaseModel):
    fix_id: str
    params: dict[str, Any] = Field(default_factory=dict)
    issue_id: str | None = None


class BatchRequest(BaseModel):
    items: list[BatchItem]
    dry_run: bool = False
    confirmed: bool = False


class ContextRequest(BaseModel):
    scan_id: int | None = None
    issue_id: str | None = None


class RedactRequest(BaseModel):
    text: str
    items: list[dict[str, Any]]


class ChatRequest(BaseModel):
    provider: str | None = None
    context: str = ""           # exactly what the user approved in the preview
    messages: list[dict[str, str]]


class SearchRequest(BaseModel):
    query: str
    scan_id: int | None = None
    issue_id: str | None = None


class SummarizeRequest(BaseModel):
    url: str
    use_ai: bool = False
    provider: str | None = None


class SecretRequest(BaseModel):
    value: str


def create_app(db: Database | None = None, token: str | None = None, demo: bool = False,
               web_dir: Path | None = None, port_holder: dict[str, int] | None = None) -> FastAPI:
    """Build the FastAPI app. ``port_holder['port']`` is used for the Host-header check."""
    db = db or Database()
    token = token or pysecrets.token_urlsafe(32)
    scans = ScanManager(db, demo=demo)
    fixes = FixService(store=db)
    monitor = LiveMonitor()
    fetcher = Fetcher(cache_get=db.cache_get, cache_put=db.cache_put)
    web_dir = web_dir or resource_path("web")
    app = FastAPI(title=APP_NAME, version=__version__, docs_url=None, redoc_url=None, openapi_url=None)
    app.state.token, app.state.db, app.state.scans, app.state.fixes = token, db, scans, fixes

    def settings() -> dict[str, Any]:
        s = {**DEFAULT_SETTINGS, **db.get_settings()}
        s["redact_defaults"] = {**DEFAULT_SETTINGS["redact_defaults"], **(s.get("redact_defaults") or {})}
        return s

    def scan_or_404(scan_id: int | None) -> dict[str, Any]:
        scan = db.get_scan(scan_id) if scan_id else db.latest_scan()
        if not scan:
            raise HTTPException(404, "No scan found. Run a scan first.")
        return scan

    # ------------------------------------------------------------------ security middleware
    @app.middleware("http")
    async def guard(request: Request, call_next: Any) -> Any:
        host = (request.headers.get("host") or "").split(":")[0]
        if host not in ("127.0.0.1", "localhost", "testserver"):
            return JSONResponse({"detail": "Forbidden host"}, status_code=403)
        path = request.url.path
        if path.startswith("/api/") and path != "/api/health":
            if not pysecrets.compare_digest(request.headers.get("x-wr-token", ""), token):
                return JSONResponse({"detail": "Missing or invalid token"}, status_code=401)
        resp = await call_next(request)
        resp.headers["X-Content-Type-Options"] = "nosniff"
        resp.headers["Referrer-Policy"] = "no-referrer"
        return resp

    def ws_authorized(ws: WebSocket) -> bool:
        return pysecrets.compare_digest(ws.query_params.get("token", ""), token)

    # ------------------------------------------------------------------ system
    @app.get("/api/health")
    def health() -> dict[str, Any]:
        return {"ok": True, "version": __version__}

    @app.get("/api/system")
    def system() -> dict[str, Any]:
        return {"app": APP_NAME, "version": __version__, "platform": "windows" if demo else platform_key(),
                "real_platform": platform_key(), "demo": demo, "elevated": is_admin(), "data_dir": str(data_dir()),
                "keyring": secret_store.keyring_available()}

    @app.get("/api/settings")
    def get_settings() -> dict[str, Any]:
        s = settings()
        s["gemini_key_set"] = bool(secret_store.get_secret("gemini_api_key"))
        return s

    @app.put("/api/settings")
    def put_settings(values: dict[str, Any] = Body(...)) -> dict[str, Any]:
        allowed = {k: v for k, v in values.items() if k in DEFAULT_SETTINGS}
        db.set_settings(allowed)
        return get_settings()

    @app.put("/api/secrets/gemini")
    def put_gemini_key(req: SecretRequest) -> dict[str, Any]:
        value = req.value.strip()
        if not value or len(value) > 200:
            raise HTTPException(400, "Enter a valid API key.")
        try:
            secret_store.set_secret("gemini_api_key", value)
        except secret_store.SecretStoreUnavailable as exc:
            raise HTTPException(409, str(exc)) from exc
        return {"ok": True}

    @app.delete("/api/secrets/gemini")
    def delete_gemini_key() -> dict[str, Any]:
        secret_store.delete_secret("gemini_api_key")
        return {"ok": True}

    # ------------------------------------------------------------------ scans
    @app.post("/api/scan")
    def start_scan(req: ScanRequest | None = None) -> dict[str, Any]:
        s = settings()
        req = req or ScanRequest()
        job = scans.start(include_benchmarks=s["include_benchmarks"] if req.include_benchmarks is None else req.include_benchmarks,
                          include_speedtest=s["include_speedtest"] if req.include_speedtest is None else req.include_speedtest)
        return job.snapshot()

    @app.get("/api/scan/jobs/{job_id}")
    def scan_job(job_id: str) -> dict[str, Any]:
        job = scans.jobs.get(job_id)
        if not job:
            raise HTTPException(404, "Unknown scan job")
        return job.snapshot()

    @app.get("/api/scan/running")
    def scan_running() -> dict[str, Any]:
        job = scans.running()
        return job.snapshot() if job else {"state": "idle"}

    @app.websocket("/api/ws/scan/{job_id}")
    async def ws_scan(ws: WebSocket, job_id: str) -> None:
        if not ws_authorized(ws):
            await ws.close(code=4401)
            return
        await ws.accept()
        job = scans.jobs.get(job_id)
        if not job:
            await ws.close(code=4404)
            return
        last = -1
        try:
            while True:
                if job.version != last:
                    last = job.version
                    await ws.send_json(job.snapshot())
                    if job.state != "running":
                        break
                await asyncio.sleep(0.2)
        except WebSocketDisconnect:
            return
        await ws.close()

    @app.get("/api/scans")
    def list_scans(limit: int = 100) -> list[dict[str, Any]]:
        return db.list_scans(limit)

    @app.get("/api/scans/latest")
    def latest_scan() -> dict[str, Any] | None:
        """The most recent scan, or null before the first scan (not an error)."""
        return db.latest_scan()

    @app.get("/api/scans/{scan_id}")
    def get_scan(scan_id: int) -> dict[str, Any]:
        return scan_or_404(scan_id)

    @app.delete("/api/scans")
    def clear_scans() -> dict[str, Any]:
        db.delete_scans()
        return {"ok": True}

    @app.get("/api/trends")
    def trends(limit: int = 60) -> list[dict[str, Any]]:
        return db.trends(limit)

    @app.get("/api/reports/{scan_id}.{fmt}")
    def report(scan_id: int, fmt: str) -> Response:
        scan = scan_or_404(scan_id)
        stamp = time.strftime("%Y%m%d-%H%M", time.localtime(scan["started_at"]))
        if fmt == "json":
            body, mime = render.to_json(scan), "application/json"
        elif fmt == "html":
            body, mime = render.to_html(scan), "text/html; charset=utf-8"
        elif fmt == "pdf":
            body, mime = render.to_pdf(scan), "application/pdf"
        else:
            raise HTTPException(400, "Format must be pdf, html or json")
        return Response(body, media_type=mime,
                        headers={"Content-Disposition": f'attachment; filename="WeRepair-report-{stamp}.{fmt}"'})

    # ------------------------------------------------------------------ fixes
    @app.get("/api/fixes")
    def fix_catalog() -> list[dict[str, Any]]:
        return fixes.catalog()

    @app.post("/api/fixes/{fix_id}/preview")
    def fix_preview(fix_id: str, req: FixRequest) -> dict[str, Any]:
        try:
            return fixes.preview(fix_id, req.params)
        except UnknownFix as exc:
            raise HTTPException(404, f"Unknown fix {fix_id}") from exc
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc

    @app.post("/api/fixes/{fix_id}/run")
    def fix_run(fix_id: str, req: FixRequest) -> dict[str, Any]:
        try:
            return fixes.execute(fix_id, req.params, dry_run=req.dry_run, confirmed=req.confirmed,
                                 allow_no_restore_point=req.allow_no_restore_point, issue_id=req.issue_id)
        except UnknownFix as exc:
            raise HTTPException(404, f"Unknown fix {fix_id}") from exc
        except ConfirmationRequired as exc:
            raise HTTPException(428, str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc

    @app.post("/api/safe-fixes/preview")
    def safe_batch_preview(scan_id: int | None = None) -> dict[str, Any]:
        """All fixes from the latest scan that are safe to apply together (no admin, low risk)."""
        scan = scan_or_404(scan_id)
        items, seen = [], set()
        for i in scan["issues"]:
            f = i.get("fix")
            if not f:
                continue
            key = (f["id"], repr(sorted(f["params"].items())))
            try:
                fix = fixes.get(f["id"])
                clean = fix.validate(f["params"])
            except (UnknownFix, ValueError):
                continue
            if key in seen or not fix.supported() or not fix.is_safe_auto(clean):
                continue
            seen.add(key)
            items.append({"fix_id": f["id"], "params": clean, "issue_id": i["id"], "issue_title": i["title"],
                          "plan": fixes.preview(f["id"], clean)})
        return {"scan_id": scan["id"], "items": items}

    @app.post("/api/safe-fixes/run")
    def safe_batch_run(req: BatchRequest) -> dict[str, Any]:
        if not req.dry_run and not req.confirmed:
            raise HTTPException(428, "Confirm before running fixes.")
        results = []
        for it in req.items:
            fix = fixes.get(it.fix_id)
            if not fix.is_safe_auto(fix.validate(it.params)):
                results.append({"fix_id": it.fix_id, "ok": False, "message": "Not eligible for batch fixing."})
                continue
            r = fixes.execute(it.fix_id, it.params, dry_run=req.dry_run, confirmed=True, issue_id=it.issue_id)
            results.append({"fix_id": it.fix_id, "issue_id": it.issue_id, **r})
        return {"results": results}

    @app.get("/api/actions")
    def actions(limit: int = 200) -> list[dict[str, Any]]:
        return db.list_actions(limit)

    @app.post("/api/actions/{action_id}/undo")
    def undo(action_id: int) -> dict[str, Any]:
        try:
            return fixes.undo(action_id)
        except KeyError as exc:
            raise HTTPException(404, "Unknown action") from exc

    # ------------------------------------------------------------------ AI
    @app.get("/api/ai/status")
    def ai_status() -> dict[str, Any]:
        s = settings()
        out = {}
        for name in ("gemini", "ollama"):
            p = make_provider(name, s)
            out[name] = {"label": p.label, "local": p.local, **p.status()}
        return {"active": s["ai_provider"], "providers": out, "online_features": s["online_features"]}

    @app.post("/api/ai/context")
    def ai_context(req: ContextRequest) -> dict[str, Any]:
        """Build the context and list the identifiers found, so the UI can preview/redact before sending."""
        scan = scan_or_404(req.scan_id)
        defaults = settings()["redact_defaults"]
        items = find_sensitive(scan)
        for it in items:
            it.redact = bool(defaults.get(it.kind, True))
        raw = build_context(scan, req.issue_id)
        return {"scan_id": scan["id"], "raw": raw, "items": [i.to_dict() for i in items],
                "redacted": redact(raw, items)}

    @app.post("/api/ai/redact")
    def ai_redact(req: RedactRequest) -> dict[str, str]:
        return {"text": redact(req.text, [SensitiveItem(**i) for i in req.items])}

    @app.post("/api/ai/chat")
    def ai_chat(req: ChatRequest) -> dict[str, Any]:
        s = settings()
        provider_name = req.provider or s["ai_provider"]
        provider = make_provider(provider_name, s)
        if not provider.local and not s["online_features"]:
            raise HTTPException(409, "Online features are turned off in Settings.")
        msgs = [ChatMessage(m["role"], m["content"]) for m in req.messages if m.get("content")]
        if not msgs:
            raise HTTPException(400, "Empty message")
        if req.context:
            msgs[0] = ChatMessage(msgs[0].role, f"Scan context (approved by the user):\n{req.context}\n\n---\n{msgs[0].content}")
        system_prompt = SYSTEM_PROMPT
        try:
            reply = provider.chat(system_prompt, msgs)
        except AIError as exc:
            raise HTTPException(502, str(exc)) from exc
        log.info("AI chat via %s (%d chars of context sent)", provider_name, len(req.context))
        return {"reply": reply, "provider": provider_name, "label": provider.label, "origin": "ai"}

    # ------------------------------------------------------------------ online search
    @app.post("/api/search")
    def search(req: SearchRequest) -> dict[str, Any]:
        scan = db.get_scan(req.scan_id) if req.scan_id else db.latest_scan()
        issue = next((i for i in (scan or {}).get("issues", []) if i["id"] == req.issue_id), None)
        provider = get_provider(settings().get("search_provider", "curated"))
        results = provider.search(req.query, issue, scan)
        return {"provider": provider.label, "results": [r.to_dict() for r in results]}

    @app.post("/api/search/summarize")
    def summarize(req: SummarizeRequest) -> dict[str, Any]:
        s = settings()
        if not s["online_features"]:
            raise HTTPException(409, "Online features are turned off in Settings.")
        try:
            doc = fetcher.fetch(req.url)
        except FetchError as exc:
            raise HTTPException(422, str(exc)) from exc
        excerpt = "\n\n".join(p for p in doc["text"].split("\n\n") if len(p) > 60)[:1500]
        out: dict[str, Any] = {"url": doc["url"], "title": doc["title"], "excerpt": excerpt, "cached": doc["cached"],
                               "summary": None}
        if req.use_ai:
            provider = make_provider(req.provider or s["ai_provider"], s)
            try:
                out["summary"] = provider.chat(
                    "Summarise this support article for a non-technical PC user in 5 short bullet points, "
                    "keeping any exact commands or menu paths. Do not add information that is not in the text.",
                    [ChatMessage("user", f"Title: {doc['title']}\n\n{doc['text'][:8000]}")])
                out["summary_provider"] = provider.label
            except AIError as exc:
                out["summary_error"] = str(exc)
        return out

    # ------------------------------------------------------------------ live monitor
    @app.get("/api/monitor/snapshot")
    def monitor_snapshot() -> dict[str, Any]:
        return {"history": list(monitor.history)}

    @app.websocket("/api/ws/monitor")
    async def ws_monitor(ws: WebSocket) -> None:
        if not ws_authorized(ws):
            await ws.close(code=4401)
            return
        await ws.accept()
        monitor.subscribe()
        last = 0.0
        try:
            await ws.send_json({"history": list(monitor.history)})
            while True:
                sample = await asyncio.to_thread(monitor.wait_next, last, 3.0)
                if sample:
                    last = sample["ts"]
                    await ws.send_json({"sample": sample})
        except (WebSocketDisconnect, RuntimeError):
            pass
        finally:
            monitor.unsubscribe()

    # ------------------------------------------------------------------ UI
    index_file = web_dir / "index.html"

    @app.get("/", response_class=HTMLResponse)
    def index() -> HTMLResponse:
        if not index_file.exists():
            return HTMLResponse("<h1>We Repair</h1><p>The UI has not been built. Run <code>npm run build</code> in "
                                "<code>frontend/</code>.</p>", status_code=503)
        html = index_file.read_text(encoding="utf-8").replace(
            "</head>", f'<script>window.__WR_TOKEN__="{token}";</script></head>', 1)
        return HTMLResponse(html, headers={"Cache-Control": "no-store"})

    @app.get("/favicon.svg")
    def favicon() -> Response:
        f = web_dir / "favicon.svg"
        if not f.exists():
            raise HTTPException(404)
        return Response(f.read_bytes(), media_type="image/svg+xml")

    if (web_dir / "assets").exists():
        app.mount("/assets", StaticFiles(directory=web_dir / "assets"), name="assets")
    return app
