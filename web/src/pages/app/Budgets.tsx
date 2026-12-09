import { useState, type FormEvent } from "react";
import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { api, type Budget, type BudgetAction, type BudgetStatus, type Forecast, type SlackWebhook } from "../../lib/api";
import { formatCost } from "../../lib/format";
import { CHART } from "../../lib/theme";
import { useApi } from "../../lib/useApi";
import { ScopeBar, useScope } from "./AppLayout";
import { Empty, Stat, PageHeader } from "./widgets";

const STATUS: Record<BudgetStatus, { label: string; badge: string; color: string }> = {
  ok: { label: "On track", badge: "badge-good", color: "var(--fg)" },
  warning: { label: "Near limit", badge: "badge-warn", color: "var(--amber)" },
  at_risk: { label: "Will exceed", badge: "badge-warn", color: "var(--amber)" },
  over: { label: "Over budget", badge: "badge-bad", color: "var(--red)" },
};

const ACTIONS: Record<BudgetAction, string> = {
  alert: "Only alert",
  block: "Block calls",
  downgrade: "Switch to a cheaper model",
};

const EMPTY_FORM = { name: "", project_id: "", environment: "", monthly_limit: "", alert_threshold_pct: "80", action: "alert", downgrade_model: "" };

export function Budgets() {
  const scope = useScope();
  const forecast = useApi<Forecast>(scope.scoped("/api/spend/forecast", { timeframe: "" }));
  const data = forecast.data;
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [form, setForm] = useState(EMPTY_FORM);

  const update = (field: keyof typeof form) => (event: { target: { value: string } }) =>
    setForm((prev) => ({ ...prev, [field]: event.target.value }));

  const run = async (action: () => Promise<unknown>) => {
    setBusy(true);
    setError(null);
    try {
      await action();
      await forecast.reload();
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  };

  const create = (event: FormEvent) => {
    event.preventDefault();
    run(async () => {
      await api("/api/budgets", { method: "POST", body: JSON.stringify(form) });
      setForm(EMPTY_FORM);
    });
  };

  const remove = (budget: Budget) => {
    if (window.confirm(`Delete the "${budget.name}" budget?`)) run(() => api(`/api/budgets/${budget.id}`, { method: "DELETE" }));
  };

  const setAction = (budget: Budget, action: BudgetAction, downgrade_model = budget.downgrade_model ?? "") => {
    if (action === "downgrade" && !downgrade_model) {
      const model = window.prompt("Switch to which model once this budget is over its limit? For example gpt-4o-mini.");
      if (!model?.trim()) return;
      downgrade_model = model.trim();
    }
    run(() => api(`/api/budgets/${budget.id}`, { method: "PATCH", body: JSON.stringify({ action, downgrade_model }) }));
  };

  const daysLeft = data ? data.days_in_month - data.days_elapsed : 0;
  const chart = (data?.daily ?? []).map((day) => ({ ...day, label: String(Number(day.date.slice(8))) }));

  return (
    <>
      <PageHeader title="Budgets" subtitle="Month-end projection uses your average daily spend over the last 7 days."><ScopeBar showTimeframe={false} /></PageHeader>
      {(forecast.error || error) && <div className="alert alert-bad" style={{ marginBottom: 16 }}>{forecast.error || error}</div>}

      <div className="stats">
        <Stat label="Spent this month" value={formatCost(data?.month_to_date)} sub={data?.month} />
        <Stat label="Projected month end" value={formatCost(data?.projected)} sub={`${daysLeft} days left`} />
        <Stat label="Daily run rate" value={formatCost(data?.run_rate_per_day)} sub="7-day average" />
        <Stat label="Budgets" value={data?.budgets.length ?? 0} sub={`${data?.budgets.filter((b) => b.status !== "ok").length ?? 0} need attention`} />
      </div>

      <div className="grid-2">
        <div className="card panel">
          <div className="panel-head"><h3>Daily spend this month</h3></div>
          {chart.some((day) => day.cost > 0) ? (
            <ResponsiveContainer width="100%" height={240}>
              <BarChart data={chart} margin={{ top: 4, right: 4, left: 0, bottom: 0 }}>
                <CartesianGrid stroke={CHART.grid} vertical={false} />
                <XAxis dataKey="label" tickLine={false} axisLine={false} fontSize={12} stroke={CHART.axis} />
                <YAxis tickLine={false} axisLine={false} fontSize={12} stroke={CHART.axis} width={56} tickFormatter={(value: number) => formatCost(value)} />
                <Tooltip
                  formatter={(value) => [formatCost(Number(value)), "Spend"]}
                  labelFormatter={(_label, payload) => payload?.[0]?.payload?.date ?? ""}
                  contentStyle={{ borderRadius: 8, border: 0, background: "#f5f5f2", boxShadow: "0 0 0 1px rgba(17,18,21,.2)", fontSize: 13 }}
                  cursor={{ fill: "rgba(255,255,255,0.04)" }}
                />
                <Bar dataKey="cost" fill={CHART.ink} radius={[3, 3, 0, 0]} maxBarSize={28} />
              </BarChart>
            </ResponsiveContainer>
          ) : (
            <Empty title="No spend this month yet" />
          )}
        </div>

        <form className="card panel" onSubmit={create} style={{ display: "grid", gap: 12, alignContent: "start" }}>
          <div className="panel-head" style={{ marginBottom: 0 }}><h3>New budget</h3></div>
          <label className="field">Name<input className="input" required placeholder="Production chat" value={form.name} onChange={update("name")} /></label>
          <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 12 }}>
            <label className="field">Project<input className="input" placeholder="All" value={form.project_id} onChange={update("project_id")} /></label>
            <label className="field">Environment
              <select className="select" value={form.environment} onChange={update("environment")}>
                <option value="">All</option><option>production</option><option>staging</option><option>development</option>
              </select>
            </label>
            <label className="field">Monthly limit ($)<input className="input" required type="number" min="0.01" step="0.01" placeholder="500" value={form.monthly_limit} onChange={update("monthly_limit")} /></label>
            <label className="field">Warn at (%)<input className="input" type="number" min="1" max="100" value={form.alert_threshold_pct} onChange={update("alert_threshold_pct")} /></label>
            <label className="field">Over the limit
              <select className="select" value={form.action} onChange={update("action")}>
                {Object.entries(ACTIONS).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
              </select>
            </label>
            {form.action === "downgrade" && (
              <label className="field">Switch to<input className="input mono" required placeholder="gpt-4o-mini" value={form.downgrade_model} onChange={update("downgrade_model")} /></label>
            )}
          </div>
          <button className="btn btn-primary" disabled={busy}>Create budget</button>
        </form>
      </div>

      <div className="card panel">
        <div className="panel-head">
          <h3>Your budgets</h3>
          <span className="hint">Bands mark 50, 75 and 100% of the limit. Blocking and switching models happen in the SDK, within about a minute.</span>
        </div>
        {data?.budgets.length ? (
          data.budgets.map((budget) => {
            const status = STATUS[budget.status];
            return (
              <div key={budget.id} className="budget-row">
                <div>
                  <div style={{ fontWeight: 600 }}>{budget.name}</div>
                  <div className="faint" style={{ fontSize: 13 }}>
                    {budget.project_id ?? "All projects"} · {budget.environment ?? "all environments"}
                  </div>
                  <select
                    className="select select-sm"
                    style={{ marginTop: 8 }}
                    aria-label={`What happens when ${budget.name} is over its limit`}
                    value={budget.action}
                    disabled={busy}
                    onChange={(event) => setAction(budget, event.target.value as BudgetAction, "")}
                  >
                    {Object.entries(ACTIONS).map(([value, label]) => (
                      <option key={value} value={value}>{value === "downgrade" && budget.downgrade_model ? `Switch to ${budget.downgrade_model}` : label}</option>
                    ))}
                  </select>
                </div>
                <div>
                  <BulletGraph budget={budget} color={status.color} />
                  <div className="faint mono" style={{ fontSize: 12, marginTop: 8 }}>
                    {formatCost(budget.month_to_date)} spent · projected {formatCost(budget.projected)} · limit {formatCost(budget.monthly_limit)}
                  </div>
                </div>
                <span className={`badge ${status.badge}`}>{status.label}</span>
                <button className="btn btn-sm btn-danger" onClick={() => remove(budget)} disabled={busy}>Delete</button>
              </div>
            );
          })
        ) : (
          !forecast.loading && <Empty title="No budgets yet">Create one to see when a project is on track to overspend.</Empty>
        )}
      </div>

      <SlackAlerts />
    </>
  );
}

// Stephen Few's bullet graph: one axis, the actual as a bar, the forecast as a tick,
// the limit as a line, and quiet bands at 50/75/100% of the limit.
function BulletGraph({ budget, color }: { budget: Budget; color: string }) {
  const scale = Math.max(budget.monthly_limit, budget.projected, budget.month_to_date) * 1.08;
  const at = (value: number) => `${Math.min((value / scale) * 100, 100)}%`;
  return (
    <div className="bullet" role="img" aria-label={`${formatCost(budget.month_to_date)} spent of ${formatCost(budget.monthly_limit)}, projected ${formatCost(budget.projected)}`}>
      <span className="band" style={{ width: at(budget.monthly_limit) }} />
      <span className="band" style={{ width: at(budget.monthly_limit * 0.75) }} />
      <span className="band" style={{ width: at(budget.monthly_limit * 0.5) }} />
      <span className="actual" style={{ width: at(budget.month_to_date), background: color }} />
      <span className="forecast" style={{ left: at(budget.projected), background: color }} title={`Projected ${formatCost(budget.projected)}`} />
      <span className="limit" style={{ left: at(budget.monthly_limit) }} title={`Limit ${formatCost(budget.monthly_limit)}`} />
    </div>
  );
}

// One Slack incoming webhook per account. Budgets post once at their warn % and once over the limit each month.
function SlackAlerts() {
  const webhook = useApi<SlackWebhook>("/api/alerts/slack");
  const [url, setUrl] = useState("");
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<{ ok: boolean; text: string } | null>(null);

  const run = async (action: () => Promise<unknown>, done: string) => {
    setBusy(true);
    setMessage(null);
    try {
      await action();
      await webhook.reload();
      setMessage({ ok: true, text: done });
    } catch (err) {
      setMessage({ ok: false, text: (err as Error).message });
    } finally {
      setBusy(false);
    }
  };

  const save = (event: FormEvent) => {
    event.preventDefault();
    run(async () => {
      await api("/api/alerts/slack", { method: "PUT", body: JSON.stringify({ url }) });
      setUrl("");
    }, "Saved. Budget alerts will post to this channel.");
  };

  return (
    <div className="card panel" style={{ marginTop: 16 }}>
      <div className="panel-head">
        <h3>Slack alerts</h3>
        <span className="hint">Each budget posts once when it reaches its warn % and once when it goes over, every month.</span>
      </div>
      {message && <div className={`alert ${message.ok ? "alert-info" : "alert-bad"}`} style={{ marginBottom: 12 }}>{message.text}</div>}
      {webhook.data?.configured ? (
        <div style={{ display: "flex", gap: 12, alignItems: "center", flexWrap: "wrap" }}>
          <span className="mono">{webhook.data.url_hint}</span>
          <button className="btn btn-sm" disabled={busy} onClick={() => run(() => api("/api/alerts/slack/test", { method: "POST" }), "Test message sent. Check the channel.")}>Send test message</button>
          <button className="btn btn-sm btn-danger" disabled={busy} onClick={() => run(() => api("/api/alerts/slack", { method: "DELETE" }), "Removed. Budgets will no longer post to Slack.")}>Remove</button>
        </div>
      ) : (
        !webhook.loading && (
          <form onSubmit={save} style={{ display: "flex", gap: 12, flexWrap: "wrap" }}>
            <input className="input mono" style={{ flex: "1 1 320px" }} required placeholder="https://hooks.slack.com/services/..." value={url} onChange={(event) => setUrl(event.target.value)} />
            <button className="btn btn-primary" disabled={busy}>Save webhook</button>
            <p className="faint" style={{ fontSize: 13, width: "100%", margin: 0 }}>
              In Slack, create an app with Incoming Webhooks turned on, add it to a channel and paste the webhook URL here. StackSense stores it encrypted.
            </p>
          </form>
        )
      )}
    </div>
  );
}
