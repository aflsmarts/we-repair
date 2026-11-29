"""Network: adapters, connectivity, latency, packet loss, DNS and Wi-Fi signal.

Latency is measured with TCP connects (works without admin rights and through most firewalls),
so "packet loss" here means failed connection attempts.
"""
from __future__ import annotations

import re
import socket
import subprocess
import time
from statistics import mean
from typing import Any

import psutil

from werepair.collectors.base import Collector
from werepair.core.platform import IS_WINDOWS

PROBE_HOSTS = [("1.1.1.1", 443), ("8.8.8.8", 443), ("9.9.9.9", 443)]
DNS_NAMES = ["www.microsoft.com", "www.google.com", "www.cloudflare.com"]
_VIRTUAL = re.compile(r"(loopback|vmware|virtualbox|vethernet|hyper-v|docker|veth|br-|virbr|tailscale|zerotier|"
                      r"bluetooth|isatap|teredo|pseudo|wan miniport|^lo$|^ifb\d|^dummy|^tun|^wg\d)", re.I)


def tcp_latency(host: str, port: int, timeout: float = 2.0) -> float | None:
    """Milliseconds to open a TCP connection, or None on failure."""
    start = time.perf_counter()
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return round((time.perf_counter() - start) * 1000, 1)
    except OSError:
        return None


def connectivity(attempts: int = 3) -> dict[str, Any]:
    samples = [tcp_latency(h, p) for _ in range(attempts) for h, p in PROBE_HOSTS]
    ok = [s for s in samples if s is not None]
    return {
        "internet_ok": bool(ok),
        "latency_ms": round(mean(ok), 1) if ok else None,
        "packet_loss_percent": round(100 * (len(samples) - len(ok)) / len(samples), 1),
    }


def dns_check() -> dict[str, Any]:
    times = []
    for name in DNS_NAMES:
        start = time.perf_counter()
        try:
            socket.getaddrinfo(name, 443)
            times.append((time.perf_counter() - start) * 1000)
        except OSError:
            pass
    return {"dns_ok": bool(times), "dns_ms": round(mean(times), 1) if times else None}


def parse_netsh_wlan(text: str) -> dict[str, Any]:
    """Parse ``netsh wlan show interfaces`` (English output)."""
    sig = re.search(r"^\s*Signal\s*:\s*(\d+)%", text, re.M)
    ssid = re.search(r"^\s*SSID\s*:\s*(.+)$", text, re.M)
    name = re.search(r"^\s*Name\s*:\s*(.+)$", text, re.M)
    return {
        "signal_percent": int(sig.group(1)) if sig else None,
        "ssid": ssid.group(1).strip() if ssid else None,
        "interface": name.group(1).strip() if name else None,
    }


def wifi_info() -> dict[str, Any]:
    if IS_WINDOWS:
        try:
            out = subprocess.run(["netsh", "wlan", "show", "interfaces"], capture_output=True, text=True,
                                 timeout=10, creationflags=0x08000000).stdout
            return parse_netsh_wlan(out)
        except Exception:  # noqa: BLE001
            return {}
    try:
        text = open("/proc/net/wireless").read().splitlines()[2:]
        if text:
            parts = text[0].split()
            quality = float(parts[2].rstrip("."))
            return {"interface": parts[0].rstrip(":"), "signal_percent": int(min(100, quality / 70 * 100))}
    except Exception:  # noqa: BLE001
        pass
    return {}


def adapters() -> list[dict[str, Any]]:
    stats = psutil.net_if_stats()
    addrs = psutil.net_if_addrs()
    wifi = wifi_info()
    out = []
    for name, st in stats.items():
        if _VIRTUAL.search(name):
            continue
        ipv4 = next((a.address for a in addrs.get(name, []) if a.family == socket.AF_INET), None)
        mac = next((a.address for a in addrs.get(name, []) if a.family == getattr(psutil, "AF_LINK", -1)), None)
        wireless = bool(re.search(r"(wi-?fi|wlan|wireless|802\.11)", name, re.I)) or name == wifi.get("interface")
        out.append({
            "name": name,
            "is_up": st.isup,
            "speed_mbps": st.speed or None,
            "type": "wireless" if wireless else "wired",
            "ipv4": ipv4,
            "mac": mac,
            "signal_percent": wifi.get("signal_percent") if wireless else None,
            "ssid": wifi.get("ssid") if wireless else None,
        })
    return out


class NetworkCollector(Collector):
    name = "network"
    label = "Network"
    timeout = 45

    def collect(self) -> dict[str, Any]:
        data: dict[str, Any] = {"adapters": adapters()}
        data.update(connectivity())
        data.update(dns_check())
        return data
