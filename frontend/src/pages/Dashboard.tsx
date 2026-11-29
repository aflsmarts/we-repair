import { Battery, Cpu, Gauge, HardDrive, MemoryStick, MonitorSmartphone, Network, ScanSearch, ShieldCheck, Sparkles, AppWindow, ArrowRight } from "lucide-react";
import { useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { FixDialog } from "../components/FixDialog";
import { HealthRing, MiniRing } from "../components/HealthRing";
import { IssueCard } from "../components/IssueCard";
import { OnlineHelp } from "../components/OnlineHelp";
import { SafeFixAll } from "../components/SafeFixAll";
import { Button, Card, EmptyState, ErrorState, PageHeader, Skeleton } from "../components/ui";
import { CATEGORY_LABELS, fmtDate, scoreTone, scoreWord, timeAgo, toneBg, toneText } from "../lib/format";
import { useApp } from "../lib/store";
import type { CategoryKey, Issue } from "../lib/types";

const ICONS: Record<CategoryKey, typeof Cpu> = {
  cpu: Cpu, memory: MemoryStick, storage: HardDrive, gpu: MonitorSmartphone, network: Network,
  software: AppWindow, security: ShieldCheck, power: Battery,
};

function ScanProgressInline() {
  const { job } = useApp();
  if (!job || job.state !== "running") return null;
  return (
    <Card className="p-5 mb-6 fade-in">
      <div className="flex items-center justify-between text-sm mb-2"><span className="font-medium">Scanning your PC…</span><span className="tabular-nums text-muted">{job.percent}%</span></div>
      <div className="h-2 rounded-full bg-surface-2 overflow-hidden" role="progressbar" aria-valuenow={job.percent} aria-valuemin={0} aria-valuemax={100}>
        <div className="h-full bg-accent rounded-full transition-all duration-300" style={{ width: `${job.percent}%` }} />
      </div>
    </Card>
  );
}

export function Dashboard() {
  const { latest, latestLoading, latestError, refreshLatest, startScan, job } = useApp();
  const nav = useNavigate();
  const [fixAll, setFixAll] = useState(false);
  const [fixIssue, setFixIssue] = useState<Issue | null>(null);
  const [learn, setLearn] = useState<Issue | null>(null);
  const running = job?.state === "running";

  if (latestLoading && !latest) {
    return (<div><Skeleton className="h-10 w-60 mb-8" /><Skeleton className="h-64 mb-6" /><div className="grid grid-cols-4 gap-4">{Array.from({ length: 8 }).map((_, i) => <Skeleton key={i} className="h-28" />)}</div></div>);
  }
  if (latestError) return <ErrorState message={latestError} onRetry={refreshLatest} />;
  if (!latest) {
    return (
      <>
        <PageHeader title="Welcome to We Repair" subtitle="Find out what's slowing down or endangering your PC, and fix it safely." />
        <ScanProgressInline />
        <Card>
          <EmptyState icon={<ScanSearch className="size-7" />} title="Run your first scan"
            body="We Repair checks your hardware, Windows, drivers, security and performance in about a minute. Nothing is changed and nothing leaves this PC."
            action={<Button variant="primary" size="lg" onClick={startScan} loading={running}>{running ? "Scanning…" : "Scan my PC"}</Button>} />
        </Card>
      </>
    );
  }

  const counts = { critical: 0, warning: 0, info: 0 };
  latest.issues.forEach((i) => counts[i.severity]++);
  const byCat = (c: CategoryKey) => latest.issues.filter((i) => i.category === c);
  const os = latest.sections.os?.data ?? {};
  const board = latest.sections.board?.data ?? {};
  const overall = latest.health.overall;
  const tone = scoreTone(overall);

  return (
    <>
      <PageHeader title="Dashboard"
        subtitle={<>Last scan {timeAgo(latest.started_at)} <span className="text-muted/70">({fmtDate(latest.started_at)})</span></>}
        actions={<Button icon={<ScanSearch className="size-4" />} onClick={startScan} loading={running}>{running ? "Scanning…" : "Scan again"}</Button>} />
      <ScanProgressInline />

      <Card className="p-8 flex flex-wrap items-center gap-10 mb-6 fade-in">
        <HealthRing score={overall} />
        <div className="flex-1 min-w-[300px]">
          <div className={`inline-flex items-center gap-2 rounded-full px-3 py-1 text-sm font-medium ${toneBg[tone]} ${toneText[tone]}`}>
            <Gauge className="size-4" /> {scoreWord(overall)}
          </div>
          <h2 className="text-2xl font-semibold tracking-tight mt-3">
            {counts.critical > 0 ? `${counts.critical} critical problem${counts.critical > 1 ? "s" : ""} need${counts.critical > 1 ? "" : "s"} your attention`
              : counts.warning > 0 ? "Your PC is OK, with a few things to improve" : "Your PC looks healthy"}
          </h2>
          <p className="text-muted mt-1.5 text-[15px]">
            {[os.name, os.display_version].filter(Boolean).join(" ") || "Unknown OS"}
            {board.system_model ? ` · ${board.system_manufacturer ?? ""} ${board.system_model}` : ""}
          </p>
          <dl className="flex gap-8 mt-5">
            {([["critical", "Critical", "text-crit"], ["warning", "Warnings", "text-warn"], ["info", "Suggestions", "text-info"]] as const).map(([k, l, c]) => (
              <div key={k}><dt className="text-[13px] text-muted">{l}</dt><dd className={`text-2xl font-semibold tabular-nums ${c}`}>{counts[k]}</dd></div>
            ))}
          </dl>
          <div className="flex flex-wrap gap-2 mt-6">
            <Button variant="primary" icon={<Sparkles className="size-4" />} onClick={() => setFixAll(true)}>Fix all safe issues</Button>
            <Button onClick={() => nav("/issues")} icon={<ArrowRight className="size-4" />}>Review all issues</Button>
          </div>
        </div>
      </Card>

      <h2 className="text-sm font-semibold text-muted uppercase tracking-wide mb-3">Categories</h2>
      <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-4 mb-8">
        {(Object.keys(CATEGORY_LABELS) as CategoryKey[]).map((c) => {
          const s = latest.health.categories[c];
          const issues = byCat(c);
          const Icon = ICONS[c];
          const t = scoreTone(s);
          return (
            <Link key={c} to={`/issues?category=${c}`} className="card p-4 flex items-center gap-3 hover:border-accent/50 hover:shadow-sm transition fade-in">
              <div className={`size-10 rounded-xl grid place-items-center ${toneBg[t]} ${toneText[t]}`}><Icon className="size-5" aria-hidden /></div>
              <div className="flex-1 min-w-0">
                <div className="font-medium text-[15px]">{CATEGORY_LABELS[c]}</div>
                <div className={`text-[13px] ${s === null ? "text-muted" : toneText[t]}`}>
                  {s === null ? "Not available" : issues.length === 0 ? "No issues" : `${issues.length} issue${issues.length > 1 ? "s" : ""}`}
                </div>
              </div>
              <MiniRing score={s} />
            </Link>
          );
        })}
      </div>

      {latest.issues.length > 0 && (
        <>
          <div className="flex items-center justify-between mb-3">
            <h2 className="text-sm font-semibold text-muted uppercase tracking-wide">Most important</h2>
            <Link to="/issues" className="text-sm text-accent hover:underline">View all {latest.issues.length}</Link>
          </div>
          <div className="space-y-3">
            {latest.issues.slice(0, 4).map((i) => <IssueCard key={i.id} issue={i} onFix={setFixIssue} onLearn={setLearn} />)}
          </div>
        </>
      )}

      <SafeFixAll open={fixAll} onClose={() => setFixAll(false)} />
      <FixDialog fix={fixIssue?.fix ?? null} issueId={fixIssue?.id} issueTitle={fixIssue?.title} onClose={() => setFixIssue(null)} />
      <OnlineHelp issue={learn} onClose={() => setLearn(null)} />
    </>
  );
}
