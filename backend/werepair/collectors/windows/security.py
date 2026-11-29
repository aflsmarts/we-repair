"""Windows security posture and event-log health."""
from __future__ import annotations

from typing import Any

from werepair.collectors.base import Collector
from werepair.collectors.windows.ps import as_list, run_ps_json

SECURITY_PS = r"""
$av = @(Get-CimInstance -Namespace root/SecurityCenter2 -ClassName AntiVirusProduct -ErrorAction SilentlyContinue |
        Select-Object displayName, productState)
$mp = $null
try { $mp = Get-MpComputerStatus -ErrorAction Stop | Select-Object AMServiceEnabled, AntivirusEnabled,
        RealTimeProtectionEnabled, AntivirusSignatureAge, IsTamperProtected } catch {}
$fw = @(Get-NetFirewallProfile -ErrorAction SilentlyContinue | Select-Object Name, Enabled)
$uac = (Get-ItemProperty 'HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Policies\System' -ErrorAction SilentlyContinue).EnableLUA
$sb = $null; try { $sb = Confirm-SecureBootUEFI -ErrorAction Stop } catch {}
$tpm = $null; try { $tpm = Get-CimInstance -Namespace root/cimv2/Security/MicrosoftTpm -ClassName Win32_Tpm -ErrorAction Stop |
        Select-Object IsEnabled_InitialValue, SpecVersion } catch {}
[pscustomobject]@{ av = $av; defender = $mp; firewall = $fw; uac = $uac; secure_boot = $sb; tpm = $tpm }
"""


def decode_product_state(state: int) -> dict[str, bool]:
    """Decode SecurityCenter2 ``productState``: byte 2 = on/off, byte 3 = definitions up to date."""
    h = f"{int(state):06x}"
    return {"enabled": h[2:4] in ("10", "11"), "up_to_date": h[4:6] == "00"}


def parse_security(raw: dict[str, Any]) -> dict[str, Any]:
    products = []
    for p in as_list(raw.get("av")):
        if p.get("productState") is None:
            continue
        st = decode_product_state(p["productState"])
        products.append({"name": p.get("displayName"), **st})
    mp = raw.get("defender") or {}
    fw_profiles = {str(f.get("Name")).lower(): bool(int(f.get("Enabled") or 0)) if not isinstance(f.get("Enabled"), bool)
                   else f.get("Enabled") for f in as_list(raw.get("firewall"))}
    tpm = raw.get("tpm") or {}
    any_av_on = any(p["enabled"] for p in products) or bool(mp.get("AntivirusEnabled") and mp.get("RealTimeProtectionEnabled"))
    return {
        "antivirus": products,
        "antivirus_active": any_av_on if (products or mp) else None,
        "antivirus_up_to_date": all(p["up_to_date"] for p in products if p["enabled"]) if products else None,
        "defender_realtime": mp.get("RealTimeProtectionEnabled"),
        "defender_signature_age_days": mp.get("AntivirusSignatureAge"),
        "tamper_protection": mp.get("IsTamperProtected"),
        "firewall": fw_profiles,
        "firewall_all_on": all(fw_profiles.values()) if fw_profiles else None,
        "firewall_off_profiles": [k for k, v in fw_profiles.items() if not v],
        "uac_enabled": None if raw.get("uac") is None else bool(int(raw["uac"])),
        "secure_boot": raw.get("secure_boot"),
        "tpm_present": bool(tpm) if tpm else None,
        "tpm_version": (str(tpm.get("SpecVersion") or "").split(",")[0] or None) if tpm else None,
    }


class WindowsSecurityCollector(Collector):
    name = "security"
    label = "Antivirus & firewall"
    platforms = frozenset({"windows"})

    def collect(self) -> dict[str, Any]:
        return parse_security(run_ps_json(SECURITY_PS, timeout=40) or {})


EVENTS_PS = r"""
function C($h) { try { (Get-WinEvent -FilterHashtable $h -ErrorAction Stop | Measure-Object).Count } catch { 0 } }
$d30 = (Get-Date).AddDays(-30); $d7 = (Get-Date).AddDays(-7)
[pscustomobject]@{
  bsod_30d = C @{LogName='System'; ProviderName='Microsoft-Windows-WER-SystemErrorReporting'; Id=1001; StartTime=$d30}
  unexpected_shutdowns_30d = C @{LogName='System'; ProviderName='Microsoft-Windows-Kernel-Power'; Id=41; StartTime=$d30}
  app_crashes_7d = C @{LogName='Application'; ProviderName='Application Error'; Id=1000; StartTime=$d7}
  app_hangs_7d = C @{LogName='Application'; ProviderName='Application Hang'; Id=1002; StartTime=$d7}
  disk_errors_30d = C @{LogName='System'; ProviderName='disk','Ntfs','stornvme','storahci'; Id=7,11,51,55,153,157; StartTime=$d30}
  whea_errors_30d = C @{LogName='System'; ProviderName='Microsoft-Windows-WHEA-Logger'; StartTime=$d30}
  whea_memory_30d = C @{LogName='System'; ProviderName='Microsoft-Windows-WHEA-Logger'; Id=47; StartTime=$d30}
  display_driver_resets_30d = C @{LogName='System'; ProviderName='Display'; Id=4101; StartTime=$d30}
  service_failures_7d = C @{LogName='System'; ProviderName='Service Control Manager'; Id=7000,7001,7009,7011,7023,7031,7034; StartTime=$d7}
  recent = @(Get-WinEvent -FilterHashtable @{LogName='System','Application'; Level=1,2; StartTime=$d7} -MaxEvents 15 -ErrorAction SilentlyContinue |
    Select-Object @{n='time';e={$_.TimeCreated.ToString('o')}}, @{n='source';e={$_.ProviderName}}, @{n='id';e={$_.Id}},
                  @{n='level';e={$_.LevelDisplayName}},
                  @{n='message';e={ if ($_.Message) { $_.Message.Substring(0, [Math]::Min(240, $_.Message.Length)) } }})
}
"""

EVENT_COUNT_KEYS = ("bsod_30d", "unexpected_shutdowns_30d", "app_crashes_7d", "app_hangs_7d", "disk_errors_30d",
                    "whea_errors_30d", "whea_memory_30d", "display_driver_resets_30d", "service_failures_7d")


def parse_events(raw: dict[str, Any]) -> dict[str, Any]:
    data: dict[str, Any] = {k: int(raw.get(k) or 0) for k in EVENT_COUNT_KEYS}
    data["recent"] = as_list(raw.get("recent"))
    return data


class WindowsEventsCollector(Collector):
    name = "events"
    label = "Event log (crashes & errors)"
    platforms = frozenset({"windows"})
    timeout = 60

    def collect(self) -> dict[str, Any]:
        return parse_events(run_ps_json(EVENTS_PS, timeout=55) or {})
