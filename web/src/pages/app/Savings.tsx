import { Link } from "react-router-dom";
import type { SavingsReport } from "../../lib/api";
import { formatCost, formatCount } from "../../lib/format";
import { useApi } from "../../lib/useApi";
import { ScopeBar, useScope } from "./AppLayout";
import { Empty, Stat, ProviderDot, PageHeader } from "./widgets";

export function Savings() {
  const scope = useScope();
  const report = useApi<SavingsReport>(scope.scoped("/api/optimizer/savings"));
  const recommendations = report.data?.recommendations ?? [];
  const best = recommendations[0];

  return (
    <>
      <PageHeader title="Savings" subtitle="Cheaper models from the same provider, priced on your real token usage."><ScopeBar /></PageHeader>
      {report.error && <div className="alert alert-bad" style={{ marginBottom: 16 }}>{report.error}</div>}

      <div className="stats">
        <Stat label="Potential savings per month" value={formatCost(report.data?.monthly_savings)} sub={`based on the last ${scope.timeframe}`} />
        <Stat label={`Savings in the last ${scope.timeframe}`} value={formatCost(report.data?.total_savings)} />
        <Stat label="Opportunities" value={recommendations.length} />
        <Stat
          label="Biggest win"
          value={best ? `${best.savings_pct}%` : "—"}
          sub={best ? `${best.model} → ${best.alternative}` : "no swaps found"}
        />
      </div>

      <div className="card panel">
        <div className="panel-head"><h3>Recommended swaps</h3></div>
        {recommendations.length ? (
          <div className="table-wrap">
            <table className="data">
              <thead>
                <tr>
                  <th>Provider</th><th>Switch</th><th className="num">Calls</th><th className="num">Avg in / out</th>
                  <th className="num">Now</th><th className="num">After</th><th className="num">Save</th><th className="num">Per month</th>
                </tr>
              </thead>
              <tbody>
                {recommendations.map((rec) => (
                  <tr key={`${rec.provider}/${rec.model}`}>
                    <td><ProviderDot provider={rec.provider} /></td>
                    <td className="mono">{rec.model} <span className="faint">→</span> {rec.alternative}</td>
                    <td className="num">{formatCount(rec.calls)}</td>
                    <td className="num">{formatCount(rec.avg_input_tokens)} / {formatCount(rec.avg_output_tokens)}</td>
                    <td className="num">{formatCost(rec.current_cost)}</td>
                    <td className="num">{formatCost(rec.alternative_cost)}</td>
                    <td className="num"><span className="badge badge-good badge-plain">−{rec.savings_pct}%</span></td>
                    <td className="num"><span style={{ fontWeight: 500 }}>{formatCost(rec.monthly_savings)}</span></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          !report.loading && (
            <Empty title="No cheaper swaps found">
              Every model in this window is already the cheapest option StackSense knows for its provider, or there are no calls yet.
            </Empty>
          )
        )}
        <p className="faint" style={{ fontSize: 13, marginTop: 16 }}>
          Estimates use list prices for the same input and output tokens. They don't measure answer quality, so try a swap on a
          slice of traffic first. Calls with short outputs are usually the safest place to start. <Link to="/dashboard/requests" style={{ color: "var(--fg)", textDecoration: "underline", textUnderlineOffset: 3 }}>Inspect calls</Link>
        </p>
      </div>
    </>
  );
}
