export type Severity = "critical" | "warning" | "info";
export type CategoryKey = "cpu" | "memory" | "storage" | "gpu" | "network" | "software" | "security" | "power";

export interface Issue {
  id: string;
  rule_id: string;
  title: string;
  category: CategoryKey;
  severity: Severity;
  explanation: string;
  causes: string[];
  steps: string[];
  evidence: Record<string, unknown>;
  fix: { id: string; params: Record<string, unknown> } | null;
  learn_more: { title: string; url: string }[];
  search_query: string;
}

export interface Section {
  name: string;
  label: string;
  status: "ok" | "partial" | "unavailable" | "error";
  data: Record<string, any>;
  error: string | null;
  duration_ms: number;
}

export interface Scan {
  id: number;
  version: string;
  started_at: number;
  finished_at: number;
  platform: string;
  demo: boolean;
  elevated: boolean;
  sections: Record<string, Section>;
  issues: Issue[];
  health: { overall: number; categories: Record<CategoryKey, number | null> };
}

export interface ScanSummary {
  id: number;
  started_at: number;
  health: number;
  demo: boolean;
  categories: Record<CategoryKey, number | null>;
  issue_counts: Record<Severity, number>;
}

export interface ScanStep { name: string; label: string; state: "pending" | "running" | "done"; status: string | null; duration_ms: number | null }
export interface ScanJob {
  job_id: string;
  state: "running" | "done" | "error" | "idle";
  total: number;
  done: number;
  percent: number;
  current: string[];
  steps: ScanStep[];
  scan_id: number | null;
  error: string | null;
  elapsed: number;
}

export interface FixStep { kind: string; description: string; detail: string }
export interface FixPlan {
  fix_id: string;
  title: string;
  summary: string;
  steps: FixStep[];
  requires_admin: boolean;
  restore_point: boolean;
  reversible: boolean;
  reboot_required: boolean;
  risk: "low" | "medium" | "high";
  estimated: string;
  warnings: string[];
  harmless: boolean;
  supported: boolean;
  safe_auto: boolean;
  will_prompt_uac: boolean;
  params: Record<string, unknown>;
}

export interface FixResult {
  ok: boolean;
  message: string;
  dry_run: boolean;
  actions: string[];
  output: string;
  reboot_required: boolean;
  status: string;
  action_id?: number;
}

export interface ActionRecord {
  id: number;
  ts: number;
  fix_id: string;
  title: string;
  issue_id: string | null;
  params: Record<string, unknown>;
  dry_run: boolean;
  ok: boolean;
  status: string;
  message: string;
  actions: string[];
  output: string;
  reversible: boolean;
  undone: boolean;
  can_undo: boolean;
}

export interface Settings {
  theme: "system" | "light" | "dark";
  dry_run_default: boolean;
  include_benchmarks: boolean;
  include_speedtest: boolean;
  online_features: boolean;
  ai_provider: "gemini" | "ollama";
  gemini_model: string;
  ollama_url: string;
  ollama_model: string;
  redact_defaults: Record<string, boolean>;
  gemini_key_set: boolean;
}

export interface SystemInfo { app: string; version: string; platform: string; real_platform: string; demo: boolean; elevated: boolean; data_dir: string; keyring: boolean }

export interface SensitiveItem { kind: string; value: string; placeholder: string; source: string; redact: boolean }

export interface SearchResult { title: string; url: string; source: string; kind: "article" | "search"; snippet: string; origin: "sourced" | "ai" }

export interface MonitorSample {
  ts: number;
  cpu: number;
  per_core: number[];
  ram: number;
  ram_used_gb: number;
  disk_read_mbs: number | null;
  disk_write_mbs: number | null;
  net_down_mbps: number;
  net_up_mbps: number;
  cpu_temp: number | null;
  gpu_temp: number | null;
}

export interface TrendPoint { id: number; ts: number; health: number; categories: Record<string, number | null>; disk_free: Record<string, number>; cpu_temp: number | null; gpu_temp: number | null; disk_temp: number | null }
