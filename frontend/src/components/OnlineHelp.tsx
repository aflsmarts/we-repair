import { BookOpen, ExternalLink, Search, Sparkles, WifiOff } from "lucide-react";
import { useEffect, useState } from "react";
import { api } from "../lib/api";
import { useApp } from "../lib/store";
import type { Issue, SearchResult } from "../lib/types";
import { Modal } from "./Modal";
import { Button, ErrorState, Pill, Spinner } from "./ui";

interface Summary { url: string; title: string; excerpt: string; summary: string | null; summary_provider?: string; summary_error?: string; cached: boolean }

function ArticleSummary({ url }: { url: string }) {
  const { settings } = useApp();
  const [data, setData] = useState<Summary | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const aiReady = settings?.ai_provider === "ollama" || settings?.gemini_key_set;
  const load = async (useAi: boolean) => {
    setLoading(true); setErr(null);
    try { setData(await api.post<Summary>("/api/search/summarize", { url, use_ai: useAi })); }
    catch (e) { setErr((e as Error).message); }
    finally { setLoading(false); }
  };
  if (!data && !loading && !err) {
    return (
      <div className="flex gap-2 mt-2">
        <Button size="sm" onClick={() => load(false)} icon={<BookOpen className="size-3.5" />}>Show key excerpt</Button>
        {aiReady && <Button size="sm" onClick={() => load(true)} icon={<Sparkles className="size-3.5" />}>Summarize with AI</Button>}
      </div>
    );
  }
  return (
    <div className="mt-3 space-y-3">
      {loading && <Spinner label="Reading the article (respecting the site's robots.txt)…" />}
      {err && <ErrorState message={err} />}
      {data?.summary && (
        <div className="rounded-xl border border-accent/30 bg-accent-soft/40 p-3">
          <Pill tone="accent"><Sparkles className="size-3" />AI-generated summary · {data.summary_provider}</Pill>
          <div className="text-sm mt-2 whitespace-pre-wrap leading-relaxed">{data.summary}</div>
        </div>
      )}
      {data?.summary_error && <div className="text-xs text-warn">AI summary unavailable: {data.summary_error}</div>}
      {data && (
        <div className="rounded-xl bg-surface-2 p-3">
          <Pill tone="good">From the source{data.cached ? " · cached" : ""}</Pill>
          <div className="text-sm mt-2 whitespace-pre-wrap leading-relaxed text-ink/85">{data.excerpt || "No readable text found."}</div>
        </div>
      )}
    </div>
  );
}

export function OnlineHelp({ issue, onClose }: { issue: Issue | null; onClose: () => void }) {
  const { settings } = useApp();
  const [results, setResults] = useState<SearchResult[] | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [open, setOpen] = useState<string | null>(null);
  useEffect(() => {
    if (!issue) return;
    setResults(null); setErr(null); setOpen(null);
    api.post<{ results: SearchResult[] }>("/api/search", { query: issue.search_query, issue_id: issue.id })
      .then((r) => setResults(r.results)).catch((e) => setErr(e.message));
  }, [issue]);
  const offline = settings && !settings.online_features;
  return (
    <Modal open={!!issue} onClose={onClose} title="Find solutions online" wide footer={<Button onClick={onClose}>Close</Button>}>
      {issue && <div className="text-sm text-muted mb-4">Searching for: <span className="text-ink">“{issue.search_query}”</span></div>}
      {offline && <div className="rounded-xl bg-surface-2 p-3 text-sm flex gap-2 mb-4"><WifiOff className="size-4 mt-0.5" />Online features are off. Links still open in your browser, but We Repair won't download or summarise articles.</div>}
      {err && <ErrorState message={err} />}
      {!results && !err && <Spinner label="Finding reputable sources…" />}
      {results && (
        <ul className="space-y-2">
          {results.map((r) => (
            <li key={r.url} className="rounded-xl border border-line p-3">
              <div className="flex items-start gap-3">
                <div className={`size-8 rounded-lg grid place-items-center shrink-0 ${r.kind === "article" ? "bg-good-soft text-good" : "bg-surface-2 text-muted"}`}>
                  {r.kind === "article" ? <BookOpen className="size-4" /> : <Search className="size-4" />}
                </div>
                <div className="flex-1 min-w-0">
                  <a href={r.url} target="_blank" rel="noreferrer noopener" className="font-medium text-sm hover:underline inline-flex items-center gap-1">
                    {r.title}<ExternalLink className="size-3.5 text-muted" />
                  </a>
                  <div className="text-xs text-muted mt-0.5">{r.source} · {r.kind === "article" ? "Curated article" : "Opens a search in your browser"}</div>
                  {r.snippet && <div className="text-[13px] text-muted mt-1">{r.snippet}</div>}
                  {r.kind === "article" && !offline && (open === r.url ? <ArticleSummary url={r.url} /> :
                    <button className="text-[13px] text-accent mt-1 hover:underline" onClick={() => setOpen(r.url)}>Read it here</button>)}
                </div>
              </div>
            </li>
          ))}
        </ul>
      )}
    </Modal>
  );
}
