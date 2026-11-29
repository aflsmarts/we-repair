"""Privacy: find personal identifiers in scan data and redact them before anything leaves the PC."""
from __future__ import annotations

import re
from dataclasses import asdict, dataclass
from typing import Any

PLACEHOLDERS = {"hostname": "[PC-NAME]", "username": "[USER]", "serial": "[SERIAL]", "mac": "[MAC]", "ip": "[IP]",
                "ssid": "[WIFI-NAME]"}


@dataclass
class SensitiveItem:
    kind: str            # hostname | username | serial | mac | ip | ssid
    value: str
    placeholder: str
    source: str          # where it was found, for the preview list
    redact: bool = True

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def find_sensitive(scan: dict[str, Any]) -> list[SensitiveItem]:
    """Collect identifiers from a scan document. Values shorter than 3 characters are ignored."""
    secs = {k: (v.get("data") or {}) for k, v in scan.get("sections", {}).items()}
    found: dict[str, SensitiveItem] = {}
    counters: dict[str, int] = {}

    def add(kind: str, value: Any, source: str) -> None:
        if not value or not isinstance(value, str):
            return
        value = value.strip().strip("/")
        if len(value) < 3 or value.lower() in found or value.lower() in ("none", "default string", "to be filled by o.e.m."):
            return
        counters[kind] = counters.get(kind, 0) + 1
        ph = PLACEHOLDERS[kind] if counters[kind] == 1 else PLACEHOLDERS[kind][:-1] + f"-{counters[kind]}]"
        found[value.lower()] = SensitiveItem(kind, value, ph, source)

    os_ = secs.get("os", {})
    add("hostname", os_.get("hostname"), "Computer name")
    add("username", os_.get("username"), "Windows user name")
    for d in secs.get("storage", {}).get("physical", []):
        add("serial", d.get("serial"), f"Disk serial ({d.get('model')})")
    b = secs.get("board", {})
    add("serial", b.get("board_serial"), "Motherboard serial")
    add("serial", b.get("bios_serial"), "BIOS / service tag")
    for m in secs.get("devices", {}).get("monitors", []):
        add("serial", m.get("serial"), f"Monitor serial ({m.get('name')})")
    for a in secs.get("network", {}).get("adapters", []):
        add("mac", a.get("mac"), f"MAC address ({a.get('name')})")
        add("ip", a.get("ipv4"), f"IP address ({a.get('name')})")
        add("ssid", a.get("ssid"), "Wi-Fi network name")
    return list(found.values())


def redact(text: str, items: list[SensitiveItem] | list[dict[str, Any]]) -> str:
    """Replace every enabled item (case-insensitive, longest first) with its placeholder."""
    objs = [SensitiveItem(**i) if isinstance(i, dict) else i for i in items]
    for it in sorted(objs, key=lambda i: len(i.value), reverse=True):
        if it.redact and it.value:
            pattern = r"(?<![A-Za-z0-9])" + re.escape(it.value) + r"(?![A-Za-z0-9])"
            text = re.sub(pattern, it.placeholder, text, flags=re.I)
    return text
