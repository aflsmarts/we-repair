import { CheckCircle2, FlaskConical, Sparkles, TriangleAlert } from "lucide-react";
import { useEffect, useState } from "react";
import { api } from "../lib/api";
import { useApp } from "../lib/store";
import type { FixPlan, FixResult } from "../lib/types";
import { Modal } from "./Modal";
import { Button, ErrorState, Pill, Spinner, Toggle } from "./ui";

interface BatchItem { fix_id: string; params: Record<string, unknown>; issue_id: string; issue_title: string; plan: FixPlan }

export function SafeFixAll({ open, onClose }: { open: boolean; onClose: () => void }) {
  const { settings, toast, refreshLatest } = useApp();
  const [items, setItems] = useState<BatchItem[] | null>(null);
  const [selected, setSelected] = useState<Set<number>>(new Set());
  const [err, setErr] = useState<string | null>(null);
  const [dryRun, setDryRun] = useState(false);
  const [confirmed, setConfirmed] = useState(false);
  const [running, setRunning] = useState(false);
  const [results, setResults] = useState<(FixResult & { fix_id: string; issue_id: string })[] | null>(null);

  useEffect(() => {
    if (!open) return;
    setItems(null); setErr(null); setResults(null); setConfirmed(false); setDryRun(settings?.dry_run_default ?? false);
    api.post<{ items: BatchItem[] }>("/api/safe-fixes/preview").then((r) => {
      setItems(r.items);
      setSelected(new Set(r.items.map((_, i) => i)));
    }).catch((e) => setErr(e.message));
  }, [open, settings?.dry_run_default]);

  const run = async () => {
    if (!items) return;
    setRunning(true);
    try {
      const chosen = items.filter((_, i) => selected.has(i)).map(({ fix_id, params, issue_id }) => ({ fix_id, params, issue_id }));
      const r = await api.post<{ results: (FixResult & { fix_id: string; issue_id: string })[] }>("/api/safe-fixes/run", { items: chosen, dry_run: dryRun, confirmed });
      setResults(r.results);
      const ok = r.results.filter((x) => x.ok).length;
      if (!dryRun) { toast(`${ok} of ${r.results.length} fixes applied`, ok === r.results.length ? "good" : "info"); refreshLatest(); }
    } catch (e) {
      setErr((e as Error).message);
    } finally {
      setRunning(false);
    }
  };

  const toggle = (i: number) => setSelected((s) => { const n = new Set(s); n.has(i) ? n.delete(i) : n.add(i); return n; });
  return (
    <Modal open={open} onClose={onClose} title="Fix all safe issues" wide
      footer={results ? <Button onClick={onClose}>Close</Button> : items && items.length > 0 && (
        <>
          <Button variant="ghost" onClick={onClose}>Cancel</Button>
          <Button variant="primary" onClick={run} loading={running} disabled={selected.size === 0 || (!dryRun && !confirmed)}
            icon={dryRun ? <FlaskConical className="size-4" /> : <Sparkles className="size-4" />}>
            {dryRun ? `Simulate ${selected.size} fixes` : `Apply ${selected.size} fixes`}
          </Button>
        </>
      )}>
      {err && <ErrorState message={err} />}
      {!items && !err && <div className="py-8"><Spinner label="Finding safe fixes…" /></div>}
      {items && items.length === 0 && !results && (
        <div className="py-6 text-sm text-muted">No issues can be fixed automatically right now. Fixes that need administrator rights or a restart are never included here; use “Fix now” on each issue instead.</div>
      )}
      {items && items.length > 0 && !results && (
        <div className="space-y-4">
          <p className="text-sm text-muted leading-relaxed">Only low-risk fixes that need no administrator rights are listed. Reversible ones can be undone from the action history.</p>
          <ul className="space-y-2">
            {items.map((it, i) => (
              <li key={i}>
                <label className="flex items-start gap-3 rounded-xl border border-line p-3 cursor-pointer hover:bg-surface-2">
                  <input type="checkbox" checked={selected.has(i)} onChange={() => toggle(i)} className="mt-1 size-4 accent-[var(--wr-accent)]" />
                  <div className="flex-1">
                    <div className="font-medium text-sm">{it.plan.title}</div>
                    <div className="text-[13px] text-muted mt-0.5">{it.plan.summary}</div>
                    <div className="text-xs text-muted mt-1">Fixes: {it.issue_title}</div>
                  </div>
                  {it.plan.reversible ? <Pill tone="good">Undo available</Pill> : <Pill>No undo</Pill>}
                </label>
              </li>
            ))}
          </ul>
          <div className="border-t border-line pt-2">
            <Toggle id="batch-dry" checked={dryRun} onChange={setDryRun} label="Dry run" description="Simulate every fix without changing anything." />
            {!dryRun && (
              <label className="flex items-start gap-3 mt-2 text-sm cursor-pointer">
                <input type="checkbox" checked={confirmed} onChange={(e) => setConfirmed(e.target.checked)} className="mt-0.5 size-4 accent-[var(--wr-accent)]" />
                <span>I have reviewed these {selected.size} fixes and want to apply them.</span>
              </label>
            )}
          </div>
        </div>
      )}
      {results && (
        <ul className="space-y-2">
          {results.map((r, i) => (
            <li key={i} className={`rounded-xl p-3 text-sm flex gap-2 ${r.ok ? "bg-good-soft" : "bg-crit-soft"}`}>
              {r.ok ? <CheckCircle2 className="size-4 text-good mt-0.5 shrink-0" /> : <TriangleAlert className="size-4 text-crit mt-0.5 shrink-0" />}
              <span>{r.dry_run && "Dry run: "}{r.message}</span>
            </li>
          ))}
        </ul>
      )}
    </Modal>
  );
}
