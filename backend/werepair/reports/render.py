"""Export a scan as JSON, standalone HTML, or PDF."""
from __future__ import annotations

import io
import json
from datetime import datetime
from typing import Any

from jinja2 import Environment, FileSystemLoader, select_autoescape

from werepair.core.platform import resource_path

_env = Environment(loader=FileSystemLoader(str(resource_path("reports", "templates"))),
                   autoescape=select_autoescape(["html"]))


def _score_class(v: int | None) -> str:
    if v is None:
        return "muted"
    return "good" if v >= 80 else "mid" if v >= 55 else "bad"


def _system_rows(scan: dict[str, Any]) -> list[tuple[str, Any]]:
    s = {k: (v.get("data") or {}) for k, v in scan.get("sections", {}).items()}
    os_, c, m, b = s.get("os", {}), s.get("cpu", {}), s.get("memory", {}), s.get("board", {})
    rows: list[tuple[str, Any]] = [
        ("Operating system", " ".join(str(x) for x in (os_.get("name"), os_.get("display_version")) if x) or None),
        ("Computer", " ".join(str(x) for x in (b.get("system_manufacturer"), b.get("system_model")) if x) or None),
        ("BIOS", f"{b.get('bios_version')} ({b.get('bios_date')})" if b.get("bios_version") else None),
        ("Processor", c.get("model")),
        ("CPU temperature", f"{c['temperature_c']} °C" if c.get("temperature_c") is not None else None),
        ("Memory", f"{m.get('total_gb')} GB ({m.get('used_percent')}% used)" if m.get("total_gb") else None),
    ]
    for g in s.get("gpu", {}).get("gpus", []):
        rows.append(("Graphics", f"{g.get('name')} - driver {g.get('driver_version') or 'n/a'}"))
    for v in s.get("storage", {}).get("volumes", []):
        rows.append((f"Drive {v['mount']}", f"{v['free_gb']} GB free of {v['total_gb']} GB"))
    for d in s.get("storage", {}).get("physical", []):
        health = "OK" if d.get("smart_ok") else ("FAILING" if d.get("smart_ok") is False else None)
        rows.append((f"Disk {d.get('model')}", f"{d.get('media_type')}, health {health or 'not available'}"))
    if s.get("battery"):
        rows.append(("Battery wear", f"{s['battery'].get('wear_percent')}%" if s["battery"].get("wear_percent") is not None else None))
    return rows


def _context(scan: dict[str, Any], pdf: bool) -> dict[str, Any]:
    counts = {"critical": 0, "warning": 0, "info": 0}
    for i in scan.get("issues", []):
        counts[i["severity"]] += 1
    return {"scan": scan, "pdf": pdf, "counts": counts, "system": _system_rows(scan), "score_class": _score_class,
            "generated": datetime.now().strftime("%Y-%m-%d %H:%M"),
            "scanned": datetime.fromtimestamp(scan["started_at"]).strftime("%Y-%m-%d %H:%M")}


def to_json(scan: dict[str, Any]) -> bytes:
    return json.dumps(scan, indent=2, default=str).encode("utf-8")


def to_html(scan: dict[str, Any]) -> bytes:
    return _env.get_template("report.html").render(**_context(scan, pdf=False)).encode("utf-8")


def to_pdf(scan: dict[str, Any]) -> bytes:
    from xhtml2pdf import pisa  # imported lazily: heavy
    html = _env.get_template("report.html").render(**_context(scan, pdf=True))
    out = io.BytesIO()
    status = pisa.CreatePDF(html, dest=out, encoding="utf-8")
    if status.err:
        raise RuntimeError("PDF generation failed")
    return out.getvalue()
