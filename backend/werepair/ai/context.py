"""Build the compact, human-readable scan summary that is sent to an AI provider."""
from __future__ import annotations

from typing import Any

SYSTEM_PROMPT = """You are the assistant inside "We Repair", a Windows PC diagnostics app.
You receive a summary of the user's latest scan. Help them understand and fix problems.
Rules:
- Use plain, friendly language; the user may not be technical. Use numbered steps for instructions.
- Base answers on the scan data provided; say clearly when something is a guess or not in the data.
- Prefer the safest fix first. Before anything risky (registry edits, BIOS updates, deleting data,
  disk repairs) tell the user to back up and explain the risk.
- When the app has a one-click fix for an issue, mention it ("You can use the Fix now button").
- Never ask for passwords, product keys or personal data. Some values are redacted as [PLACEHOLDERS].
- If hardware looks like it is failing (SMART failure, memory errors), say so directly and advise a backup.
- Keep answers concise."""


def _fmt(v: Any) -> str:
    return "Not available" if v is None else str(v)


def build_context(scan: dict[str, Any], issue_id: str | None = None, max_issues: int = 25) -> str:
    """Summarise the scan (system facts + issues) as plain text."""
    s = {k: (v.get("data") or {}) for k, v in scan.get("sections", {}).items()}
    lines = ["# PC summary"]
    os_ = s.get("os", {})
    lines.append(f"OS: {_fmt(os_.get('name'))} {os_.get('display_version') or ''} (build {_fmt(os_.get('build'))}); "
                 f"computer {_fmt(os_.get('hostname'))}, user {_fmt(os_.get('username'))}; uptime {_fmt(os_.get('uptime_days'))} days")
    b = s.get("board", {})
    if b:
        lines.append(f"Model: {_fmt(b.get('system_manufacturer'))} {_fmt(b.get('system_model'))}; BIOS {_fmt(b.get('bios_version'))} "
                     f"({_fmt(b.get('bios_date'))}); serial {_fmt(b.get('bios_serial'))}")
    c = s.get("cpu", {})
    lines.append(f"CPU: {_fmt(c.get('model'))}; load {_fmt(c.get('load_percent'))}%; temperature {_fmt(c.get('temperature_c'))} °C")
    m = s.get("memory", {})
    lines.append(f"RAM: {_fmt(m.get('total_gb'))} GB, {_fmt(m.get('used_percent'))}% used, speed {_fmt(m.get('speed_mhz'))} MHz")
    for g in s.get("gpu", {}).get("gpus", []):
        lines.append(f"GPU: {_fmt(g.get('name'))}; driver {_fmt(g.get('driver_version'))} ({_fmt(g.get('driver_date'))}); "
                     f"temp {_fmt(g.get('temperature_c'))} °C")
    for v in s.get("storage", {}).get("volumes", []):
        lines.append(f"Volume {v['mount']}: {v['free_gb']} GB free of {v['total_gb']} GB ({v['free_percent']}%)")
    for d in s.get("storage", {}).get("physical", []):
        lines.append(f"Disk: {_fmt(d.get('model'))} {_fmt(d.get('media_type'))}, SMART ok={_fmt(d.get('smart_ok'))}, "
                     f"temp {_fmt(d.get('temperature_c'))} °C, serial {_fmt(d.get('serial'))}")
    bat = s.get("battery", {})
    if bat:
        lines.append(f"Battery: wear {_fmt(bat.get('wear_percent'))}%, cycles {_fmt(bat.get('cycle_count'))}")
    n = s.get("network", {})
    if n:
        lines.append(f"Network: internet {_fmt(n.get('internet_ok'))}, latency {_fmt(n.get('latency_ms'))} ms, "
                     f"DNS {_fmt(n.get('dns_ms'))} ms")
        for a in n.get("adapters", []):
            if a.get("is_up"):
                lines.append(f"  Adapter {a['name']} ({a.get('type')}): {_fmt(a.get('speed_mbps'))} Mbps, IP {_fmt(a.get('ipv4'))}, "
                             f"MAC {_fmt(a.get('mac'))}" + (f", Wi-Fi '{a['ssid']}' {a.get('signal_percent')}%" if a.get("ssid") else ""))
    sec = s.get("security", {})
    if sec:
        lines.append(f"Security: antivirus active {_fmt(sec.get('antivirus_active'))}, firewall all on {_fmt(sec.get('firewall_all_on'))}, "
                     f"UAC {_fmt(sec.get('uac_enabled'))}, Secure Boot {_fmt(sec.get('secure_boot'))}")
    h = scan.get("health", {})
    lines.append(f"\n# Health score: {h.get('overall')}/100  " +
                 ", ".join(f"{k} {v}" for k, v in (h.get("categories") or {}).items() if v is not None))
    issues = scan.get("issues", [])
    lines.append(f"\n# Detected issues ({len(issues)})")
    for i in issues[:max_issues]:
        lines.append(f"- [{i['severity'].upper()}] {i['title']} (category {i['category']}"
                     + (f"; one-click fix available: {i['fix']['id']}" if i.get("fix") else "") + ")")
    if issue_id:
        focus = next((i for i in issues if i["id"] == issue_id), None)
        if focus:
            lines.append("\n# The user is asking about this issue")
            lines.append(f"Title: {focus['title']}\nSeverity: {focus['severity']}\nExplanation: {focus['explanation']}")
            if focus.get("evidence"):
                lines.append("Evidence: " + "; ".join(f"{k}={v}" for k, v in focus["evidence"].items()))
            if focus.get("causes"):
                lines.append("Likely causes: " + "; ".join(focus["causes"]))
    return "\n".join(lines)
