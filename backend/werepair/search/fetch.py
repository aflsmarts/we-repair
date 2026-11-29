"""Polite article fetching for "Summarize": domain allow-list, robots.txt, rate limit, cache."""
from __future__ import annotations

import logging
import re
import threading
import time
from html.parser import HTMLParser
from typing import Any, Callable
from urllib import robotparser
from urllib.parse import urlparse

import httpx

from werepair import __version__

log = logging.getLogger(__name__)
USER_AGENT = f"WeRepair/{__version__} (+https://github.com/aflsmarts/we-repair)"
#: only these reputable domains (and their subdomains) are ever fetched by the app
ALLOWED_DOMAINS = ("learn.microsoft.com", "support.microsoft.com", "smartmontools.org", "superuser.com",
                   "tomshardware.com", "nvidia.com", "amd.com", "intel.com", "dell.com", "hp.com", "lenovo.com")
MIN_INTERVAL_S = 3.0
CACHE_SECONDS = 7 * 86400


class FetchError(Exception):
    pass


def domain_allowed(url: str) -> bool:
    p = urlparse(url)
    host = (p.hostname or "").lower()
    return p.scheme == "https" and any(host == d or host.endswith("." + d) for d in ALLOWED_DOMAINS)


class _TextExtractor(HTMLParser):
    SKIP = {"script", "style", "nav", "footer", "header", "aside", "form", "noscript", "svg", "button"}
    BLOCK = {"p", "li", "h1", "h2", "h3", "h4", "pre", "td", "br", "div", "section"}

    def __init__(self) -> None:
        super().__init__()
        self.title = ""
        self._in_title = False
        self._skip = 0
        self.chunks: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in self.SKIP:
            self._skip += 1
        if tag == "title":
            self._in_title = True
        if tag in self.BLOCK:
            self.chunks.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag in self.SKIP and self._skip:
            self._skip -= 1
        if tag == "title":
            self._in_title = False

    def handle_data(self, data: str) -> None:
        if self._in_title:
            self.title += data
        elif not self._skip:
            self.chunks.append(data)


def extract_text(html: str) -> tuple[str, str]:
    """Return (title, readable text) from an HTML page, preferring its <main>/<article> element."""
    tm = re.search(r"<title[^>]*>(.*?)</title>", html, re.S | re.I)
    title = re.sub(r"\s+", " ", tm.group(1)).strip() if tm else ""
    main = re.search(r"<(main|article)[\s>].*?</\1>", html, re.S | re.I)
    p = _TextExtractor()
    p.feed(main.group(0) if main else html)
    text = re.sub(r"[ \t\r\f\v]+", " ", "".join(p.chunks))
    text = re.sub(r"\n\s*\n+", "\n\n", text).strip()
    return title, text


class Fetcher:
    """Fetches allow-listed pages, honouring robots.txt and a per-domain rate limit."""

    def __init__(self, cache_get: Callable[[str, float], Any] | None = None,
                 cache_put: Callable[[str, Any], None] | None = None, client: httpx.Client | None = None) -> None:
        self._cache_get, self._cache_put = cache_get, cache_put
        self._client = client or httpx.Client(timeout=20, follow_redirects=True, headers={"User-Agent": USER_AGENT})
        self._robots: dict[str, tuple[float, robotparser.RobotFileParser]] = {}
        self._last: dict[str, float] = {}
        self._lock = threading.Lock()

    def _robots_for(self, url: str) -> robotparser.RobotFileParser:
        p = urlparse(url)
        base = f"{p.scheme}://{p.netloc}"
        cached = self._robots.get(base)
        if cached and time.time() - cached[0] < 86400:
            return cached[1]
        rp = robotparser.RobotFileParser()
        try:
            r = self._client.get(f"{base}/robots.txt")
            rp.parse(r.text.splitlines() if r.status_code == 200 else [])
        except httpx.HTTPError:
            rp.parse([])  # unreachable robots.txt: treat as allowed, like most crawlers
        self._robots[base] = (time.time(), rp)
        return rp

    def _wait_turn(self, host: str) -> None:
        with self._lock:
            delta = time.time() - self._last.get(host, 0)
            if delta < MIN_INTERVAL_S:
                time.sleep(MIN_INTERVAL_S - delta)
            self._last[host] = time.time()

    def fetch(self, url: str) -> dict[str, Any]:
        if not domain_allowed(url):
            raise FetchError("This site is not on the list of sources We Repair reads automatically. Open it in your browser.")
        key = f"article:{url}"
        if self._cache_get and (hit := self._cache_get(key, CACHE_SECONDS)):
            return {**hit, "cached": True}
        if not self._robots_for(url).can_fetch(USER_AGENT, url):
            raise FetchError("The site's robots.txt asks automated tools not to read this page. Open it in your browser.")
        self._wait_turn(urlparse(url).netloc)
        try:
            r = self._client.get(url)
        except httpx.HTTPError as exc:
            raise FetchError(f"Could not download the page: {exc}") from exc
        if not domain_allowed(str(r.url)):
            raise FetchError("The page redirected to a site outside the allowed list.")
        if r.status_code != 200 or "html" not in r.headers.get("content-type", ""):
            raise FetchError(f"The page returned HTTP {r.status_code}.")
        title, text = extract_text(r.text)
        doc = {"url": url, "title": title, "text": text[:12000], "fetched_at": time.time()}
        if self._cache_put:
            self._cache_put(key, doc)
        return {**doc, "cached": False}
