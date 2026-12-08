import { useState, type FormEvent } from "react";
import { CodeBlock } from "../../components/CodeBlock";
import { api, type IngestKey, type NewIngestKey } from "../../lib/api";
import { formatRelative } from "../../lib/format";
import { useApi } from "../../lib/useApi";
import { Empty } from "./widgets";

// StackSense keys: what the SDK sends events with. Not the provider keys below them.
export function IngestKeys() {
  const keys = useApi<IngestKey[]>("/api/ingest-keys");
  const [name, setName] = useState("");
  const [created, setCreated] = useState<NewIngestKey | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const run = async (action: () => Promise<unknown>) => {
    setBusy(true);
    setError(null);
    try {
      await action();
      await keys.reload();
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  };

  const create = (event: FormEvent) => {
    event.preventDefault();
    run(async () => {
      setCreated(await api<NewIngestKey>("/api/ingest-keys", { method: "POST", body: JSON.stringify({ name }) }));
      setName("");
    });
  };

  const revoke = (key: IngestKey) => {
    if (window.confirm(`Revoke "${key.name}"? Apps sending with it will stop reporting right away.`)) {
      run(() => api(`/api/ingest-keys/${key.id}`, { method: "DELETE" }));
    }
  };

  const setup = [
    "pip install stacksense",
    `export STACKSENSE_API_KEY=${created?.key ?? "ss_live_…"}`,
    `export STACKSENSE_API_URL=${window.location.origin}/v1`,
  ].join("\n");

  return (
    <>
      <div className="card panel" style={{ marginBottom: 16 }}>
        <div className="panel-head">
          <h3>StackSense keys</h3>
          <span className="hint">The SDK sends events to your account with one of these.</span>
        </div>

        <form className="form-row form-row-name" onSubmit={create}>
          <label className="field">Name
            <input className="input" placeholder="production" value={name} onChange={(event) => setName(event.target.value)} />
          </label>
          <button className="btn btn-primary" disabled={busy}>Create key</button>
        </form>

        {created && (
          <div className="new-key">
            <div className="alert alert-warn">Copy this key now. It won't be shown again.</div>
            <CodeBlock plain title={created.name} code={created.key} />
            <button className="btn btn-sm" onClick={() => setCreated(null)}>Done</button>
          </div>
        )}

        {error && <div className="alert alert-bad" style={{ marginTop: 16 }}>{error}</div>}
        {keys.error && <div className="alert alert-bad" style={{ marginTop: 16 }}>{keys.error}</div>}

        {keys.data?.length ? (
          <table className="data" style={{ marginTop: 16 }}>
            <thead><tr><th>Name</th><th>Key</th><th>Created</th><th>Last used</th><th /></tr></thead>
            <tbody>
              {keys.data.map((key) => (
                <tr key={key.id}>
                  <td>{key.name}</td>
                  <td className="mono">{key.prefix}…</td>
                  <td className="faint">{formatRelative(key.created_at)}</td>
                  <td className="faint">{formatRelative(key.last_used_at)}</td>
                  <td className="num">
                    <button className="btn btn-sm btn-danger" onClick={() => revoke(key)} disabled={busy}>Revoke</button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        ) : (
          !keys.loading && !created && <Empty title="No StackSense keys">Create one to send events from your app.</Empty>
        )}
      </div>

      <div className="card panel setup-steps" style={{ marginBottom: 32 }}>
        <div className="panel-head"><h3>Send events from your app</h3></div>
        <CodeBlock plain title="Terminal" code={setup} />
        <CodeBlock
          title="app.py"
          code={["import openai", "from stacksense import StackSense", "", "ss = StackSense()", "client = ss.monitor(openai.OpenAI())"].join("\n")}
        />
      </div>
    </>
  );
}
