import { CheckCircle2, CircleDashed, CircleSlash, Loader2, ScanSearch, TriangleAlert, ArrowRight } from "lucide-react";
import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { Button, Card, PageHeader, Pill, Toggle } from "../components/ui";
import { fmtDate, na } from "../lib/format";
import { useApp } from "../lib/store";
import type { Scan, ScanStep } from "../lib/types";

function StepIcon({ step }: { step: ScanStep }) {
  if (step.state === "pending") return <CircleDashed className="size-4 text-muted" aria-label="Waiting" />;
  if (step.state === "running") return <Loader2 className="size-4 text-accent animate-spin" aria-label="Running" />;
  if (step.status === "unavailable") return <CircleSlash className="size-4 text-muted" aria-label="Not available" />;
  if (step.status === "error") return <TriangleAlert className="size-4 text-warn" aria-label="Error" />;
  return <CheckCircle2 className="size-4 text-good" aria-label="Done" />;
}

type Row = [string, unknown];

function details(scan: Scan): { title: string; rows: Row[] }[] {
  const d = (k: string) => scan.sections[k]?.data ?? {};
  const cpu = d("cpu"), mem = d("memory"), os = d("os"), b = d("board"), net = d("network"), sec = d("security"), perf = d("perf"), bat = d("battery");
  const groups: { title: string; rows: Row[] }[] = [
    { title: "Processor", rows: [["Model", cpu.model], ["Cores / threads", cpu.cores_physical ? `${cpu.cores_physical} / ${cpu.cores_logical}` : null],
      ["Load", cpu.load_percent != null ? `${cpu.load_percent}%` : null], ["Temperature", cpu.temperature_c != null ? `${cpu.temperature_c} °C` : null],
      ["Throttling", cpu.throttled]] },
    { title: "Memory", rows: [["Installed", mem.total_gb != null ? `${mem.total_gb} GB` : null], ["In use", mem.used_percent != null ? `${mem.used_percent}%` : null],
      ["Speed", mem.speed_mhz ? `${mem.speed_mhz} MHz${mem.rated_speed_mhz ? ` (rated ${mem.rated_speed_mhz})` : ""}` : null],
      ["Virtual memory", mem.pagefile_enabled == null ? null : mem.pagefile_enabled ? (mem.pagefile_auto_managed ? "On (automatic)" : "On") : "Off"]] },
    { title: "Graphics", rows: (d("gpu").gpus ?? []).flatMap((g: any) => [["GPU", g.name], ["Driver", g.driver_version ? `${g.driver_version} (${g.driver_date ?? "?"})` : null], ["Temperature", g.temperature_c != null ? `${g.temperature_c} °C` : null]] as Row[]) },
    { title: "Storage", rows: [
      ...(d("storage").volumes ?? []).map((v: any) => [`Drive ${v.mount}`, `${v.free_gb} GB free of ${v.total_gb} GB`] as Row),
      ...(d("storage").physical ?? []).map((p: any) => [p.model ?? "Disk", `${p.media_type ?? ""} · health ${p.smart_ok == null ? "not available" : p.smart_ok ? "OK" : "FAILING"}${p.temperature_c ? ` · ${p.temperature_c} °C` : ""}`] as Row),
      ["Temporary files", d("storage").temp_gb != null ? `${d("storage").temp_gb} GB` : null]] },
    { title: "System", rows: [["Windows", [os.name, os.display_version].filter(Boolean).join(" ") || null], ["Build", os.build], ["Model", b.system_model ? `${b.system_manufacturer ?? ""} ${b.system_model}` : null],
      ["BIOS", b.bios_version ? `${b.bios_version} (${b.bios_date})` : null], ["Uptime", os.uptime_days != null ? `${os.uptime_days} days` : null],
      ["Pending updates", d("updates").pending_count], ["Startup programs", d("startup").enabled_count], ["Installed apps", d("apps").count]] },
    { title: "Network & security", rows: [["Internet", net.internet_ok], ["Latency", net.latency_ms != null ? `${net.latency_ms} ms` : null], ["DNS lookup", net.dns_ms != null ? `${net.dns_ms} ms` : null],
      ["Antivirus active", sec.antivirus_active], ["Firewall on (all profiles)", sec.firewall_all_on], ["Secure Boot", sec.secure_boot]] },
    { title: "Performance", rows: [["Boot time", perf.boot_seconds != null ? `${perf.boot_seconds} s` : null], ["CPU (SHA-256)", perf.cpu_score_mbps != null ? `${perf.cpu_score_mbps} MB/s` : null],
      ["Memory copy", perf.ram_mbps != null ? `${perf.ram_mbps} MB/s` : null], ["Disk write / read", perf.disk_write_mbps != null ? `${perf.disk_write_mbps} / ${perf.disk_read_mbps} MB/s` : null]] },
  ];
  if (scan.sections.battery?.status !== "unavailable") groups.push({ title: "Battery", rows: [["Charge", bat.percent != null ? `${bat.percent}%` : null], ["Wear", bat.wear_percent != null ? `${bat.wear_percent}%` : null], ["Cycles", bat.cycle_count]] });
  return groups;
}

export function ScanPage() {
  const { job, startScan, latest, settings, saveSettings } = useApp();
  const nav = useNavigate();
  const running = job?.state === "running";
  const [showCoverage, setShowCoverage] = useState(false);
  return (
    <>
      <PageHeader title="Scan" subtitle="A read-only check of hardware, Windows, drivers, security and performance." />
      <Card className="p-8 mb-6">
        {running && job ? (
          <div className="fade-in">
            <div className="flex items-end justify-between mb-3">
              <div>
                <div className="text-lg font-semibold">Scanning your PC…</div>
                <div className="text-sm text-muted">{job.current.length ? `Checking ${job.steps.filter((s) => job.current.includes(s.name)).map((s) => s.label).join(", ")}` : "Starting…"}</div>
              </div>
              <div className="text-3xl font-semibold tabular-nums">{job.percent}%</div>
            </div>
            <div className="h-3 rounded-full bg-surface-2 overflow-hidden" role="progressbar" aria-label="Scan progress" aria-valuenow={job.percent} aria-valuemin={0} aria-valuemax={100}>
              <div className="h-full bg-accent rounded-full transition-all duration-300" style={{ width: `${Math.max(3, job.percent)}%` }} />
            </div>
            <ul className="grid gap-x-8 gap-y-2 md:grid-cols-2 xl:grid-cols-3 mt-6">
              {job.steps.map((s) => (
                <li key={s.name} className="flex items-center gap-2 text-sm"><StepIcon step={s} /><span className={s.state === "pending" ? "text-muted" : ""}>{s.label}</span>
                  {s.status === "unavailable" && <span className="text-xs text-muted ml-auto">Not available</span>}</li>
              ))}
            </ul>
          </div>
        ) : (
          <div className="flex flex-wrap items-center gap-8">
            <div className="size-20 rounded-3xl bg-accent-soft text-accent grid place-items-center"><ScanSearch className="size-10" /></div>
            <div className="flex-1 min-w-[260px]">
              <div className="text-lg font-semibold">{job?.state === "done" ? "Scan complete" : "Ready to scan"}</div>
              <p className="text-sm text-muted mt-1 max-w-lg">Takes about a minute (Windows Update checks can take longer). Nothing on your PC is changed.</p>
              <div className="mt-4 flex gap-2">
                <Button variant="primary" size="lg" onClick={startScan}>{latest ? "Scan again" : "Start scan"}</Button>
                {job?.state === "done" && <Button size="lg" onClick={() => nav("/issues")} icon={<ArrowRight className="size-4" />}>View issues</Button>}
              </div>
            </div>
            {settings && (
              <div className="w-full lg:w-80 border-t lg:border-t-0 lg:border-l border-line lg:pl-8 pt-2">
                <Toggle id="opt-bench" checked={settings.include_benchmarks} onChange={(v) => saveSettings({ include_benchmarks: v })} label="Quick benchmarks" description="CPU, memory and disk speed (about 5 s)." />
                <Toggle id="opt-speed" checked={settings.include_speedtest} onChange={(v) => saveSettings({ include_speedtest: v })} label="Internet speed test" description="Uses about 50–100 MB of data." />
              </div>
            )}
          </div>
        )}
      </Card>

      {latest && (
        <>
          <div className="flex items-center justify-between mb-3">
            <h2 className="text-sm font-semibold text-muted uppercase tracking-wide">Results from {fmtDate(latest.started_at)}</h2>
            <button className="text-sm text-accent hover:underline" onClick={() => setShowCoverage(!showCoverage)} aria-expanded={showCoverage}>{showCoverage ? "Hide" : "Show"} scan coverage</button>
          </div>
          {showCoverage && (
            <Card className="p-5 mb-4 fade-in">
              <ul className="grid gap-2 md:grid-cols-2 xl:grid-cols-3 text-sm">
                {Object.values(latest.sections).map((s) => (
                  <li key={s.name} className="flex items-center gap-2">
                    <StepIcon step={{ name: s.name, label: s.label, state: "done", status: s.status, duration_ms: s.duration_ms }} />
                    <span>{s.label}</span>
                    <span className="ml-auto text-xs text-muted truncate max-w-[50%]" title={s.error ?? ""}>{s.status === "ok" ? `${s.duration_ms} ms` : s.status === "partial" ? "Some values n/a" : s.error ?? s.status}</span>
                  </li>
                ))}
              </ul>
            </Card>
          )}
          <div className="grid gap-4 lg:grid-cols-2">
            {details(latest).filter((g) => g.rows.length).map((g) => (
              <Card key={g.title} className="p-5">
                <h3 className="font-semibold mb-3">{g.title}</h3>
                <dl className="divide-y divide-line text-sm">
                  {g.rows.map(([k, v], i) => (
                    <div key={i} className="flex justify-between gap-4 py-2">
                      <dt className="text-muted">{k}</dt>
                      <dd className={`text-right ${v == null || v === "" ? "text-muted italic" : ""}`}>{na(v)}</dd>
                    </div>
                  ))}
                </dl>
              </Card>
            ))}
          </div>
          {latest.demo && <div className="mt-4"><Pill tone="warn">Sample data: these results come from demo mode</Pill></div>}
        </>
      )}
    </>
  );
}
