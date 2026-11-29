import { Bot, ChevronDown, Globe, Wrench } from "lucide-react";
import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { CATEGORY_LABELS } from "../lib/format";
import type { Issue } from "../lib/types";
import { Button, Pill, SeverityBadge } from "./ui";

function fmtEvidence(v: unknown): string {
  if (v === null || v === undefined) return "Not available";
  if (typeof v === "boolean") return v ? "yes" : "no";
  if (Array.isArray(v)) return v.join(", ");
  return String(v);
}

export function IssueCard({ issue, onFix, onLearn, defaultOpen = false }: { issue: Issue; onFix: (i: Issue) => void; onLearn: (i: Issue) => void; defaultOpen?: boolean }) {
  const [open, setOpen] = useState(defaultOpen);
  const nav = useNavigate();
  const panelId = `issue-${issue.id.replace(/[^a-zA-Z0-9]/g, "-")}`;
  const edge = { critical: "before:bg-crit", warning: "before:bg-warn", info: "before:bg-info" }[issue.severity];
  return (
    <article className={`card relative overflow-hidden before:absolute before:left-0 before:top-0 before:bottom-0 before:w-1 ${edge} fade-in`}>
      <button className="w-full text-left flex items-center gap-4 px-5 py-4" aria-expanded={open} aria-controls={panelId} onClick={() => setOpen(!open)}>
        <SeverityBadge severity={issue.severity} />
        <div className="flex-1 min-w-0">
          <div className="font-medium text-[15px] truncate">{issue.title}</div>
          <div className="text-[13px] text-muted mt-0.5">{CATEGORY_LABELS[issue.category]}{issue.fix ? " · One-click fix available" : " · Manual steps"}</div>
        </div>
        <ChevronDown className={`size-5 text-muted transition-transform ${open ? "rotate-180" : ""}`} aria-hidden />
      </button>
      {open && (
        <div id={panelId} className="px-5 pb-5 pt-1 space-y-5 fade-in">
          <p className="text-[15px] leading-relaxed text-ink/90 max-w-3xl">{issue.explanation}</p>
          <div className="grid gap-5 lg:grid-cols-2">
            {issue.causes.length > 0 && (
              <section>
                <h3 className="text-xs font-semibold uppercase tracking-wide text-muted mb-2">Likely causes</h3>
                <ul className="space-y-1.5 text-sm list-disc pl-5 marker:text-muted">{issue.causes.map((c) => <li key={c}>{c}</li>)}</ul>
              </section>
            )}
            <section>
              <h3 className="text-xs font-semibold uppercase tracking-wide text-muted mb-2">How to fix it</h3>
              <ol className="space-y-1.5 text-sm list-decimal pl-5 marker:text-muted">{issue.steps.map((s) => <li key={s}>{s}</li>)}</ol>
            </section>
          </div>
          {Object.keys(issue.evidence).length > 0 && (
            <div className="flex flex-wrap gap-2">
              {Object.entries(issue.evidence).map(([k, v]) => <Pill key={k}><span className="font-mono text-[11px]">{k.split(".").slice(-1)[0]}</span> {fmtEvidence(v)}</Pill>)}
            </div>
          )}
          <div className="flex flex-wrap gap-2 pt-1">
            {issue.fix && <Button variant="primary" icon={<Wrench className="size-4" />} onClick={() => onFix(issue)}>Fix now</Button>}
            <Button icon={<Globe className="size-4" />} onClick={() => onLearn(issue)}>Learn more</Button>
            <Button icon={<Bot className="size-4" />} onClick={() => nav(`/assistant?issue=${encodeURIComponent(issue.id)}`)}>Ask AI</Button>
          </div>
        </div>
      )}
    </article>
  );
}
