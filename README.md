# We Repair

**We Repair** is a desktop app for Windows 10/11. It scans a PC's hardware and software, finds problems, explains them in plain language and fixes the safe ones with one click. Online articles and an optional AI assistant help with the rest.

![Dashboard](docs/screenshots/dashboard-light.png)

- **One-click scan** with a live progress bar. It checks the CPU (load, temperature, throttling), memory, GPU and driver, disk SMART health and free space, battery wear, BIOS, network, monitors and USB devices. On the software side it checks Windows version and support status, pending updates, problem drivers, startup programs, top processes, installed apps, antivirus and firewall, event-log crashes (BSOD, app crashes, disk errors), failed services, power plan and virtual memory. Quick benchmarks cover boot time, CPU, RAM and disk, plus latency and DNS.
- **Rules engine:** 61 real-world rules in an editable YAML file turn the findings into issues rated Critical, Warning or Info. Each issue feeds a **Health Score (0–100)** with per-category scores.
- **Safe fixes:** clear temp files, disable heavy startup apps, flush DNS, reset the network stack, run SFC or DISM, schedule chkdsk, change the power plan, start failed services, turn the firewall on, let Windows manage the page file, and open the right driver or settings page. Every fix shows exactly what it will do, asks for confirmation, supports **dry run**, creates a **restore point** before system changes, is **logged**, and can be **undone** where possible.
- **AI assistant** using Google Gemini (your own key, kept in the Windows Credential Manager) or a **local Ollama model**. You see and redact exactly what is sent first.
- **Find solutions online:** curated Microsoft and vendor articles, plus targeted searches on Microsoft Support and Learn, Super User, Tom's Hardware and your PC maker's site. Article excerpts are fetched politely (domain allow-list, robots.txt, rate limit, cache) and labelled *From the source*, separately from anything *AI-generated*.
- **Reports and history:** PDF, HTML and JSON export. Scans are kept locally in SQLite, with trend charts.
- **Live monitor:** real-time CPU, memory, disk, network and temperature charts with very low overhead.
- **Private by default:** everything runs locally and works offline. The local API listens on 127.0.0.1 only and needs a random token on every launch.

---

## Quick start

### Use the app
Download `WeRepair.exe` from the latest [GitHub Actions run](../../actions) (artifact **WeRepair-windows**) or from a [Release](../../releases), and double-click it. It starts as a normal user. Windows shows a UAC prompt only when you apply a fix that needs administrator rights.

> Windows SmartScreen may warn about an unsigned app the first time it runs. Choose **More info → Run anyway**, or sign the exe with your own code-signing certificate.

### Development setup (one command)

Requirements: **Python 3.11+**, **Node.js 20+**, Git.

```powershell
# Windows
powershell -ExecutionPolicy Bypass -File scripts\setup.ps1
```
```bash
# Linux / macOS (collectors are partial there; see "Platforms")
./scripts/setup.sh
```

Then:

| Task | Command |
|---|---|
| Run the desktop app | `.venv\Scripts\python -m werepair` |
| Run with the sample Windows PC (no real scan) | `.venv\Scripts\python -m werepair --demo` |
| Live-reload UI development | `powershell -File scripts\dev.ps1` (add `-Demo`), then open http://localhost:5173 |
| Tests (unit + end-to-end) | `.venv\Scripts\python -m pytest` |
| Server only (any browser) | `python -m werepair --server-only --port 8765 --token dev` → http://127.0.0.1:8765 |

### Build the .exe

```powershell
powershell -ExecutionPolicy Bypass -File scripts\build.ps1            # -> dist\WeRepair.exe
powershell -ExecutionPolicy Bypass -File scripts\build.ps1 -Installer # + dist\WeRepair-Setup-1.0.0.exe (needs Inno Setup 6)
```

Manual equivalent:
```powershell
pip install -r requirements-dev.txt
cd frontend; npm ci; npm run build; cd ..
pyinstaller packaging\werepair.spec --noconfirm --clean
```

**CI:** `.github/workflows/build-windows.yml` runs on every push. It runs the test suite on Linux (including the browser end-to-end test) and on Windows, builds `WeRepair.exe` with PyInstaller, then **starts the exe and runs a real scan of the Windows runner**. That exercises the WMI and PowerShell collectors on a real system and exports PDF/HTML/JSON reports. Finally it builds the installer and uploads everything as an artifact. Pushing a tag such as `v1.0.0` also attaches the exe to a GitHub Release.

---

## Using We Repair

1. **Scan:** click **Scan my PC**. A scan takes about a minute (Windows Update checks can take longer) and changes nothing.
2. **Dashboard:** shows the Health Score ring, the category cards and the most important issues. **Fix all safe issues** applies, after your confirmation, only low-risk fixes that need no admin rights (temp files, DNS cache, startup apps, power plan).
3. **Issues & Fixes:** expand an issue for the explanation, likely causes and step-by-step instructions. **Fix now** opens the preview (exact commands, admin, restore point, undo, risk), and you can **Dry run** it first. **Learn more** finds articles. **Ask AI** opens the assistant focused on that issue. The **Action history** tab lists everything that was run and offers **Undo**.
4. **AI Assistant:** pick Gemini or Ollama. Before the first message, a dialog shows the exact scan summary to be sent, with toggles to hide the computer name, user name, serial numbers, MAC/IP addresses and Wi-Fi name.
5. **Reports:** export any scan, and see health, free space and temperature trends.
6. **Settings:** theme, scan options, dry-run-by-default, AI keys and models, privacy and data.

Temperatures: Windows doesn't expose CPU/GPU temperatures to normal apps. We Repair reads them from **LibreHardwareMonitor** (or OpenHardwareMonitor) when it is running, from NVIDIA GPUs through `nvidia-smi`, and from ACPI thermal zones otherwise. If none of these exist the value shows **Not available**. For full SMART detail, install **smartmontools** (`smartctl`). Without it, We Repair uses Windows' storage reliability counters.

---

## Architecture

```
we-repair/
├─ backend/werepair/
│  ├─ core/           models, platform helpers, logging, scan orchestration, live monitor
│  ├─ collectors/     base (timeouts, "Not available"), registry
│  │   ├─ common/     psutil-based: cpu, memory, storage+SMART, network, processes, battery, perf
│  │   ├─ windows/    CIM/WMI via PowerShell: GPU, BIOS, devices, OS & updates, drivers, startup,
│  │   │              apps, services, power plan, security, event log  (parsers are pure functions)
│  │   └─ linux/      development subset; macOS can follow the same pattern
│  ├─ rules/          engine.py (condition language), scoring.py, rules.yaml
│  ├─ fixes/          base (plan/apply/undo + dry-run context), actions, restore point,
│  │                  UAC elevation helper, service (the safety pipeline)
│  ├─ ai/             Gemini + Ollama providers, keyring secrets, context builder, redaction
│  ├─ search/         pluggable providers (built-in no-key provider), polite fetcher
│  ├─ storage/        SQLite: scans, action log, cache, settings
│  ├─ reports/        Jinja2 template → HTML / PDF (xhtml2pdf), JSON
│  ├─ api/            FastAPI app (token + Host check, REST + WebSockets)
│  ├─ web/            built UI (generated by `npm run build`)
│  └─ __main__.py     starts the local server and the pywebview window
├─ frontend/          React + TypeScript + Tailwind (Vite), Inter font, Recharts
├─ packaging/         PyInstaller spec, icon, version info, Inno Setup script
├─ scripts/           setup / dev / build scripts, screenshot + exe smoke tools
└─ tests/             unit tests (rules, collectors with recorded Windows output, fixes, API, AI) + e2e
```

**How a scan flows:** the collectors run in a small thread pool, each with its own timeout. A failing or missing sensor becomes "unavailable" and never stops the scan. The rules engine then evaluates the collected sections, scoring turns issues into category and overall scores, and the scan is saved to SQLite and streamed to the UI over a WebSocket.

**How a fix runs:** `preview` → user confirms (or chooses dry run) → for admin fixes, the app relaunches itself through UAC (`ShellExecuteEx runas`) as a helper. The helper only accepts allow-listed fix IDs and re-validates every parameter → a **restore point** is created first when the fix changes the system (if that fails, the fix is not applied unless you choose to continue) → apply → the result and undo data are written to the action log.

**Elevation:** the exe is built `asInvoker`. Only the specific fix that needs admin rights triggers a UAC prompt.

---

## Extending

### Add a rule
Create a file such as `%LOCALAPPDATA%\WeRepair\rules\my-rules.yaml`. User rule files are loaded after the built-in ones and **override** built-in rules with the same `id`:

```yaml
rules:
  - id: storage.free.low          # same id -> replaces the built-in rule
    category: storage             # cpu|memory|storage|gpu|network|software|security|power
    severity: warning             # critical|warning|info
    for_each: storage.volumes     # optional: evaluate once per item
    as: vol
    key: "{vol.mount}"
    when:
      all:
        - {fact: vol.free_percent, op: lt, value: 20}
    title: "Drive {vol.mount} has {vol.free_gb} GB free"
    explanation: "..."
    causes: ["..."]
    steps: ["..."]
    fix: {id: clear_temp_files}
    learn_more: [{title: "...", url: "https://..."}]
```

Operators: `eq ne lt le gt ge in not_in contains matches exists missing true false len_gt len_ge`. A `value` can reference another fact, as in `{fact: memory.rated_speed_mhz, mul: 0.9}`. Missing data (`null`) never triggers a rule. The available facts are the section fields; open a JSON report to see them all.

### Add a collector, fix or provider
- **Collector:** subclass `collectors.base.Collector` (`name`, `label`, `platforms`, `collect()`), keep the parsing in a pure function, add a fixture-based test, then register it in `collectors/registry.py`.
- **Fix:** subclass `fixes.base.FixAction`. Implement `validate`, `plan` (no side effects), `apply` (all side effects go through the `ExecutionContext`, which is how dry runs work) and, where possible, `undo`. Add it to `all_fixes()`.
- **Search provider:** subclass `search.providers.SearchProvider` (for example a Brave or Google Programmable Search provider that takes an API key) and return it from `get_provider`.
- **AI provider:** subclass `ai.providers.AIProvider`.

---

## Platforms

Windows 10/11 is the target. The Linux collectors cover CPU, memory, storage, network, processes, OS, services, startup, apps, firewall and the journal, so the app runs there for development. The rest shows **Not available**. Collector modules are split by OS so a macOS set can be added the same way.

## Privacy and security

- Nothing leaves the PC unless you use the Gemini assistant or the article reader. Both can be turned off in **Settings → Privacy**. Ollama stays local.
- API keys are stored only in the OS keyring, never in files. If no keyring is available, the key is not saved.
- The API binds to 127.0.0.1, checks the Host header (a defence against DNS rebinding) and requires a per-launch random token, which only same-origin code can read.
- Logs: `%LOCALAPPDATA%\WeRepair\logs\werepair.log`. Database: `%LOCALAPPDATA%\WeRepair\werepair.db`.

## Testing

```bash
python -m pytest                 # unit tests + end-to-end test (needs the UI built and Playwright Chromium)
python -m pytest --ignore=tests/e2e
```
The Windows collectors are tested against recorded PowerShell/CIM output (`tests/fixtures/windows`), so the suite runs on any OS. CI also runs the packaged exe against a real Windows machine.

## License
MIT
