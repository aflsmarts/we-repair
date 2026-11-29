import { FileDown, FileText } from "lucide-react";
import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { Legend, SERIES, TimeChart } from "../components/Charts";
import { MiniRing } from "../components/HealthRing";
import { Button, Card, EmptyState, ErrorState, PageHeader, Pill, Spinner } from "../components/ui";
import { api, downloadReport } from "../lib/api";
import { fmtDate } from "../lib/format";
import { useApp } from "../lib/store";
import type { ScanSummary, TrendPoint } from "../lib/types";

const fmtDay = (ts: number) => new Date(ts * 1000).toLocaleDateString(undefined, { month: "short", day: "numeric" });
const fmtTime = (ts: number) => new Date(ts * 1000).toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit" });

export function ReportsPage() {
  const { latest, toast } = useApp();
  const [scans, setScans] = useState<ScanSummary[] | null>(null);
  const [trends, setTrends] = useState<TrendPoint[]>([]);
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  useEffect(() => {
    Promise.all([api.get<ScanSummary[]>("/api/scans"), api.get<TrendPoint[]>("/api/trends")])
      .then(([s, t]) => { setScans(s); setTrends(t); }).catch((e) => setErr(e.message));
  }, [latest?.id]);

  const exportAs = async (id: number, fmt: "pdf" | "html" | "json") => {
    setBusy(`${id}-${fmt}`);
    try { await downloadReport(id, fmt); toast(`${fmt.toUpperCase()} report saved to your Downloads`, "good"); }
    catch (e) { toast((e as Error).message, "crit"); }
    finally { setBusy(null); }
  };

  if (err) return <ErrorState message={err} />;
  if (!scans) return <Spinner />;
  if (!scans.length) return (<><PageHeader title="Reports" /><Card><EmptyState icon={<FileText className="size-7" />} title="No reports yet" body="Each scan is saved on this PC so you can export it and see trends over time." action={<Link to="/scan"><Button variant="primary">Run a scan</Button></Link>} /></Card></>);

  const drives = Array.from(new Set(trends.flatMap((t) => Object.keys(t.disk_free)))).slice(0, 3);
  const diskData = trends.map((t) => ({ ts: t.ts, ...Object.fromEntries(drives.map((d) => [d, t.disk_free[d] ?? null])) }));
  const tempSeries = [{ key: "cpu_temp", label: "CPU", color: SERIES[0] }, { key: "gpu_temp", label: "GPU", color: SERIES[1] }, { key: "disk_temp", label: "Disk", color: SERIES[2] }]
    .filter((s) => trends.some((t) => (t as any)[s.key] != null));
  const enough = trends.length >= 2;
  // Scans spread over less than two days are labelled by time, otherwise by date.
  const fmtX = trends.length && trends[trends.length - 1].ts - trends[0].ts < 2 * 86400 ? fmtTime : fmtDay;

  return (
    <>
      <PageHeader title="Reports" subtitle="Scan history stored locally, with trends and exports." />
      {latest && (
        <Card className="p-5 mb-6 flex flex-wrap items-center gap-4">
          <div className="flex-1"><div className="font-medium">Export the latest report</div><div className="text-sm text-muted">Scan from {fmtDate(latest.started_at)}</div></div>
          {(["pdf", "html", "json"] as const).map((f) => <Button key={f} icon={<FileDown className="size-4" />} loading={busy === `${latest.id}-${f}`} onClick={() => exportAs(latest.id, f)}>{f.toUpperCase()}</Button>)}
        </Card>
      )}
      <div className="grid gap-4 lg:grid-cols-2 mb-6">
        <Card className="p-5">
          <h3 className="font-medium text-sm mb-3">Health score over time</h3>
          {enough ? <TimeChart data={trends} xKey="ts" series={[{ key: "health", label: "Health", color: SERIES[0] }]} unit="" yDomain={[0, 100]} fmtX={fmtX} />
            : <p className="text-sm text-muted py-12 text-center">Trends appear after your second scan.</p>}
        </Card>
        <Card className="p-5">
          <div className="flex items-center justify-between mb-3"><h3 className="font-medium text-sm">Free disk space (%)</h3><Legend series={drives.map((d, i) => ({ key: d, label: d, color: SERIES[i] }))} /></div>
          {enough && drives.length ? <TimeChart data={diskData} series={drives.map((d, i) => ({ key: d, label: d, color: SERIES[i] }))} unit="%" yDomain={[0, 100]} fmtX={fmtX} />
            : <p className="text-sm text-muted py-12 text-center">Trends appear after your second scan.</p>}
        </Card>
        {tempSeries.length > 0 && (
          <Card className="p-5 lg:col-span-2">
            <div className="flex items-center justify-between mb-3"><h3 className="font-medium text-sm">Temperatures at scan time (°C)</h3><Legend series={tempSeries} /></div>
            {enough ? <TimeChart data={trends} series={tempSeries} unit=" °C" fmtX={fmtX} /> : <p className="text-sm text-muted py-12 text-center">Trends appear after your second scan.</p>}
          </Card>
        )}
      </div>
      <h2 className="text-sm font-semibold text-muted uppercase tracking-wide mb-3">History</h2>
      <Card className="divide-y divide-line">
        {scans.map((s) => (
          <div key={s.id} className="flex flex-wrap items-center gap-4 px-5 py-3">
            <MiniRing score={s.health} size={40} />
            <div className="flex-1 min-w-[180px]">
              <div className="text-sm font-medium">{fmtDate(s.started_at)} {s.demo && <Pill tone="warn">Demo</Pill>}</div>
              <div className="text-xs text-muted">{s.issue_counts.critical ?? 0} critical · {s.issue_counts.warning ?? 0} warnings · {s.issue_counts.info ?? 0} suggestions</div>
            </div>
            <div className="flex gap-1">
              {(["pdf", "html", "json"] as const).map((f) => <Button key={f} size="sm" variant="ghost" loading={busy === `${s.id}-${f}`} onClick={() => exportAs(s.id, f)} aria-label={`Export ${f} for scan of ${fmtDate(s.started_at)}`}>{f.toUpperCase()}</Button>)}
            </div>
          </div>
        ))}
      </Card>
    </>
  );
}
