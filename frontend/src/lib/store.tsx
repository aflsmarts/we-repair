import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { api, ApiError, wsUrl } from "./api";
import type { Scan, ScanJob, Settings, SystemInfo } from "./types";

interface Toast { id: number; tone: "good" | "crit" | "info"; text: string }

interface AppState {
  system: SystemInfo | null;
  settings: Settings | null;
  latest: Scan | null;
  latestLoading: boolean;
  latestError: string | null;
  job: ScanJob | null;
  startScan: () => Promise<void>;
  refreshLatest: () => Promise<void>;
  saveSettings: (s: Partial<Settings>) => Promise<void>;
  reloadSettings: () => Promise<void>;
  toast: (text: string, tone?: Toast["tone"]) => void;
  toasts: Toast[];
  dismissToast: (id: number) => void;
}

const Ctx = createContext<AppState | null>(null);

export function useApp(): AppState {
  const v = useContext(Ctx);
  if (!v) throw new Error("useApp outside provider");
  return v;
}

function applyTheme(theme: Settings["theme"] | undefined) {
  const dark = theme === "dark" || ((theme ?? "system") === "system" && window.matchMedia("(prefers-color-scheme: dark)").matches);
  document.documentElement.classList.toggle("dark", dark);
}

export function AppProvider({ children }: { children: ReactNode }) {
  const [system, setSystem] = useState<SystemInfo | null>(null);
  const [settings, setSettings] = useState<Settings | null>(null);
  const [latest, setLatest] = useState<Scan | null>(null);
  const [latestLoading, setLatestLoading] = useState(true);
  const [latestError, setLatestError] = useState<string | null>(null);
  const [job, setJob] = useState<ScanJob | null>(null);
  const [toasts, setToasts] = useState<Toast[]>([]);
  const toastId = useRef(0);
  const wsRef = useRef<WebSocket | null>(null);

  const toast = useCallback((text: string, tone: Toast["tone"] = "info") => {
    const id = ++toastId.current;
    setToasts((t) => [...t, { id, tone, text }]);
    setTimeout(() => setToasts((t) => t.filter((x) => x.id !== id)), 5000);
  }, []);
  const dismissToast = useCallback((id: number) => setToasts((t) => t.filter((x) => x.id !== id)), []);

  const refreshLatest = useCallback(async () => {
    setLatestLoading(true);
    try {
      setLatest(await api.get<Scan | null>("/api/scans/latest"));
      setLatestError(null);
    } catch (e) {
      if (e instanceof ApiError && e.status === 404) setLatest(null);
      else setLatestError((e as Error).message);
    } finally {
      setLatestLoading(false);
    }
  }, []);

  const reloadSettings = useCallback(async () => {
    const s = await api.get<Settings>("/api/settings");
    setSettings(s);
    applyTheme(s.theme);
  }, []);

  const saveSettings = useCallback(async (patch: Partial<Settings>) => {
    const s = await api.put<Settings>("/api/settings", patch);
    setSettings(s);
    applyTheme(s.theme);
  }, []);

  const follow = useCallback((j: ScanJob) => {
    setJob(j);
    wsRef.current?.close();
    const ws = new WebSocket(wsUrl(`/api/ws/scan/${j.job_id}`));
    wsRef.current = ws;
    let finished = false;
    ws.onmessage = (ev) => {
      const snap = JSON.parse(ev.data) as ScanJob;
      setJob(snap);
      if (snap.state === "done") {
        finished = true;
        refreshLatest();
        toast("Scan complete", "good");
      } else if (snap.state === "error") {
        finished = true;
        toast(`Scan failed: ${snap.error}`, "crit");
      }
    };
    // Fallback to polling if the socket drops before the scan finishes.
    ws.onclose = () => {
      if (finished) return;
      const poll = async () => {
        try {
          const snap = await api.get<ScanJob>(`/api/scan/jobs/${j.job_id}`);
          setJob(snap);
          if (snap.state === "running") setTimeout(poll, 500);
          else if (snap.state === "done") refreshLatest();
        } catch { /* ignore */ }
      };
      poll();
    };
  }, [refreshLatest, toast]);

  const startScan = useCallback(async () => {
    try {
      follow(await api.post<ScanJob>("/api/scan", {}));
    } catch (e) {
      toast((e as Error).message, "crit");
    }
  }, [follow, toast]);

  useEffect(() => {
    api.get<SystemInfo>("/api/system").then(setSystem).catch(() => undefined);
    reloadSettings().catch(() => applyTheme("system"));
    refreshLatest();
    api.get<ScanJob>("/api/scan/running").then((j) => { if (j.state === "running") follow(j); }).catch(() => undefined);
    const mq = window.matchMedia("(prefers-color-scheme: dark)");
    const onChange = () => setSettings((s) => { applyTheme(s?.theme); return s; });
    mq.addEventListener("change", onChange);
    return () => { mq.removeEventListener("change", onChange); wsRef.current?.close(); };
  }, [follow, refreshLatest, reloadSettings]);

  const value = useMemo<AppState>(() => ({
    system, settings, latest, latestLoading, latestError, job, startScan, refreshLatest, saveSettings, reloadSettings,
    toast, toasts, dismissToast,
  }), [system, settings, latest, latestLoading, latestError, job, startScan, refreshLatest, saveSettings, reloadSettings, toast, toasts, dismissToast]);

  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}
