import { CheckCircle2, ClipboardList, FlaskConical, RotateCcw, Search, ShieldCheck, Sparkles, TriangleAlert } from "lucide-react";
import { useCallback, useEffect, useMemo, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { FixDialog } from "../components/FixDialog";
import { IssueCard } from "../components/IssueCard";
import { OnlineHelp } from "../components/OnlineHelp";
import { SafeFixAll } from "../components/SafeFixAll";
import { Button, Card, EmptyState, ErrorState, PageHeader, Pill, Spinner } from "../components/ui";
import { api } from "../lib/api";
import { CATEGORY_LABELS, fmtDate } from "../lib/format";
import { useApp } from "../lib/store";
import type { ActionRecord, CategoryKey, Issue, Severity } from "../lib/types";

function ActionHistory() {
  const { toast } = useApp();
  const [rows, setRows] = useState<ActionRecord[] | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState<number | null>(null);
  const load = useCallback(() => api.get<ActionRecord[]>("/api/actions").then(setRows).catch((e) => setErr(e.message)), []);
  useEffect(() => { load(); }, [load]);
  const undo = async (a: ActionRecord) => {
    setBusy(a.id);
    try {
      const r = await api.post<{ ok: boolean; message: string }>(`/api/actions/${a.id}/undo`);
      toast(r.message, r.ok ? "good" : "crit");
      load();
    } catch (e) { toast((e as Error).message, "crit"); }
    finally { setBusy(null); }
  };
  if (err) return <ErrorState message={err} onRetry={load} />;
  if (!rows) return <Spinner />;
  if (!rows.length) return <Card><EmptyState icon={<ClipboardList className="size-7" />} title="No fixes run yet" body="Every fix you run or simulate is logged here, with exactly what it did and an Undo button where possible." /></Card>;
  return (
    <Card className="divide-y divide-line">
      {rows.map((a) => (
        <div key={a.id} className="p-4 flex items-start gap-4">
          <div className={`size-9 rounded-xl grid place-items-center shrink-0 ${a.dry_run ? "bg-surface-2 text-muted" : a.ok ? "bg-good-soft text-good" : "bg-crit-soft text-crit"}`}>
            {a.dry_run ? <FlaskConical className="size-4" /> : a.ok ? <CheckCircle2 className="size-4" /> : <TriangleAlert className="size-4" />}
          </div>
          <div className="flex-1 min-w-0">
            <div className="flex flex-wrap items-center gap-2">
              <span className="font-medium text-sm">{a.title}</span>
              {a.dry_run && <Pill>Dry run</Pill>}
              {a.undone && <Pill tone="accent">Undone</Pill>}
            </div>
            <div className="text-[13px] text-muted mt-0.5">{a.message}</div>
            <details className="mt-1"><summary className="text-xs text-muted cursor-pointer">Details</summary>
              <ul className="mt-1 font-mono text-[11.5px] text-ink/75 space-y-0.5">{a.actions.map((x, i) => <li key={i} className="break-all">{x}</li>)}</ul></details>
          </div>
          <div className="text-xs text-muted whitespace-nowrap">{fmtDate(a.ts)}</div>
          {a.can_undo && <Button size="sm" icon={<RotateCcw className="size-3.5" />} onClick={() => undo(a)} loading={busy === a.id}>Undo</Button>}
        </div>
      ))}
    </Card>
  );
}

export function IssuesPage() {
  const { latest, latestLoading } = useApp();
  const [params, setParams] = useSearchParams();
  const tab = params.get("tab") === "history" ? "history" : "issues";
  const category = (params.get("category") ?? "all") as CategoryKey | "all";
  const [severity, setSeverity] = useState<Severity | "all">("all");
  const [q, setQ] = useState("");
  const [fixIssue, setFixIssue] = useState<Issue | null>(null);
  const [learn, setLearn] = useState<Issue | null>(null);
  const [fixAll, setFixAll] = useState(false);

  const issues = useMemo(() => (latest?.issues ?? []).filter((i) =>
    (category === "all" || i.category === category) && (severity === "all" || i.severity === severity) &&
    (!q || `${i.title} ${i.explanation}`.toLowerCase().includes(q.toLowerCase()))), [latest, category, severity, q]);

  const set = (k: string, v: string | null) => { const p = new URLSearchParams(params); v === null ? p.delete(k) : p.set(k, v); setParams(p, { replace: true }); };
  const chip = (active: boolean) => `h-8 px-3 rounded-full text-[13px] border transition-colors ${active ? "bg-ink text-surface border-ink" : "border-line text-muted hover:text-ink"}`;

  return (
    <>
      <PageHeader title="Issues & Fixes" subtitle="Plain-language explanations, step-by-step fixes, and safe one-click repairs."
        actions={tab === "issues" && latest && <Button variant="primary" icon={<Sparkles className="size-4" />} onClick={() => setFixAll(true)}>Fix all safe issues</Button>} />
      <div role="tablist" aria-label="View" className="flex gap-1 mb-6 border-b border-line">
        {(["issues", "history"] as const).map((t) => (
          <button key={t} role="tab" aria-selected={tab === t} onClick={() => set("tab", t === "issues" ? null : t)}
            className={`px-4 h-10 text-sm -mb-px border-b-2 ${tab === t ? "border-accent text-ink font-medium" : "border-transparent text-muted hover:text-ink"}`}>
            {t === "issues" ? `Issues${latest ? ` (${latest.issues.length})` : ""}` : "Action history"}
          </button>
        ))}
      </div>

      {tab === "history" ? <ActionHistory /> : latestLoading && !latest ? <Spinner /> : !latest ? (
        <Card><EmptyState icon={<Search className="size-7" />} title="No scan yet" body="Run a scan to see issues and fixes." action={<Link to="/scan"><Button variant="primary">Go to Scan</Button></Link>} /></Card>
      ) : (
        <>
          <div className="flex flex-wrap items-center gap-2 mb-5">
            {(["all", "critical", "warning", "info"] as const).map((s) => (
              <button key={s} className={chip(severity === s)} aria-pressed={severity === s} onClick={() => setSeverity(s)}>
                {s === "all" ? "All" : s[0].toUpperCase() + s.slice(1)} <span className="tabular-nums opacity-70">{s === "all" ? latest.issues.length : latest.issues.filter((i) => i.severity === s).length}</span>
              </button>
            ))}
            <select aria-label="Category" value={category} onChange={(e) => set("category", e.target.value === "all" ? null : e.target.value)}
              className="h-8 px-3 rounded-full text-[13px] border border-line bg-surface text-ink">
              <option value="all">All categories</option>
              {(Object.keys(CATEGORY_LABELS) as CategoryKey[]).map((c) => <option key={c} value={c}>{CATEGORY_LABELS[c]}</option>)}
            </select>
            <div className="relative ml-auto">
              <Search className="size-4 absolute left-3 top-1/2 -translate-y-1/2 text-muted" aria-hidden />
              <input type="search" value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search issues" aria-label="Search issues"
                className="h-9 w-64 pl-9 pr-3 rounded-xl border border-line bg-surface text-sm placeholder:text-muted" />
            </div>
          </div>
          {issues.length === 0 ? (
            <Card><EmptyState icon={<ShieldCheck className="size-7" />} title={latest.issues.length ? "Nothing matches these filters" : "No issues found"}
              body={latest.issues.length ? "Try another category or severity." : "Your PC passed every check."} /></Card>
          ) : (
            <div className="space-y-3">{issues.map((i, n) => <IssueCard key={i.id} issue={i} onFix={setFixIssue} onLearn={setLearn} defaultOpen={n === 0 && i.severity === "critical"} />)}</div>
          )}
        </>
      )}
      <SafeFixAll open={fixAll} onClose={() => setFixAll(false)} />
      <FixDialog fix={fixIssue?.fix ?? null} issueId={fixIssue?.id} issueTitle={fixIssue?.title} onClose={() => setFixIssue(null)} />
      <OnlineHelp issue={learn} onClose={() => setLearn(null)} />
    </>
  );
}
