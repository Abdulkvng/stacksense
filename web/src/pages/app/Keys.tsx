import { useState, type FormEvent } from "react";
import { api, type ApiKey } from "../../lib/api";
import { formatRelative } from "../../lib/format";
import { useApi } from "../../lib/useApi";
import { providerName } from "../../lib/providers";
import { Empty, ProviderDot, PageHeader } from "./widgets";
import { IngestKeys } from "./IngestKeys";

const PROVIDER_OPTIONS = ["openai", "anthropic", "google", "mistral", "cohere", "deepseek", "ai21", "together", "groq", "perplexity", "replicate", "elevenlabs", "pinecone"];

export function Keys() {
  const keys = useApi<ApiKey[]>("/api/user/api-keys");
  const [provider, setProvider] = useState("openai");
  const [label, setLabel] = useState("");
  const [secret, setSecret] = useState("");
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<{ kind: "bad" | "warn"; text: string } | null>(null);

  const run = async (action: () => Promise<unknown>) => {
    setBusy(true);
    setMessage(null);
    try {
      await action();
      await keys.reload();
    } catch (error) {
      setMessage({ kind: "bad", text: (error as Error).message });
    } finally {
      setBusy(false);
    }
  };

  // Saving the same provider and label again rotates the stored key.
  const save = (event: FormEvent) => {
    event.preventDefault();
    run(async () => {
      await api("/api/user/api-keys", { method: "POST", body: JSON.stringify({ provider, label, api_key: secret }) });
      setSecret("");
      setLabel("");
    });
  };

  const rotate = (key: ApiKey) => {
    const value = window.prompt(`New ${key.provider} key for "${key.label}"`);
    if (value) run(() => api(`/api/user/api-keys/${key.id}`, { method: "PUT", body: JSON.stringify({ api_key: value }) }));
  };

  const remove = (key: ApiKey) => {
    if (window.confirm(`Delete "${key.label}"? Anything using it from StackSense will stop working.`)) {
      run(() => api(`/api/user/api-keys/${key.id}`, { method: "DELETE" }));
    }
  };

  return (
    <>
      <PageHeader title="API keys" subtitle="StackSense keys send events to your account. Provider keys are encrypted at rest." />

      <IngestKeys />

      <div className="panel-head"><h3>Provider keys</h3><span className="hint">Only the last few characters are ever shown.</span></div>

      <form className="card panel form-row" onSubmit={save} style={{ marginBottom: 16 }}>
        <label className="field">Provider
          <select className="select" value={provider} onChange={(event) => setProvider(event.target.value)}>
            {PROVIDER_OPTIONS.map((name) => <option key={name} value={name}>{providerName(name)}</option>)}
          </select>
        </label>
        <label className="field">Label
          <input className="input" placeholder="production" value={label} onChange={(event) => setLabel(event.target.value)} />
        </label>
        <label className="field">Key
          <input className="input mono" type="password" autoComplete="off" placeholder="sk-…" value={secret} onChange={(event) => setSecret(event.target.value)} required />
        </label>
        <button className="btn btn-primary" disabled={busy || !secret}>Save key</button>
      </form>

      {message && <div className={`alert alert-${message.kind}`} style={{ marginBottom: 16 }}>{message.text}</div>}
      {keys.error && <div className="alert alert-bad" style={{ marginBottom: 16 }}>{keys.error}</div>}

      <div className="card panel">
        {keys.data?.length ? (
          <table className="data">
            <thead><tr><th>Provider</th><th>Label</th><th>Key</th><th>Updated</th><th /></tr></thead>
            <tbody>
              {keys.data.map((key) => (
                <tr key={key.id}>
                  <td><ProviderDot provider={key.provider} /></td>
                  <td>{key.label}</td>
                  <td className="mono">{key.key_hint}</td>
                  <td className="faint">{formatRelative(key.updated_at ?? key.created_at)}</td>
                  <td className="num">
                    <button className="btn btn-sm" onClick={() => rotate(key)} disabled={busy}>Rotate</button>{" "}
                    <button className="btn btn-sm btn-danger" onClick={() => remove(key)} disabled={busy}>Delete</button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        ) : (
          !keys.loading && <Empty title="No keys saved">Add a provider key above to keep it with your StackSense account.</Empty>
        )}
      </div>
    </>
  );
}
