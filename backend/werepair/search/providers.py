"""Pluggable "Find solutions online" providers.

The built-in provider needs no API key: it returns the curated articles attached to the rule plus
ready-made searches on reputable sites (opened in the user's browser, which is ordinary browsing, not
crawling). Keyed providers (Brave, Google Programmable Search, ...) can be added by subclassing
:class:`SearchProvider` and registering them in :func:`get_provider`.
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import asdict, dataclass
from typing import Any
from urllib.parse import quote_plus


@dataclass
class SearchResult:
    title: str
    url: str
    source: str
    kind: str                 # "article" (curated, can be summarised) | "search" (opens a search page)
    snippet: str = ""
    origin: str = "sourced"   # "sourced" | "ai" - shown as a label in the UI

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class SearchProvider(ABC):
    name = ""
    label = ""
    needs_key = False

    @abstractmethod
    def search(self, query: str, issue: dict[str, Any] | None = None, scan: dict[str, Any] | None = None) -> list[SearchResult]:
        ...


VENDOR_SITES = {
    "dell": ("Dell Support", "dell.com"), "hp": ("HP Support", "hp.com"), "hewlett": ("HP Support", "hp.com"),
    "lenovo": ("Lenovo Support", "lenovo.com"), "asus": ("ASUS Support", "asus.com"), "acer": ("Acer Support", "acer.com"),
    "msi": ("MSI Support", "msi.com"), "microsoft": ("Surface Support", "support.microsoft.com"),
    "gigabyte": ("GIGABYTE Support", "gigabyte.com"), "samsung": ("Samsung Support", "samsung.com"),
    "nvidia": ("NVIDIA", "nvidia.com"), "amd": ("AMD Support", "amd.com"), "intel": ("Intel Support", "intel.com"),
}


def _ddg_site(site: str, q: str) -> str:
    return f"https://duckduckgo.com/?q={quote_plus(f'site:{site} {q}')}"


def vendors_for(scan: dict[str, Any] | None, issue: dict[str, Any] | None) -> list[tuple[str, str]]:
    """Vendor support sites relevant to this PC and issue category."""
    if not scan:
        return []
    secs = {k: (v.get("data") or {}) for k, v in scan.get("sections", {}).items()}
    names = [str(secs.get("board", {}).get("system_manufacturer") or "")]
    if not issue or issue.get("category") in ("gpu", "software"):
        names += [str(g.get("vendor") or g.get("name") or "") for g in secs.get("gpu", {}).get("gpus", [])]
    out: list[tuple[str, str]] = []
    for n in names:
        low = n.lower()
        for key, site in VENDOR_SITES.items():
            if key in low and site not in out:
                out.append(site)
    return out


class CuratedLinksProvider(SearchProvider):
    """No-key provider: curated articles + targeted searches on reputable sites."""

    name = "curated"
    label = "Built-in (no API key)"

    def search(self, query: str, issue: dict[str, Any] | None = None, scan: dict[str, Any] | None = None) -> list[SearchResult]:
        q = query.strip()[:200]
        results: list[SearchResult] = []
        for lm in (issue or {}).get("learn_more", []) or []:
            if lm.get("url"):
                src = lm["url"].split("/")[2]
                results.append(SearchResult(lm.get("title") or src, lm["url"], src, "article",
                                            "Hand-picked article for this issue."))
        results += [
            SearchResult(f"Search Microsoft Support for “{q}”", f"https://support.microsoft.com/en-us/search/results?query={quote_plus(q)}",
                         "support.microsoft.com", "search", "Official Microsoft help articles."),
            SearchResult(f"Search Microsoft Learn for “{q}”", f"https://learn.microsoft.com/en-us/search/?terms={quote_plus(q)}",
                         "learn.microsoft.com", "search", "Technical documentation and troubleshooting guides."),
            SearchResult(f"Search Super User (Stack Exchange) for “{q}”", f"https://superuser.com/search?q={quote_plus(q)}",
                         "superuser.com", "search", "Community Q&A with voted answers."),
            SearchResult(f"Search Tom's Hardware forums for “{q}”", _ddg_site("forums.tomshardware.com", q),
                         "forums.tomshardware.com", "search", "Hardware enthusiast community."),
        ]
        for label, site in vendors_for(scan, issue):
            results.append(SearchResult(f"Search {label} for “{q}”", _ddg_site(site, q), site, "search",
                                        "Your device maker's support pages."))
        return results


def get_provider(name: str = "curated") -> SearchProvider:
    return CuratedLinksProvider()
