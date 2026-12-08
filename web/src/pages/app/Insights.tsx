import { useEffect, useState } from "react";
import type { AnomalyReport, Detailed, TagBreakdown } from "../../lib/api";
import { formatCost, formatCount, formatLatency, formatTime } from "../../lib/format";
import { useApi } from "../../lib/useApi";
import { ScopeBar, useScope } from "./AppLayout";
import { AnomalyList, Empty, Stat, ProviderDot, PageHeader } from "./widgets";

export function Insights() {
  const scope = useScope();
  const detailed = useApi<Detailed>(scope.scoped("/api/metrics/detailed"));
  const anomalies = useApi<AnomalyReport>(scope.scoped("/api/metrics/anomalies", { limit: "25" }));
  const data = detailed.data;
  const tokens = data?.token_stats ?? {};
  const models = [...(data?.models ?? [])].sort((a, b) => b.cost - a.cost);
  const totalModelCost = models.reduce((sum, row) => sum + row.cost, 0);

  return (
    <>
      <PageHeader title="Insights"><ScopeBar /></PageHeader>
      {detailed.error && <div className="alert alert-bad" style={{ marginBottom: 16 }}>{detailed.error}</div>}

      <div className="stats">
        <Stat label="Prompt tokens" value={formatCount(tokens.total_prompt_tokens)} sub={`${Math.round(tokens.avg_prompt_tokens ?? 0)} avg per call`} />
        <Stat label="Completion tokens" value={formatCount(tokens.total_completion_tokens)} sub={`${Math.round(tokens.avg_completion_tokens ?? 0)} avg per call`} />
        <Stat label="Models used" value={models.length} />
        <Stat
          label="Anomalies"
          value={(anomalies.data?.critical_count ?? 0) + (anomalies.data?.warning_count ?? 0)}
          sub={`${anomalies.data?.critical_count ?? 0} critical`}
        />
      </div>

      <div className="grid-even">
        <div className="card panel">
          <div className="panel-head"><h3>Cost by model</h3></div>
          {models.length ? (
            <table className="data">
              <thead><tr><th>Model</th><th className="num">Calls</th><th className="num">Tokens</th><th className="num">Cost</th><th className="num">Share</th></tr></thead>
              <tbody>
                {models.map((row) => (
                  <tr key={row.model ?? "unknown"}>
                    <td className="mono">{row.model ?? "unknown"}</td>
                    <td className="num">{formatCount(row.calls)}</td>
                    <td className="num">{formatCount(row.tokens)}</td>
                    <td className="num">{formatCost(row.cost)}</td>
                    <td className="num faint">{totalModelCost ? `${Math.round((row.cost / totalModelCost) * 100)}%` : "—"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          ) : <Empty title="No model data yet" />}
        </div>
        <div className="card panel">
          <div className="panel-head"><h3>Providers</h3></div>
          {data?.providers.length ? (
            <table className="data">
              <thead><tr><th>Provider</th><th className="num">Calls</th><th className="num">Avg latency</th><th className="num">Cost</th></tr></thead>
              <tbody>
                {data.providers.map((row) => (
                  <tr key={row.provider}>
                    <td><ProviderDot provider={row.provider} /></td>
                    <td className="num">{formatCount(row.calls)}</td>
                    <td className="num">{formatLatency(row.avg_latency)}</td>
                    <td className="num">{formatCost(row.cost)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          ) : <Empty title="No provider data yet" />}
        </div>
      </div>

      <TagPanel />

      <div className="grid-even">
        <div className="card panel">
          <div className="panel-head"><h3>Most expensive calls</h3></div>
          {data?.expensive_calls.length ? (
            <table className="data">
              <thead><tr><th>Time</th><th>Model</th><th className="num">Tokens</th><th className="num">Cost</th></tr></thead>
              <tbody>
                {data.expensive_calls.map((call, index) => (
                  <tr key={index}>
                    <td>{formatTime(call.timestamp)}</td>
                    <td className="mono">{call.model}</td>
                    <td className="num">{formatCount(call.tokens)}</td>
                    <td className="num">{formatCost(call.cost)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          ) : <Empty title="No calls yet" />}
        </div>
        <div className="card panel">
          <div className="panel-head">
            <h3>Anomalies</h3>
            {anomalies.data && <span className="faint" style={{ fontSize: 13 }}>{anomalies.data.current_events} calls vs {anomalies.data.baseline_events} before</span>}
          </div>
          {anomalies.error ? <div className="alert alert-bad">{anomalies.error}</div> : <AnomalyList anomalies={anomalies.data?.anomalies ?? []} />}
        </div>
      </div>
    </>
  );
}

function TagPanel() {
  const scope = useScope();
  const [key, setKey] = useState("");
  const [keys, setKeys] = useState<string[]>([]);
  // The first response lists the tag keys; the first key is then used until the user picks one.
  const activeKey = key || keys[0] || "";
  const breakdown = useApi<TagBreakdown>(scope.scoped("/api/metrics/by-tag", { key: activeKey }));
  const responseKeys = breakdown.data?.keys;
  useEffect(() => {
    if (responseKeys) setKeys(responseKeys);
  }, [responseKeys]);
  const groups = breakdown.data?.key ? breakdown.data.groups : [];
  const total = groups.reduce((sum, group) => sum + group.cost, 0);

  return (
    <div className="card panel" style={{ marginBottom: 16 }}>
      <div className="panel-head">
        <h3>Spend by tag</h3>
        {keys.length > 0 && (
          <select className="select" value={activeKey} onChange={(event) => setKey(event.target.value)}>
            {keys.map((name) => <option key={name}>{name}</option>)}
          </select>
        )}
      </div>
      {groups.length ? (
        <table className="data">
          <thead><tr><th>{activeKey}</th><th className="num">Calls</th><th className="num">Tokens</th><th className="num">Errors</th><th className="num">Cost</th><th className="num">Share</th></tr></thead>
          <tbody>
            {groups.map((group) => (
              <tr key={group.value}>
                <td className={group.value === "(untagged)" ? "faint" : "mono"}>{group.value}</td>
                <td className="num">{formatCount(group.calls)}</td>
                <td className="num">{formatCount(group.tokens)}</td>
                <td className="num">{group.errors}</td>
                <td className="num">{formatCost(group.cost)}</td>
                <td className="num faint">{total ? `${Math.round((group.cost / total) * 100)}%` : "—"}</td>
              </tr>
            ))}
          </tbody>
        </table>
      ) : (
        !breakdown.loading && (
          <Empty title="No tagged calls yet">
            <span>Wrap calls in <code>with stacksense.tags(feature="search"):</code> to see spend per feature, route or customer.</span>
          </Empty>
        )
      )}
      {breakdown.data?.truncated && <p className="faint" style={{ fontSize: 13, marginTop: 12 }}>Showing the most recent 50,000 calls in this window.</p>}
    </div>
  );
}
