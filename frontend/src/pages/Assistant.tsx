import { Bot, Eye, Send, Settings as SettingsIcon, ShieldCheck, Sparkles, User } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { Modal } from "../components/Modal";
import { Button, Card, EmptyState, ErrorState, PageHeader, Pill, Spinner, Toggle } from "../components/ui";
import { api } from "../lib/api";
import { useApp } from "../lib/store";
import type { SensitiveItem } from "../lib/types";

interface Msg { role: "user" | "assistant"; content: string; provider?: string }
interface ProviderStatus { label: string; local: boolean; configured: boolean; detail: string; model: string }
interface AiStatus { active: "gemini" | "ollama"; providers: Record<"gemini" | "ollama", ProviderStatus>; online_features: boolean }
interface ContextPreview { scan_id: number; raw: string; items: SensitiveItem[]; redacted: string }

/** Shows exactly what will be sent and lets the user choose what to redact. */
function SendPreview({ preview, open, onCancel, onApprove, providerLabel, local }: {
  preview: ContextPreview; open: boolean; onCancel: () => void; onApprove: (text: string, items: SensitiveItem[]) => void; providerLabel: string; local: boolean;
}) {
  const [items, setItems] = useState(preview.items);
  const [text, setText] = useState(preview.redacted);
  useEffect(() => { setItems(preview.items); setText(preview.redacted); }, [preview]);
  useEffect(() => {
    api.post<{ text: string }>("/api/ai/redact", { text: preview.raw, items }).then((r) => setText(r.text)).catch(() => undefined);
  }, [items, preview.raw]);
  return (
    <Modal open={open} onClose={onCancel} title="Review what will be sent" wide
      footer={<><Button variant="ghost" onClick={onCancel}>Cancel</Button><Button variant="primary" icon={<Send className="size-4" />} onClick={() => onApprove(text, items)}>Send to {providerLabel}</Button></>}>
      <p className="text-sm text-muted mb-4">
        {local ? "This goes to the AI model running on this PC; nothing leaves your computer." : `This summary of your scan will be sent to ${providerLabel} together with your messages. Choose what to hide.`}
      </p>
      {items.length > 0 && (
        <div className="rounded-xl border border-line divide-y divide-line mb-4">
          {items.map((it, i) => (
            <div key={it.value} className="px-4">
              <Toggle id={`red-${i}`} checked={it.redact} label={`Hide ${it.source}`}
                description={it.redact ? `Sent as ${it.placeholder}` : `Sent as "${it.value}"`}
                onChange={(v) => setItems(items.map((x, j) => (j === i ? { ...x, redact: v } : x)))} />
            </div>
          ))}
        </div>
      )}
      <div className="text-xs font-semibold uppercase tracking-wide text-muted mb-2">Exact text that will be sent</div>
      <pre className="rounded-xl bg-surface-2 p-4 text-[12px] leading-relaxed whitespace-pre-wrap max-h-72 overflow-auto">{text}</pre>
    </Modal>
  );
}

export function AssistantPage() {
  const { latest, toast } = useApp();
  const [params] = useSearchParams();
  const issueId = params.get("issue");
  const issue = latest?.issues.find((i) => i.id === issueId) ?? null;
  const [status, setStatus] = useState<AiStatus | null>(null);
  const [provider, setProvider] = useState<"gemini" | "ollama">("gemini");
  const [msgs, setMsgs] = useState<Msg[]>([]);
  const [input, setInput] = useState("");
  const [sending, setSending] = useState(false);
  const [includeScan, setIncludeScan] = useState(true);
  const [preview, setPreview] = useState<ContextPreview | null>(null);
  const [approved, setApproved] = useState<string | null>(null);
  const [showPreview, setShowPreview] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const pending = useRef<string | null>(null);
  const endRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    api.get<AiStatus>("/api/ai/status").then((s) => { setStatus(s); setProvider(s.active); }).catch((e) => setErr(e.message));
  }, []);
  useEffect(() => { if (issue && !input && msgs.length === 0) setInput(`Explain "${issue.title}" and how I can fix it safely.`); }, [issue]); // eslint-disable-line
  useEffect(() => { endRef.current?.scrollIntoView({ behavior: "smooth" }); }, [msgs, sending]);
  useEffect(() => { setApproved(null); setPreview(null); }, [provider, issueId, latest?.id]);

  const p = status?.providers[provider];
  const send = async (context: string | null, text: string) => {
    const next: Msg[] = [...msgs, { role: "user", content: text }];
    setMsgs(next); setInput(""); setSending(true); setErr(null);
    try {
      const r = await api.post<{ reply: string; label: string }>("/api/ai/chat", {
        provider, context: context ?? "", messages: next.map(({ role, content }) => ({ role, content })),
      });
      setMsgs([...next, { role: "assistant", content: r.reply, provider: r.label }]);
    } catch (e) {
      setErr((e as Error).message);
    } finally { setSending(false); }
  };

  const submit = async () => {
    const text = input.trim();
    if (!text || sending) return;
    if (includeScan && latest && approved === null) {
      pending.current = text;
      try {
        const pv = await api.post<ContextPreview>("/api/ai/context", { scan_id: latest.id, issue_id: issueId });
        setPreview(pv); setShowPreview(true);
      } catch (e) { toast((e as Error).message, "crit"); }
      return;
    }
    send(includeScan ? approved : null, text);
  };

  if (err && !status) return <ErrorState message={err} />;
  if (!status) return <Spinner />;
  const ready = !!p?.configured;
  return (
    <>
      <PageHeader title="AI Assistant" subtitle="Ask about your scan results in plain language."
        actions={<>
          <label className="text-sm text-muted" htmlFor="provider">Provider</label>
          <select id="provider" value={provider} onChange={(e) => setProvider(e.target.value as "gemini" | "ollama")} className="h-9 px-3 rounded-xl border border-line bg-surface text-sm">
            <option value="gemini">Google Gemini</option><option value="ollama">Ollama (local)</option>
          </select>
        </>} />
      {!ready ? (
        <Card><EmptyState icon={<Bot className="size-7" />} title={`${p?.label} is not set up`} body={p?.detail ?? ""}
          action={<Link to="/settings"><Button variant="primary" icon={<SettingsIcon className="size-4" />}>Open Settings</Button></Link>} /></Card>
      ) : (
        <Card className="flex flex-col h-[calc(100vh-220px)] min-h-[460px]">
          <div className="flex flex-wrap items-center gap-3 px-5 py-3 border-b border-line text-sm">
            <Pill tone={p.local ? "good" : "accent"}>{p.local ? <ShieldCheck className="size-3.5" /> : <Sparkles className="size-3.5" />}{p.label} · {p.model}</Pill>
            {issue && <Pill>About: {issue.title}</Pill>}
            <div className="ml-auto flex items-center gap-3">
              <label className="flex items-center gap-2 text-[13px] text-muted cursor-pointer">
                <input type="checkbox" checked={includeScan} onChange={(e) => setIncludeScan(e.target.checked)} disabled={!latest} className="size-4 accent-[var(--wr-accent)]" />
                Include scan summary
              </label>
              {approved !== null && preview && <Button size="sm" variant="ghost" icon={<Eye className="size-3.5" />} onClick={() => setShowPreview(true)}>What was sent</Button>}
            </div>
          </div>
          <div className="flex-1 overflow-y-auto px-5 py-5 space-y-5" aria-live="polite">
            {msgs.length === 0 && (
              <div className="text-center text-muted text-sm py-10">
                <Bot className="size-10 mx-auto mb-3 text-accent" />
                Try: “Why is my PC slow?”, “Is my disk failing?”, or “What should I fix first?”
                {!p.local && <div className="text-xs mt-2">Before anything is sent you will see exactly what is shared.</div>}
              </div>
            )}
            {msgs.map((m, i) => (
              <div key={i} className={`flex gap-3 ${m.role === "user" ? "justify-end" : ""}`}>
                {m.role === "assistant" && <div className="size-8 rounded-xl bg-accent-soft text-accent grid place-items-center shrink-0"><Bot className="size-4" /></div>}
                <div className={`max-w-[75%] rounded-2xl px-4 py-3 text-[14.5px] leading-relaxed whitespace-pre-wrap ${m.role === "user" ? "bg-accent text-white" : "bg-surface-2"}`}>
                  {m.content}
                  {m.role === "assistant" && <div className="mt-2 text-[11px] text-muted flex items-center gap-1"><Sparkles className="size-3" />AI-generated · {m.provider}. Check important steps before applying them.</div>}
                </div>
                {m.role === "user" && <div className="size-8 rounded-xl bg-surface-2 grid place-items-center shrink-0"><User className="size-4" /></div>}
              </div>
            ))}
            {sending && <Spinner label="Thinking…" />}
            {err && <ErrorState message={err} />}
            <div ref={endRef} />
          </div>
          <form className="p-4 border-t border-line flex gap-2" onSubmit={(e) => { e.preventDefault(); submit(); }}>
            <label htmlFor="chat-input" className="sr-only">Message</label>
            <textarea id="chat-input" value={input} onChange={(e) => setInput(e.target.value)} rows={1}
              onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); submit(); } }}
              placeholder="Ask about your PC…" className="flex-1 resize-none rounded-xl border border-line bg-surface px-4 py-2.5 text-sm placeholder:text-muted" />
            <Button variant="primary" type="submit" loading={sending} disabled={!input.trim()} icon={<Send className="size-4" />}>Send</Button>
          </form>
        </Card>
      )}
      {preview && p && (
        <SendPreview preview={preview} open={showPreview} providerLabel={p.label} local={p.local}
          onCancel={() => { setShowPreview(false); pending.current = null; }}
          onApprove={(text) => {
            setApproved(text); setShowPreview(false);
            if (pending.current) { const t = pending.current; pending.current = null; send(text, t); }
          }} />
      )}
    </>
  );
}
