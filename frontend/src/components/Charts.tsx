import { CartesianGrid, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis, type TooltipProps } from "recharts";

function compact(v: number): string {
  if (Math.abs(v) >= 100 || Number.isInteger(v)) return v.toFixed(0);
  if (Math.abs(v) >= 1) return v.toFixed(1);
  return v.toFixed(2);
}

export interface SeriesDef { key: string; label: string; color: string }

/** Series colours follow the entity (slot order is fixed), validated for colour-vision deficiency. */
export const SERIES = ["var(--series-1)", "var(--series-2)", "var(--series-3)"] as const;

function ChartTooltip({ active, payload, label, unit, fmtX }: TooltipProps<number, string> & { unit: string; fmtX: (v: number) => string }) {
  if (!active || !payload?.length) return null;
  return (
    <div className="card shadow-lg px-3 py-2 text-xs">
      <div className="text-muted mb-1">{fmtX(label as number)}</div>
      {payload.map((p) => (
        <div key={p.dataKey as string} className="flex items-center gap-2">
          <span className="size-2 rounded-full" style={{ background: p.color }} />
          <span className="text-muted">{p.name}</span>
          <span className="ml-auto font-medium tabular-nums text-ink">{p.value === null || p.value === undefined ? "n/a" : `${(p.value as number).toFixed(1)}${unit}`}</span>
        </div>
      ))}
    </div>
  );
}

export function Legend({ series }: { series: SeriesDef[] }) {
  if (series.length < 2) return null;
  return (
    <div className="flex gap-4 text-xs text-muted">
      {series.map((s) => <span key={s.key} className="inline-flex items-center gap-1.5"><span className="h-0.5 w-3.5 rounded" style={{ background: s.color }} />{s.label}</span>)}
    </div>
  );
}

export function TimeChart({ data, series, unit, yDomain, height = 180, fmtX, xKey = "ts" }: {
  data: Record<string, any>[]; series: SeriesDef[]; unit: string; yDomain?: [number | "auto", number | "auto"]; height?: number;
  fmtX: (v: number) => string; xKey?: string;
}) {
  return (
    <div style={{ height }}>
      <ResponsiveContainer width="100%" height="100%">
        <LineChart data={data} margin={{ top: 6, right: 8, left: 0, bottom: 0 }}>
          <CartesianGrid stroke="var(--grid)" vertical={false} />
          <XAxis dataKey={xKey} type="number" domain={["dataMin", "dataMax"]} tickFormatter={fmtX} tick={{ fill: "var(--wr-muted)", fontSize: 11 }}
            axisLine={false} tickLine={false} minTickGap={40} />
          <YAxis domain={yDomain ?? [0, "auto"]} tick={{ fill: "var(--wr-muted)", fontSize: 11 }} axisLine={false} tickLine={false} width={48}
            tickFormatter={(v: number) => `${compact(v)}${unit.trim() === "%" ? "%" : ""}`} />
          <Tooltip content={<ChartTooltip unit={unit} fmtX={fmtX} />} cursor={{ stroke: "var(--wr-muted)", strokeDasharray: "3 3" }} />
          {series.map((s) => (
            <Line key={s.key} type="monotone" dataKey={s.key} name={s.label} stroke={s.color} strokeWidth={2} dot={false}
              activeDot={{ r: 4, strokeWidth: 2, stroke: "var(--wr-surface)" }} isAnimationActive={false} connectNulls />
          ))}
        </LineChart>
      </ResponsiveContainer>
    </div>
  );
}
