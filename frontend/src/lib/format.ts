import type { CategoryKey, Severity } from "./types";

export const CATEGORY_LABELS: Record<CategoryKey, string> = {
  cpu: "CPU", memory: "Memory", storage: "Storage", gpu: "GPU", network: "Network",
  software: "Software", security: "Security", power: "Power",
};

export const SEVERITY_LABELS: Record<Severity, string> = { critical: "Critical", warning: "Warning", info: "Info" };

export function scoreTone(score: number | null | undefined): "good" | "warn" | "crit" | "none" {
  if (score === null || score === undefined) return "none";
  if (score >= 80) return "good";
  if (score >= 55) return "warn";
  return "crit";
}

export function scoreWord(score: number | null | undefined): string {
  const t = scoreTone(score);
  return t === "good" ? "Healthy" : t === "warn" ? "Needs attention" : t === "crit" ? "At risk" : "Not available";
}

export const toneText = { good: "text-good", warn: "text-warn", crit: "text-crit", none: "text-muted" } as const;
export const toneBg = { good: "bg-good-soft", warn: "bg-warn-soft", crit: "bg-crit-soft", none: "bg-surface-2" } as const;
export const toneStroke = { good: "var(--wr-good)", warn: "var(--wr-warn)", crit: "var(--wr-crit)", none: "var(--wr-line)" } as const;

export function fmtDate(ts: number): string {
  return new Date(ts * 1000).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });
}

export function timeAgo(ts: number): string {
  const s = Math.max(0, Date.now() / 1000 - ts);
  if (s < 60) return "just now";
  if (s < 3600) return `${Math.floor(s / 60)} min ago`;
  if (s < 86400) return `${Math.floor(s / 3600)} h ago`;
  return `${Math.floor(s / 86400)} days ago`;
}

export function na(v: unknown, suffix = ""): string {
  if (v === null || v === undefined || v === "") return "Not available";
  if (typeof v === "boolean") return v ? "Yes" : "No";
  return `${v}${suffix}`;
}
