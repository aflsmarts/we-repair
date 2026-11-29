"""Windows collectors are tested by feeding recorded PowerShell/CIM output to their parsers."""
from __future__ import annotations

from datetime import date, datetime, timezone

import pytest

from werepair.collectors import sensors
from werepair.collectors.common import battery, memory, network, storage
from werepair.collectors.windows import hardware, ps, security, system


def test_parse_ps_date_formats():
    assert ps.parse_ps_date("/Date(1688169600000)/") == datetime(2023, 7, 1, tzinfo=timezone.utc)
    assert ps.parse_ps_date("20191118000000.******+***").date() == date(2019, 11, 18)
    assert ps.parse_ps_date("2024-02-10T08:00:00Z").year == 2024
    assert ps.parse_ps_date(None) is None
    assert ps.parse_ps_date("garbage") is None
    assert ps.as_list({"a": 1}) == [{"a": 1}] and ps.as_list(None) == []


def test_run_ps_unavailable_off_windows(monkeypatch):
    monkeypatch.setattr(ps.sys, "platform", "linux")
    from werepair.collectors.base import NotAvailable
    with pytest.raises(NotAvailable):
        ps.run_ps("Get-Date")


def test_video_controllers(cim):
    d = hardware.parse_video_controllers(cim["video_controllers"], temps=[63.0])
    nv, basic = d["gpus"]
    assert nv["vendor"] == "nvidia" and nv["driver_date"] == "2023-07-01" and nv["temperature_c"] == 63.0
    assert nv["resolution"] == "2560x1440" and nv["driver_page"].startswith("https://www.nvidia.com")
    assert not nv["is_basic_driver"] and basic["is_basic_driver"]
    assert basic["temperature_c"] is None
    assert basic["driver_age_days"] is None          # inbox 2006 driver is not reported as outdated


def test_run_ps_json_wraps_multiline_scripts(monkeypatch):
    seen = {}
    monkeypatch.setattr(ps, "run_ps", lambda script, timeout=30: seen.setdefault("s", script) and '[{"a":1}]')
    assert ps.run_ps_json("$x = 1\n$x\n") == [{"a": 1}]
    assert seen["s"].startswith("& {") and "\n} | ConvertTo-Json" in seen["s"]
    assert "\n |" not in seen["s"]


def test_board(cim):
    d = hardware.parse_board(cim["baseboard"], cim["bios"], cim["computer_system"])
    assert d["bios_version"] == "2803" and d["bios_date"] == "2021-11-01" and d["bios_age_days"] > 1000
    assert d["is_laptop"] is False


def test_devices(cim):
    d = hardware.parse_devices(cim["monitors"], cim["usb"])
    assert d["monitors"][0]["name"] == "DELL P2419H" and d["monitors"][0]["serial"] == "CN0123"
    assert d["usb_problem_count"] == 1


def test_support_status():
    assert system.support_status("Microsoft Windows 10 Pro", "22H2", date(2026, 11, 29)) == \
        {"supported": False, "end_of_support": "2025-10-14"}
    assert system.support_status("Microsoft Windows 11 Home", "25H2", date(2026, 11, 29))["supported"] is True
    assert system.support_status("Microsoft Windows 11 Home", "24H2", date(2026, 11, 29))["supported"] is False
    # Enterprise/Education get an extra year
    assert system.support_status("Microsoft Windows 11 Enterprise", "24H2", date(2026, 11, 29))["supported"] is True
    assert system.support_status("Windows Server 2022", None)["supported"] is None


def test_parse_os(cim):
    d = system.parse_os(cim["os"], "22H2", "/Date(1700000000000)/", True, today=date(2026, 11, 29))
    assert d["hostname"] == "DESKTOP-7Q2K1LM" and d["pending_reboot"] is True
    assert d["supported"] is False and d["install_date"] == "2021-01-01" and d["last_update_days"] > 300


def test_parse_updates(cim):
    d = system.parse_updates(cim["updates"])
    assert d["pending_count"] == 3 and d["pending_security_count"] == 1


def test_parse_drivers(cim):
    d = system.parse_drivers(cim["problem_devices"], cim["signed_drivers"])
    names = [p["name"] for p in d["problem_devices"]]
    assert names == ["Base System Device", "Generic USB Audio"]       # code 22 (disabled) ignored
    assert d["problem_devices"][0]["error"] == "Drivers not installed"
    provs = {x["provider"] for x in d["third_party_drivers"]}
    assert "Microsoft" not in provs and "Contoso" not in provs          # inbox + non-checked class skipped
    assert d["old_driver_count"] == 3                                   # Realtek 2019, AMD 2018, NVIDIA 2023


def test_parse_startup(cim):
    d = system.parse_startup(cim["startup"])
    assert d["total_count"] == 4 and d["enabled_count"] == 3
    rtk = next(i for i in d["items"] if i["name"] == "RtkAudUService")
    assert rtk["requires_admin"] is True


def test_parse_apps_dedupes(cim):
    d = system.parse_apps(cim["apps"])
    assert d["count"] == 2 and d["installed"][0]["name"] == "7-Zip 24.09 (x64)"


def test_parse_services_filters_benign(cim):
    d = system.parse_services(cim["services"])
    assert [s["name"] for s in d["failed"]] == ["Spooler"]


def test_parse_powercfg(text_outputs):
    d = system.parse_powercfg_list(text_outputs["powercfg_list"])
    assert d["plan_kind"] == "Power saver" and len(d["plans"]) == 3


def test_security(cim):
    assert security.decode_product_state(397568) == {"enabled": True, "up_to_date": True}
    assert security.decode_product_state(393472)["enabled"] is False
    d = security.parse_security(cim["security"])
    assert d["antivirus_active"] is True                    # Avast is on even though Defender is off
    assert d["firewall_all_on"] is False and d["firewall_off_profiles"] == ["public"]
    assert d["uac_enabled"] is True and d["secure_boot"] is False and d["tpm_version"] == "2.0"


def test_events(cim):
    d = security.parse_events(cim["events"])
    assert d["bsod_30d"] == 2 and d["app_crashes_7d"] == 4 and len(d["recent"]) == 1


def test_memory_parsers(cim):
    d = memory.parse_memory_modules(cim["memory_modules"])
    assert d["rated_speed_mhz"] == 3600 and d["speed_mhz"] == 2133 and d["modules"][0]["capacity_gb"] == 8.0
    p = memory.parse_pagefile(cim["pagefile"]["cs"], cim["pagefile"]["usage"], cim["pagefile"]["os"])
    assert p["pagefile_enabled"] is False and p["commit_percent"] == 92.5


def test_battery(cim):
    b = cim["battery"]
    d = battery.parse_windows_battery(b["static"], b["full"], b["cycles"])
    assert d["wear_percent"] == 45.0 and d["cycle_count"] == 864
    assert battery.wear_percent(None, 100) is None


def test_physical_disks(cim, text_outputs):
    disks = storage.parse_windows_physical(cim["physical_disks"], cim["reliability"])
    assert disks[0]["media_type"] == "SSD" and disks[0]["interface"] == "NVMe" and disks[0]["smart_ok"] is True
    assert disks[1]["smart_ok"] is False and disks[1]["media_errors"] == 14
    ata = storage.parse_smartctl(text_outputs["smartctl_ata"])
    assert ata["media_type"] == "HDD" and ata["reallocated_sectors"] == 312 and ata["pending_sectors"] == 16
    assert ata["smart_ok"] is False
    nvme = storage.parse_smartctl(text_outputs["smartctl_nvme"])
    assert nvme["media_type"] == "SSD" and nvme["wear_percent"] == 84


def test_netsh_wlan(text_outputs):
    d = network.parse_netsh_wlan(text_outputs["netsh_wlan"])
    assert d == {"signal_percent": 42, "ssid": "HomeNet", "interface": "Wi-Fi"}


def test_temperature_parsers(cim):
    assert sensors.parse_hwmon_sensors(cim["hwmon_sensors"]) == {"cpu": 67.5, "gpu": 58.0}
    assert abs(sensors.parse_acpi_zones(cim["acpi_zones"]) - 75.05) < 0.1
    assert sensors.parse_acpi_zones([]) is None


def test_windows_collector_uses_cim(monkeypatch, cim):
    """Collector classes wire the PowerShell layer to the parsers (PowerShell mocked)."""
    monkeypatch.setattr(system, "cim", lambda cls, *a, **k: cim["services"] if cls == "Win32_Service" else [])
    res = system.WindowsServicesCollector().run()
    assert res.status.value == "ok" and res.data["failed_count"] == 1


def test_windows_collector_failure_is_contained(monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("WMI repository is corrupt")
    monkeypatch.setattr(system, "cim", boom)
    res = system.WindowsServicesCollector().run()
    assert res.status.value == "error" and "WMI repository" in res.error
