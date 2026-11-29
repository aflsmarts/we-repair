import { CheckCircle2, ExternalLink, FlaskConical, History, RotateCcw, ShieldAlert, ShieldCheck, Terminal, TriangleAlert } from "lucide-react";
import { useEffect, useState } from "react";
import { api } from "../lib/api";
import { useApp } from "../lib/store";
import type { FixPlan, FixResult } from "../lib/types";
import { Modal } from "./Modal";
import { Button, ErrorState, Pill, Spinner, Toggle } from "./ui";

export function PlanDetails({ plan }: { plan: FixPlan }) {
  return (
    <div className="space-y-4">
      <p className="text-[15px] leading-relaxed">{plan.summary}</p>
      <div className="flex flex-wrap gap-2">
        {plan.requires_admin ? <Pill tone="warn"><ShieldAlert className="size-3.5" />Needs administrator{plan.will_prompt_uac ? " (Windows will ask)" : ""}</Pill> : <Pill tone="good"><ShieldCheck className="size-3.5" />No admin rights needed</Pill>}
        {plan.restore_point && <Pill tone="accent"><History className="size-3.5" />Restore point first</Pill>}
        {plan.reversible ? <Pill tone="good"><RotateCcw className="size-3.5" />Can be undone</Pill> : <Pill tone="muted">Cannot be undone</Pill>}
        {plan.reboot_required && <Pill tone="warn">Restart required</Pill>}
        <Pill tone={plan.risk === "low" ? "muted" : "warn"}>Risk: {plan.risk}</Pill>
        <Pill tone="muted">Takes {plan.estimated}</Pill>
      </div>
      <div>
        <div className="text-xs font-semibold uppercase tracking-wide text-muted mb-2">Exactly what will happen</div>
        <ol className="space-y-2">
          {plan.steps.map((s, i) => (
            <li key={i} className="rounded-xl bg-surface-2 px-3 py-2.5">
              <div className="text-sm">{i + 1}. {s.description}</div>
              {s.detail && <code className="mt-1 flex items-start gap-2 text-[12.5px] text-muted break-all font-mono"><Terminal className="size-3.5 mt-0.5 shrink-0" />{s.detail}</code>}
            </li>
          ))}
        </ol>
      </div>
      {plan.warnings.length > 0 && (
        <div className="rounded-xl bg-warn-soft text-warn p-3 text-sm space-y-1">
          {plan.warnings.map((w) => <div key={w} className="flex gap-2"><TriangleAlert className="size-4 shrink-0 mt-0.5" />{w}</div>)}
        </div>
      )}
    </div>
  );
}

export function ResultView({ result }: { result: FixResult }) {
  return (
    <div className={`rounded-xl p-4 ${result.ok ? "bg-good-soft" : "bg-crit-soft"}`} role="status">
      <div className={`flex items-start gap-2 font-medium ${result.ok ? "text-good" : "text-crit"}`}>
        {result.ok ? <CheckCircle2 className="size-5 shrink-0" /> : <TriangleAlert className="size-5 shrink-0" />}
        <span>{result.dry_run && <span className="mr-1">Dry run:</span>}{result.message}</span>
      </div>
      {result.actions.length > 0 && (
        <details className="mt-3 text-sm">
          <summary className="cursor-pointer text-muted">{result.dry_run ? "Actions that would run" : "Actions performed"} ({result.actions.length})</summary>
          <ul className="mt-2 space-y-1 font-mono text-[12px] text-ink/80">{result.actions.map((a, i) => <li key={i} className="break-all">{a}</li>)}</ul>
        </details>
      )}
      {result.output && !result.dry_run && (
        <details className="mt-2 text-sm"><summary className="cursor-pointer text-muted">Command output</summary>
          <pre className="mt-2 max-h-48 overflow-auto text-[12px] whitespace-pre-wrap">{result.output}</pre></details>
      )}
      {result.reboot_required && <div className="mt-2 text-sm">Restart your PC to finish this fix.</div>}
    </div>
  );
}

export function FixDialog({ fix, issueId, issueTitle, onClose, onDone }: {
  fix: { id: string; params: Record<string, unknown> } | null; issueId?: string; issueTitle?: string; onClose: () => void; onDone?: () => void;
}) {
  const { settings, toast } = useApp();
  const [plan, setPlan] = useState<FixPlan | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [dryRun, setDryRun] = useState(false);
  const [confirmed, setConfirmed] = useState(false);
  const [running, setRunning] = useState(false);
  const [result, setResult] = useState<FixResult | null>(null);

  useEffect(() => {
    if (!fix) return;
    setPlan(null); setErr(null); setResult(null); setConfirmed(false); setDryRun(settings?.dry_run_default ?? false);
    api.post<FixPlan>(`/api/fixes/${fix.id}/preview`, { params: fix.params })
      .then((p) => { setPlan(p); if (!p.supported) setDryRun(true); }).catch((e) => setErr(e.message));
  }, [fix, settings?.dry_run_default]);

  const run = async (allowNoRestorePoint = false) => {
    if (!fix || !plan) return;
    setRunning(true);
    try {
      const r = await api.post<FixResult>(`/api/fixes/${fix.id}/run`, {
        params: fix.params, dry_run: dryRun, confirmed: confirmed || plan.harmless, allow_no_restore_point: allowNoRestorePoint, issue_id: issueId,
      });
      setResult(r);
      if (r.ok && !r.dry_run) { toast(r.message, "good"); onDone?.(); }
    } catch (e) {
      setResult({ ok: false, message: (e as Error).message, dry_run: dryRun, actions: [], output: "", reboot_required: false, status: "error" });
    } finally {
      setRunning(false);
    }
  };

  const unsupported = plan && !plan.supported;
  return (
    <Modal open={!!fix} onClose={onClose} title={plan?.title ?? "Fix"} wide
      footer={result ? (
        <>
          {result.status === "restore_point_failed" && <Button variant="secondary" onClick={() => run(true)} loading={running}>Continue without a restore point</Button>}
          {result.dry_run && result.ok && <Button variant="primary" onClick={() => { setResult(null); setDryRun(false); }}>Run it for real…</Button>}
          <Button onClick={onClose}>Close</Button>
        </>
      ) : plan && (
        <>
          <Button variant="ghost" onClick={onClose}>Cancel</Button>
          {plan.harmless ? (
            <Button variant="primary" icon={<ExternalLink className="size-4" />} onClick={() => run()} loading={running} disabled={!!unsupported}>Open</Button>
          ) : (
            <Button variant="primary" icon={dryRun ? <FlaskConical className="size-4" /> : undefined} onClick={() => run()} loading={running}
              disabled={(!!unsupported && !dryRun) || (!dryRun && !confirmed)}>
              {dryRun ? "Simulate (dry run)" : plan.requires_admin ? "Apply fix (admin)" : "Apply fix"}
            </Button>
          )}
        </>
      )}>
      {issueTitle && <div className="text-sm text-muted mb-3">For: {issueTitle}</div>}
      {err && <ErrorState message={err} />}
      {!plan && !err && <div className="py-8"><Spinner label="Preparing a preview…" /></div>}
      {plan && !result && (
        <div className="space-y-5">
          {unsupported && (
            <div role="note" className="rounded-xl bg-surface-2 p-3 text-sm">This fix runs only on Windows. You can still simulate it with a dry run, or follow the manual steps.</div>
          )}
          <PlanDetails plan={plan} />
          {!plan.harmless && (
            <div className="border-t border-line pt-2">
              <Toggle id="dry-run" checked={dryRun} onChange={setDryRun} label="Dry run"
                description="Show what would be done without changing anything." />
              {!dryRun && !unsupported && (
                <label className="flex items-start gap-3 mt-2 text-sm cursor-pointer">
                  <input type="checkbox" checked={confirmed} onChange={(e) => setConfirmed(e.target.checked)} className="mt-0.5 size-4 accent-[var(--wr-accent)]" />
                  <span>I have read what this fix will do and want to apply it.</span>
                </label>
              )}
            </div>
          )}
        </div>
      )}
      {result && <ResultView result={result} />}
    </Modal>
  );
}
