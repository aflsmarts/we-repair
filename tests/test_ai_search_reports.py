"""Privacy redaction, AI providers (HTTP mocked), search providers, fetch rules and report export."""
from __future__ import annotations

import json

import httpx
import pytest

from werepair.ai import providers, secrets
from werepair.ai.context import build_context
from werepair.ai.providers import AIError, ChatMessage, GeminiProvider, OllamaProvider
from werepair.ai.redact import find_sensitive, redact
from werepair.reports import render
from werepair.search.fetch import FetchError, Fetcher, domain_allowed, extract_text
from werepair.search.providers import CuratedLinksProvider


def test_find_and_redact_identifiers(demo_scan):
    items = find_sensitive(demo_scan)
    kinds = {i.kind for i in items}
    assert {"hostname", "username", "serial", "mac", "ip", "ssid"} <= kinds
    ctx = build_context(demo_scan)
    assert "ALEX-LAPTOP" in ctx and "9XK2LM3" in ctx
    red = redact(ctx, items)
    for i in items:
        assert i.value.lower() not in red.lower(), i
    assert "[PC-NAME]" in red and "[USER]" in red


def test_redaction_can_be_toggled_and_respects_word_boundaries(demo_scan):
    items = [i.to_dict() for i in find_sensitive(demo_scan)]
    for i in items:
        i["redact"] = i["kind"] != "hostname"
    red = redact("ALEX-LAPTOP user alex, Alexander stays", items)
    assert "[PC-NAME]" not in red and "[USER]," in red and "Alexander" in red


def test_context_focuses_issue(demo_scan):
    issue = demo_scan["issues"][0]
    ctx = build_context(demo_scan, issue["id"])
    assert "The user is asking about this issue" in ctx and issue["title"] in ctx


def _mock_client(handler):
    return httpx.Client(transport=httpx.MockTransport(handler))


def test_gemini_request_and_reply(monkeypatch):
    monkeypatch.setattr(providers, "get_secret", lambda n: "KEY123")
    seen = {}

    def handler(req: httpx.Request):
        seen["url"], seen["key"], seen["body"] = str(req.url), req.headers["x-goog-api-key"], json.loads(req.content)
        return httpx.Response(200, json={"candidates": [{"content": {"parts": [{"text": "Clean the fan."}]}}]})
    p = GeminiProvider(model="gemini-flash-latest", client=_mock_client(handler))
    out = p.chat("sys", [ChatMessage("user", "hi"), ChatMessage("assistant", "hello"), ChatMessage("user", "why hot?")])
    assert out == "Clean the fan." and seen["key"] == "KEY123" and "KEY123" not in seen["url"]
    assert seen["url"].endswith("/models/gemini-flash-latest:generateContent")
    assert [c["role"] for c in seen["body"]["contents"]] == ["user", "model", "user"]
    assert seen["body"]["systemInstruction"]["parts"][0]["text"] == "sys"


def test_gemini_errors(monkeypatch):
    monkeypatch.setattr(providers, "get_secret", lambda n: None)
    with pytest.raises(AIError, match="No Gemini API key"):
        GeminiProvider().chat("s", [ChatMessage("user", "x")])
    monkeypatch.setattr(providers, "get_secret", lambda n: "K")
    p = GeminiProvider(client=_mock_client(lambda r: httpx.Response(400, json={"error": {"message": "API key not valid"}})))
    with pytest.raises(AIError, match="API key not valid"):
        p.chat("s", [ChatMessage("user", "x")])


def test_ollama(monkeypatch):
    def handler(req: httpx.Request):
        if req.url.path == "/api/tags":
            return httpx.Response(200, json={"models": [{"name": "llama3.2:latest"}]})
        body = json.loads(req.content)
        assert body["messages"][0]["role"] == "system" and body["stream"] is False
        return httpx.Response(200, json={"message": {"role": "assistant", "content": "Local answer"}})
    p = OllamaProvider(client=_mock_client(handler))
    assert p.status()["configured"] is True
    assert p.chat("s", [ChatMessage("user", "x")]) == "Local answer"


def test_secrets_never_fall_back_to_files(monkeypatch):
    monkeypatch.setattr(secrets, "_backend_ok", lambda: False)
    with pytest.raises(secrets.SecretStoreUnavailable):
        secrets.set_secret("gemini_api_key", "x")
    assert secrets.get_secret("gemini_api_key") is None


def test_curated_search(demo_scan):
    issue = next(i for i in demo_scan["issues"] if i["rule_id"] == "storage.free.low")
    res = CuratedLinksProvider().search(issue["search_query"], issue, demo_scan)
    kinds = [r.kind for r in res]
    assert kinds[0] == "article" and "support.microsoft.com" in res[0].url
    assert any("dell.com" in r.url for r in res)                  # vendor from the scan
    assert all(r.origin == "sourced" for r in res)


def test_fetch_allowlist_robots_and_cache():
    assert domain_allowed("https://learn.microsoft.com/en-us/x") and not domain_allowed("http://learn.microsoft.com/")
    assert not domain_allowed("https://evil.example/learn.microsoft.com")
    cache: dict = {}

    def handler(req: httpx.Request):
        if req.url.path == "/robots.txt":
            return httpx.Response(200, text="User-agent: *\nDisallow: /private\n")
        return httpx.Response(200, headers={"content-type": "text/html"},
                              text="<html><head><title>Fix it</title></head><body><nav>menu</nav><main><h1>Fix</h1>"
                                   "<p>Run sfc /scannow as administrator to repair files.</p><script>x()</script></main></body></html>")
    f = Fetcher(cache_get=lambda k, a: cache.get(k), cache_put=cache.__setitem__, client=_mock_client(handler))
    with pytest.raises(FetchError, match="robots.txt"):
        f.fetch("https://learn.microsoft.com/private/page")
    with pytest.raises(FetchError, match="not on the list"):
        f.fetch("https://example.com/")
    doc = f.fetch("https://learn.microsoft.com/en-us/fix")
    assert doc["title"] == "Fix it" and "sfc /scannow" in doc["text"] and "menu" not in doc["text"] and "x()" not in doc["text"]
    assert f.fetch("https://learn.microsoft.com/en-us/fix")["cached"] is True


def test_extract_text_without_main():
    title, text = extract_text("<title>T</title><p>Hello</p><style>.a{}</style>")
    assert title == "T" and text == "Hello"


def test_reports(demo_scan):
    data = json.loads(render.to_json(demo_scan))
    assert data["health"]["overall"] == demo_scan["health"]["overall"]
    html = render.to_html(demo_scan).decode()
    assert "PC health report" in html and "Firewall is off" in html and "Sample data" in html
    pdf = render.to_pdf(demo_scan)
    assert pdf[:4] == b"%PDF" and len(pdf) > 3000
