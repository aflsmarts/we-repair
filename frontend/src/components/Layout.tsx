import { Activity, Bot, FileText, LayoutDashboard, Moon, ScanSearch, Settings as SettingsIcon, Sun, Wrench, X, Monitor } from "lucide-react";
import { NavLink, Outlet } from "react-router-dom";
import { useApp } from "../lib/store";

const NAV = [
  { to: "/", label: "Dashboard", icon: LayoutDashboard, end: true },
  { to: "/scan", label: "Scan", icon: ScanSearch },
  { to: "/issues", label: "Issues & Fixes", icon: Wrench },
  { to: "/monitor", label: "Live Monitor", icon: Activity },
  { to: "/assistant", label: "AI Assistant", icon: Bot },
  { to: "/reports", label: "Reports", icon: FileText },
  { to: "/settings", label: "Settings", icon: SettingsIcon },
];

function ThemeSwitch() {
  const { settings, saveSettings } = useApp();
  const options = [
    { v: "light", icon: Sun, label: "Light theme" },
    { v: "system", icon: Monitor, label: "System theme" },
    { v: "dark", icon: Moon, label: "Dark theme" },
  ] as const;
  return (
    <div className="flex rounded-xl bg-surface-2 p-1" role="radiogroup" aria-label="Theme">
      {options.map(({ v, icon: Icon, label }) => (
        <button key={v} role="radio" aria-checked={settings?.theme === v} aria-label={label} title={label}
          onClick={() => saveSettings({ theme: v })}
          className={`flex-1 grid place-items-center h-8 rounded-lg transition-colors ${settings?.theme === v ? "bg-surface shadow-sm text-ink" : "text-muted hover:text-ink"}`}>
          <Icon className="size-4" />
        </button>
      ))}
    </div>
  );
}

function Toasts() {
  const { toasts, dismissToast } = useApp();
  return (
    <div className="fixed bottom-5 right-5 z-[60] flex flex-col gap-2 w-80" aria-live="polite">
      {toasts.map((t) => (
        <div key={t.id} className={`card shadow-lg px-4 py-3 text-sm flex items-start gap-3 fade-in border-l-4 ${t.tone === "good" ? "border-l-good" : t.tone === "crit" ? "border-l-crit" : "border-l-accent"}`}>
          <div className="flex-1">{t.text}</div>
          <button onClick={() => dismissToast(t.id)} aria-label="Dismiss" className="text-muted hover:text-ink"><X className="size-4" /></button>
        </div>
      ))}
    </div>
  );
}

export function Layout() {
  const { system, job, latest } = useApp();
  const openIssues = latest?.issues.length ?? 0;
  return (
    <div className="h-full flex">
      <a href="#main" className="sr-only focus:not-sr-only focus:absolute focus:z-50 focus:m-3 focus:p-2 focus:bg-surface">Skip to content</a>
      <aside className="w-[240px] shrink-0 border-r border-line bg-surface flex flex-col">
        <div className="px-5 pt-6 pb-7 flex items-center gap-3">
          <img src="./favicon.svg" alt="" className="size-9" />
          <div>
            <div className="font-semibold tracking-tight leading-5">We Repair</div>
            <div className="text-xs text-muted">PC health & fixes</div>
          </div>
        </div>
        <nav className="flex-1 px-3 space-y-0.5" aria-label="Main">
          {NAV.map(({ to, label, icon: Icon, end }) => (
            <NavLink key={to} to={to} end={end}
              className={({ isActive }) => `flex items-center gap-3 px-3 h-10 rounded-xl text-[14px] transition-colors ${isActive ? "bg-accent-soft text-accent font-medium" : "text-muted hover:text-ink hover:bg-surface-2"}`}>
              <Icon className="size-[18px]" aria-hidden />
              <span className="flex-1">{label}</span>
              {to === "/scan" && job?.state === "running" && <span className="text-xs tabular-nums">{job.percent}%</span>}
              {to === "/issues" && openIssues > 0 && <span className="text-xs rounded-full bg-surface-2 px-2 py-0.5 tabular-nums">{openIssues}</span>}
            </NavLink>
          ))}
        </nav>
        <div className="p-4 space-y-3">
          {system?.demo && <div className="text-xs rounded-xl bg-warn-soft text-warn px-3 py-2 leading-snug">Demo mode: showing a sample Windows PC.</div>}
          <ThemeSwitch />
          <div className="text-[11px] text-muted px-1">v{system?.version ?? "…"} · data stays on this PC</div>
        </div>
      </aside>
      <main id="main" className="flex-1 overflow-y-auto">
        <div className="max-w-[1180px] mx-auto px-10 py-9"><Outlet /></div>
      </main>
      <Toasts />
    </div>
  );
}
