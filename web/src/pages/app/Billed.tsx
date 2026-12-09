import { useState, type FormEvent } from "react";
import { Bar, BarChart, CartesianGrid, Legend, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { Receipt } from "lucide-react";
import { api, type ProviderConnection, type Reconciliation } from "../../lib/api";
import { formatCost, formatRelative } from "../../lib/format";
import { providerName } from "../../lib/providers";
import { CHART } from "../../lib/theme";
import { useApi } from "../../lib/useApi";
import { Empty, PageHeader, ProviderDot, Stat } from "./widgets";

const KEY_HELP: Record<string, { where: string; href: string; placeholder: string }> = {
  openai: {
    where: "OpenAI → Settings → Organization → Admin keys. Only organization owners can create one.",
    href: "https://platform.openai.com/settings/organization/admin-keys",
    placeholder: "sk-admin-…",
  },
  anthropic: {
    where: "Claude Console → Settings → Admin keys. Only organization admins can create one.",
    href: "https://platform.claude.com/docs/en/manage-claude/admin-api-keys",
    placeholder: "sk-ant-admin01-…",
  },
  openrouter: {
    where: "OpenRouter → Settings → Management keys. A management key can't run models, but it can manage your other keys, so give it an expiry.",
    href: "https://openrouter.ai/settings/management-keys",
    placeholder: "Management key",
  },
};

// A gap under this share of the bill is rounding and timing, not missing traffic.
const GAP_WORTH_FLAGGING = 0.05;

export function Billed() {
  const report = useApi<Reconciliation>("/api/billing/reconcile?days=30");
  const data = report.data;
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [form, setForm] = useState({ provider: "openai", api_key: "", label: "" });

  const run = async (action: () => Promise<unknown>) => {
    setBusy(true);
    setError(null);
    try {
      await action();
      await report.reload();
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  };

  const connect = (event: FormEvent) => {
    event.preventDefault();
    run(async () => {
      await api("/api/connections", { method: "POST", body: JSON.stringify(form) });
      setForm({ provider: form.provider, api_key: "", label: "" });
    });
  };

  const sync = (connection: ProviderConnection) => run(() => api(`/api/connections/${connection.id}/sync`, { method: "POST" }));
  const remove = (connection: ProviderConnection) => {
    if (window.confirm(`Disconnect "${connection.label}"? Its synced bills are deleted too. Revoke the key at ${providerName(connection.provider)} as well.`)) {
      run(() => api(`/api/connections/${connection.id}`, { method: "DELETE" }));
    }
  };

  const connections = data?.connections ?? [];
  const billed = sum(data?.providers.map((p) => p.billed));
  const tracked = sum(data?.providers.map((p) => p.tracked));
  const untracked = sum(data?.providers.map((p) => p.untracked));
  const gaps = (data?.providers ?? []).filter((p) => p.billed > 0 && p.untracked / p.billed >= GAP_WORTH_FLAGGING);
  const chart = (data?.daily ?? []).map((day) => ({ ...day, label: String(Number(day.day.slice(8))) }));
  const help = KEY_HELP[form.provider];

  return (
    <>
      <PageHeader title="Billed spend" subtitle="What your providers charged you, next to what StackSense tracked. Last 30 full days." />
      {(report.error || error) && <div className="alert alert-bad" style={{ marginBottom: 16 }}>{report.error || error}</div>}

      {connections.length > 0 && (
        <>
          <div className="stats">
            <Stat label="Billed" value={formatCost(billed)} sub="from provider cost reports" />
            <Stat label="Tracked" value={formatCost(tracked)} sub="sent by your apps" />
            <Stat label="Not tracked" value={formatCost(untracked)} sub={billed ? `${((untracked / billed) * 100).toFixed(0)}% of the bill` : "nothing billed yet"} />
            <Stat label="Connected" value={connections.length} sub={connections.map((c) => providerName(c.provider)).join(", ")} />
          </div>

          {gaps.map((gap) => (
            <div key={gap.provider} className="alert alert-warn" style={{ marginBottom: 16 }}>
              {formatCost(gap.untracked)} of {providerName(gap.provider)} spend didn't come through StackSense. Usually that's a service without the SDK,
              or a key used outside your apps (a notebook, a cron job, a teammate's script). The model table below shows where it went.
            </div>
          ))}

          <div className="card panel">
            <div className="panel-head">
              <h3>Billed vs tracked, per day</h3>
              <span className="hint">Providers report a day's cost a few hours late, so today isn't shown yet.</span>
            </div>
            {chart.some((day) => day.billed || day.tracked) ? (
              <ResponsiveContainer width="100%" height={240}>
                <BarChart data={chart} margin={{ top: 4, right: 4, left: 0, bottom: 0 }} barGap={1}>
                  <CartesianGrid stroke={CHART.grid} vertical={false} />
                  <XAxis dataKey="label" tickLine={false} axisLine={false} fontSize={12} stroke={CHART.axis} />
                  <YAxis tickLine={false} axisLine={false} fontSize={12} stroke={CHART.axis} width={56} tickFormatter={(value: number) => formatCost(value)} />
                  <Tooltip
                    formatter={(value, name) => [formatCost(Number(value)), name]}
                    labelFormatter={(_label, payload) => payload?.[0]?.payload?.day ?? ""}
                    contentStyle={{ borderRadius: 8, border: 0, background: "#f5f5f2", boxShadow: "0 0 0 1px rgba(17,18,21,.2)", fontSize: 13 }}
                    cursor={{ fill: "rgba(17,18,21,0.04)" }}
                  />
                  <Legend iconType="square" iconSize={10} wrapperStyle={{ fontSize: 12 }} />
                  <Bar dataKey="billed" name="Billed" fill={CHART.ink} radius={[3, 3, 0, 0]} maxBarSize={14} />
                  <Bar dataKey="tracked" name="Tracked" fill={CHART.blue} radius={[3, 3, 0, 0]} maxBarSize={14} />
                </BarChart>
              </ResponsiveContainer>
            ) : (
              <Empty title="No billed spend in the last 30 days">If you just connected, the provider may not have reported yesterday yet.</Empty>
            )}
          </div>

          <div className="card panel">
            <div className="panel-head"><h3>By model</h3><span className="hint">Dated names like gpt-4o-2024-08-06 are matched to gpt-4o.</span></div>
            {data?.models.length ? (
              <div className="table-wrap"><table className="data">
                <thead><tr><th>Provider</th><th>Model</th><th className="num">Billed</th><th className="num">Tracked</th><th className="num">Not tracked</th></tr></thead>
                <tbody>
                  {data.models.map((row) => (
                    <tr key={`${row.provider}:${row.model}`}>
                      <td><ProviderDot provider={row.provider} /></td>
                      <td className="mono">{row.model || <span className="faint">other charges</span>}</td>
                      <td className="num">{formatCost(row.billed)}</td>
                      <td className="num">{formatCost(row.tracked)}</td>
                      <td className="num">{row.billed > row.tracked ? formatCost(row.billed - row.tracked) : "—"}</td>
                    </tr>
                  ))}
                </tbody>
              </table></div>
            ) : (
              <Empty title="Nothing to compare yet" />
            )}
          </div>
        </>
      )}

      <div className="grid-2">
        <form className="card panel" onSubmit={connect} style={{ display: "grid", gap: 12, alignContent: "start" }}>
          <div className="panel-head" style={{ marginBottom: 0 }}><h3>Connect a provider bill</h3></div>
          <p className="faint" style={{ margin: 0, fontSize: 14 }}>
            StackSense reads your provider's daily cost report, so you see the whole bill, including calls that never went through the SDK. No code changes.
          </p>
          <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 12 }}>
            <label className="field">Provider
              <select className="select" value={form.provider} onChange={(e) => setForm({ ...form, provider: e.target.value })}>
                <option value="openai">OpenAI</option>
                <option value="anthropic">Anthropic</option>
                <option value="openrouter">OpenRouter</option>
              </select>
            </label>
            <label className="field">Name<input className="input" placeholder={providerName(form.provider)} value={form.label} onChange={(e) => setForm({ ...form, label: e.target.value })} /></label>
          </div>
          <label className="field">{form.provider === "openrouter" ? "Management key" : "Admin API key"}
            <input className="input mono" required type="password" autoComplete="off" placeholder={help.placeholder} value={form.api_key} onChange={(e) => setForm({ ...form, api_key: e.target.value })} />
          </label>
          <p className="faint" style={{ margin: 0, fontSize: 13 }}>
            {help.where} <a href={help.href} target="_blank" rel="noreferrer">Where to create it</a>
          </p>
          <button className="btn btn-primary" disabled={busy}>{busy ? "Checking the key…" : "Connect"}</button>
        </form>

        <div className="card panel">
          <div className="panel-head"><h3>What StackSense does with the key</h3></div>
          <ul className="faint" style={{ margin: 0, paddingLeft: 18, fontSize: 14, lineHeight: 1.7 }}>
            <li>Calls one read-only endpoint: the daily cost report. Nothing else.</li>
            <li>Stores the key encrypted and only ever shows its last four characters.</li>
            <li>Checks the key when you connect, so a wrong key is never saved.</li>
            <li>Refreshes the last 31 days once a day, because providers revise recent days.</li>
            <li>Never sees prompts or responses. Cost reports only hold totals per model and day.</li>
          </ul>
          <p className="faint" style={{ fontSize: 13, marginBottom: 0 }}>
            Admin and management keys can do more than read reports at the provider. If that's a concern, create a dedicated key for StackSense and revoke it at the provider whenever you like.
          </p>
        </div>
      </div>

      <div className="card panel">
        <div className="panel-head"><h3>Connections</h3></div>
        {connections.length ? (
          connections.map((connection) => (
            <div key={connection.id} className="budget-row">
              <div>
                <div style={{ fontWeight: 600 }}>{connection.label}</div>
                <div className="faint mono" style={{ fontSize: 12 }}>{providerName(connection.provider)} · {connection.key_hint}</div>
              </div>
              <div className="faint" style={{ fontSize: 13 }}>
                {connection.last_error ? <span className="badge badge-bad" title={connection.last_error}>Sync failed</span> : null}{" "}
                {connection.last_error ?? (connection.last_synced_at ? `Synced ${formatRelative(connection.last_synced_at)}` : "Not synced yet")}
              </div>
              <button className="btn btn-sm" onClick={() => sync(connection)} disabled={busy}>Sync now</button>
              <button className="btn btn-sm btn-danger" onClick={() => remove(connection)} disabled={busy}>Disconnect</button>
            </div>
          ))
        ) : (
          !report.loading && <Empty title="No provider bills connected" icon={Receipt}>Connect OpenAI, Anthropic or OpenRouter to see your real bill next to what StackSense tracked.</Empty>
        )}
      </div>
    </>
  );
}

function sum(values: number[] | undefined) {
  return (values ?? []).reduce((total, value) => total + value, 0);
}
