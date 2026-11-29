import { Pause, Play } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { Legend, SERIES, TimeChart, type SeriesDef } from "../components/Charts";
import { Button, Card, PageHeader, Spinner } from "../components/ui";
import { wsUrl } from "../lib/api";
import type { MonitorSample } from "../lib/types";

const WINDOW = 60;
const fmtSec = (ts: number) => new Date(ts * 1000).toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit", second: "2-digit" });

function Tile({ label, value, unit, sub }: { label: string; value: number | null | undefined; unit: string; sub?: string }) {
  return (
    <Card className="p-4">
      <div className="text-[13px] text-muted">{label}</div>
      <div className="text-2xl font-semibold tabular-nums mt-1">{value === null || value === undefined ? <span className="text-base text-muted font-normal">Not available</span> : <>{value.toFixed(value < 10 ? 1 : 0)}<span className="text-sm text-muted font-normal ml-1">{unit}</span></>}</div>
      {sub && <div className="text-xs text-muted mt-0.5">{sub}</div>}
    </Card>
  );
}

function ChartCard({ title, data, series, unit, yDomain }: { title: string; data: MonitorSample[]; series: SeriesDef[]; unit: string; yDomain?: [number, number | "auto"] }) {
  return (
    <Card className="p-5">
      <div className="flex items-center justify-between mb-3"><h3 className="font-medium text-sm">{title}</h3><Legend series={series} /></div>
      <TimeChart data={data} series={series} unit={unit} yDomain={yDomain} fmtX={fmtSec} />
    </Card>
  );
}

export function MonitorPage() {
  const [data, setData] = useState<MonitorSample[]>([]);
  const [paused, setPaused] = useState(false);
  const [status, setStatus] = useState<"connecting" | "live" | "closed">("connecting");
  const pausedRef = useRef(paused);
  pausedRef.current = paused;

  useEffect(() => {
    let ws: WebSocket | null = null;
    let retry: ReturnType<typeof setTimeout>;
    const connect = () => {
      ws = new WebSocket(wsUrl("/api/ws/monitor"));
      ws.onopen = () => setStatus("live");
      ws.onmessage = (ev) => {
        const m = JSON.parse(ev.data);
        if (pausedRef.current) return;
        if (m.history) setData(m.history.slice(-WINDOW));
        if (m.sample) setData((d) => [...d, m.sample].slice(-WINDOW));
      };
      ws.onclose = () => { setStatus("closed"); retry = setTimeout(connect, 2000); };
    };
    connect();
    return () => { clearTimeout(retry); if (ws) { ws.onclose = null; ws.close(); } };
  }, []);

  const last = data[data.length - 1];
  return (
    <>
      <PageHeader title="Live Monitor" subtitle="Real-time usage, sampled once per second. Sampling stops when you leave this page."
        actions={<>
          <span className={`text-xs inline-flex items-center gap-1.5 ${status === "live" ? "text-good" : "text-muted"}`}>
            <span className={`size-2 rounded-full ${status === "live" ? "bg-good animate-pulse" : "bg-line"}`} />{status === "live" ? (paused ? "Paused" : "Live") : "Connecting…"}
          </span>
          <Button size="sm" icon={paused ? <Play className="size-3.5" /> : <Pause className="size-3.5" />} onClick={() => setPaused(!paused)}>{paused ? "Resume" : "Pause"}</Button>
        </>} />
      {!last ? <Card className="p-10"><Spinner label="Collecting the first samples…" /></Card> : (
        <>
          <div className="grid gap-4 grid-cols-2 xl:grid-cols-4 mb-4">
            <Tile label="CPU" value={last.cpu} unit="%" sub={`${last.per_core.length} logical cores`} />
            <Tile label="Memory" value={last.ram} unit="%" sub={`${last.ram_used_gb} GB in use`} />
            <Tile label="Disk read + write" value={(last.disk_read_mbs ?? 0) + (last.disk_write_mbs ?? 0)} unit="MB/s" />
            <Tile label="CPU temperature" value={last.cpu_temp} unit="°C" sub={last.gpu_temp != null ? `GPU ${last.gpu_temp} °C` : "Updated every 5 s"} />
          </div>
          <div className="grid gap-4 lg:grid-cols-2">
            <ChartCard title="CPU usage" data={data} unit="%" yDomain={[0, 100]} series={[{ key: "cpu", label: "CPU", color: SERIES[0] }]} />
            <ChartCard title="Memory usage" data={data} unit="%" yDomain={[0, 100]} series={[{ key: "ram", label: "Memory", color: SERIES[0] }]} />
            <ChartCard title="Disk activity (MB/s)" data={data} unit=" MB/s" series={[{ key: "disk_read_mbs", label: "Read", color: SERIES[0] }, { key: "disk_write_mbs", label: "Write", color: SERIES[1] }]} />
            <ChartCard title="Network (Mbps)" data={data} unit=" Mbps" series={[{ key: "net_down_mbps", label: "Download", color: SERIES[0] }, { key: "net_up_mbps", label: "Upload", color: SERIES[1] }]} />
            {(last.cpu_temp != null || last.gpu_temp != null) && (
              <ChartCard title="Temperatures (°C)" data={data} unit=" °C" series={[{ key: "cpu_temp", label: "CPU", color: SERIES[0] }, { key: "gpu_temp", label: "GPU", color: SERIES[1] }]} />
            )}
            <Card className="p-5">
              <h3 className="font-medium text-sm mb-3">Per-core load</h3>
              <div className="flex items-end gap-1.5 h-[180px]" role="img" aria-label={`Per-core CPU load: ${last.per_core.map((v) => Math.round(v)).join(", ")} percent`}>
                {last.per_core.map((v, i) => (
                  <div key={i} className="flex-1 flex flex-col items-center gap-1 h-full justify-end" title={`Core ${i + 1}: ${v.toFixed(0)}%`}>
                    <div className="w-full max-w-8 rounded-t-[4px] bg-[var(--series-1)] transition-[height] duration-500" style={{ height: `${Math.max(2, v)}%` }} />
                    <span className="text-[10px] text-muted tabular-nums">{i + 1}</span>
                  </div>
                ))}
              </div>
            </Card>
          </div>
          {last.cpu_temp == null && <p className="text-xs text-muted mt-4">Temperatures are not available on this PC. On Windows, running LibreHardwareMonitor in the background lets We Repair read CPU and GPU sensors.</p>}
        </>
      )}
    </>
  );
}
