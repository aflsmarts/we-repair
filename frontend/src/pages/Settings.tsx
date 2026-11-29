import { CheckCircle2, KeyRound, Trash2 } from "lucide-react";
import { useEffect, useState, type ReactNode } from "react";
import { Button, Card, PageHeader, Pill, Spinner, Toggle } from "../components/ui";
import { api } from "../lib/api";
import { useApp } from "../lib/store";

function Section({ title, description, children }: { title: string; description?: string; children: ReactNode }) {
  return (
    <Card className="p-6">
      <h2 className="font-semibold">{title}</h2>
      {description && <p className="text-sm text-muted mt-1 mb-2">{description}</p>}
      <div className="divide-y divide-line">{children}</div>
    </Card>
  );
}

function Field({ label, id, children, hint }: { label: string; id: string; children: ReactNode; hint?: string }) {
  return (
    <div className="py-3 grid gap-1.5 md:grid-cols-[220px_1fr] md:items-center">
      <label htmlFor={id} className="text-sm font-medium">{label}</label>
      <div>{children}{hint && <div className="text-xs text-muted mt-1">{hint}</div>}</div>
    </div>
  );
}

const input = "h-10 w-full max-w-md rounded-xl border border-line bg-surface px-3 text-sm";
const REDACT_LABELS: Record<string, string> = { hostname: "Computer name", username: "User name", serial: "Serial numbers", mac: "MAC addresses", ip: "IP addresses", ssid: "Wi-Fi network name" };

export function SettingsPage() {
  const { settings, saveSettings, reloadSettings, system, toast, refreshLatest } = useApp();
  const [key, setKey] = useState("");
  const [saving, setSaving] = useState(false);
  const [model, setModel] = useState("");
  const [ollamaUrl, setOllamaUrl] = useState("");
  const [ollamaModel, setOllamaModel] = useState("");
  const [ollama, setOllama] = useState<{ configured: boolean; detail: string; models?: string[] } | null>(null);
  useEffect(() => { if (settings) { setModel(settings.gemini_model); setOllamaUrl(settings.ollama_url); setOllamaModel(settings.ollama_model); } }, [settings]);
  if (!settings) return <Spinner />;

  const saveKey = async () => {
    setSaving(true);
    try { await api.put("/api/secrets/gemini", { value: key }); setKey(""); await reloadSettings(); toast("API key saved in the system keyring", "good"); }
    catch (e) { toast((e as Error).message, "crit"); }
    finally { setSaving(false); }
  };
  const testOllama = async () => {
    await saveSettings({ ollama_url: ollamaUrl, ollama_model: ollamaModel });
    const s = await api.get<{ providers: { ollama: { configured: boolean; detail: string; models?: string[] } } }>("/api/ai/status");
    setOllama(s.providers.ollama);
  };
  const clearHistory = async () => {
    if (!window.confirm("Delete all saved scans? The action log is kept.")) return;
    await api.del("/api/scans"); await refreshLatest(); toast("Scan history deleted", "good");
  };

  return (
    <>
      <PageHeader title="Settings" subtitle="Everything is stored on this PC. API keys go to the Windows Credential Manager." />
      <div className="space-y-5 max-w-4xl">
        <Section title="Appearance">
          <Field label="Theme" id="theme">
            <select id="theme" className={input} value={settings.theme} onChange={(e) => saveSettings({ theme: e.target.value as "system" })}>
              <option value="system">Match Windows</option><option value="light">Light</option><option value="dark">Dark</option>
            </select>
          </Field>
        </Section>

        <Section title="Scanning & fixes">
          <Toggle id="s-bench" checked={settings.include_benchmarks} onChange={(v) => saveSettings({ include_benchmarks: v })} label="Run quick benchmarks during scans" description="Short CPU, memory and disk speed tests for trend tracking." />
          <Toggle id="s-speed" checked={settings.include_speedtest} onChange={(v) => saveSettings({ include_speedtest: v })} label="Include an internet speed test" description="Uses roughly 50–100 MB of data per scan." />
          <Toggle id="s-dry" checked={settings.dry_run_default} onChange={(v) => saveSettings({ dry_run_default: v })} label="Dry run by default" description="Fix dialogs start in simulation mode, so nothing changes until you switch it off." />
        </Section>

        <Section title="AI assistant" description="Bring your own Gemini API key, or run a model locally with Ollama so nothing leaves your PC.">
          <Field label="Default provider" id="prov">
            <select id="prov" className={input} value={settings.ai_provider} onChange={(e) => saveSettings({ ai_provider: e.target.value as "gemini" })}>
              <option value="gemini">Google Gemini (cloud)</option><option value="ollama">Ollama (local)</option>
            </select>
          </Field>
          <Field label="Gemini API key" id="gkey" hint={system?.keyring === false ? "No secure keyring is available on this system, so keys cannot be saved." : "Get a key at aistudio.google.com. It is stored in the system keyring, never in a file."}>
            {settings.gemini_key_set ? (
              <div className="flex items-center gap-3">
                <Pill tone="good"><CheckCircle2 className="size-3.5" />Key saved</Pill>
                <Button size="sm" variant="ghost" icon={<Trash2 className="size-3.5" />} onClick={async () => { await api.del("/api/secrets/gemini"); await reloadSettings(); toast("API key removed", "info"); }}>Remove</Button>
              </div>
            ) : (
              <div className="flex gap-2 max-w-md">
                <input id="gkey" type="password" autoComplete="off" value={key} onChange={(e) => setKey(e.target.value)} placeholder="Paste your API key" className={input} />
                <Button variant="primary" icon={<KeyRound className="size-4" />} onClick={saveKey} loading={saving} disabled={!key.trim() || system?.keyring === false}>Save</Button>
              </div>
            )}
          </Field>
          <Field label="Gemini model" id="gmodel" hint="“gemini-flash-latest” always points to Google's current Flash model.">
            <input id="gmodel" className={input} value={model} onChange={(e) => setModel(e.target.value)} onBlur={() => model && model !== settings.gemini_model && saveSettings({ gemini_model: model })} />
          </Field>
          <Field label="Ollama address" id="ourl"><input id="ourl" className={input} value={ollamaUrl} onChange={(e) => setOllamaUrl(e.target.value)} /></Field>
          <Field label="Ollama model" id="omodel" hint={ollama ? ollama.detail : "For example llama3.2 or qwen2.5. Install with: ollama pull llama3.2"}>
            <div className="flex gap-2 max-w-md">
              <input id="omodel" className={input} value={ollamaModel} onChange={(e) => setOllamaModel(e.target.value)} list="ollama-models" />
              <datalist id="ollama-models">{ollama?.models?.map((m) => <option key={m} value={m} />)}</datalist>
              <Button onClick={testOllama}>Save & test</Button>
            </div>
          </Field>
        </Section>

        <Section title="Privacy" description="We Repair works fully offline. These settings control what may go online.">
          <Toggle id="p-online" checked={settings.online_features} onChange={(v) => saveSettings({ online_features: v })} label="Allow online features"
            description="AI via Gemini and reading support articles. Turn off to keep everything on this PC (Ollama still works)." />
          <div className="py-3">
            <div className="text-sm font-medium">Hide these by default before sending to AI</div>
            <div className="grid sm:grid-cols-2 gap-x-6 mt-1">
              {Object.entries(REDACT_LABELS).map(([k, l]) => (
                <Toggle key={k} id={`r-${k}`} label={l} checked={settings.redact_defaults[k] ?? true}
                  onChange={(v) => saveSettings({ redact_defaults: { ...settings.redact_defaults, [k]: v } })} />
              ))}
            </div>
          </div>
        </Section>

        <Section title="Data">
          <Field label="Data folder" id="dir"><code id="dir" className="text-[13px] text-muted break-all">{system?.data_dir}</code></Field>
          <Field label="Scan history" id="hist"><Button id="hist" variant="ghost" icon={<Trash2 className="size-4" />} onClick={clearHistory}>Delete all scans</Button></Field>
          <Field label="Version" id="ver"><span id="ver" className="text-sm">{system?.version} {system?.elevated ? "(running as administrator)" : "(standard user; Windows asks when a fix needs admin rights)"}</span></Field>
        </Section>
      </div>
    </>
  );
}
