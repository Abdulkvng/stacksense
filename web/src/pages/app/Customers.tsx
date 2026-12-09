import { useState } from "react";
import { Users } from "lucide-react";
import { CodeBlock } from "../../components/CodeBlock";
import { api, type Attribution, type CustomerCost } from "../../lib/api";
import { formatCost, formatCount } from "../../lib/format";
import { useApi } from "../../lib/useApi";
import { ScopeBar, useScope } from "./AppLayout";
import { Change, Empty, PageHeader, Stat } from "./widgets";

const UNTAGGED = "(untagged)";
// Below this, the per-customer numbers leave out too much spend to trust.
const GOOD_COVERAGE = 0.8;

export function Customers() {
  const scope = useScope();
  const [key, setKey] = useState("customer");
  const report = useApi<Attribution>(scope.scoped("/api/attribution", { key, timeframe: "" }));
  const data = report.data;
  const [error, setError] = useState<string | null>(null);

  const saveRevenue = async (row: CustomerCost, input: string) => {
    const next = input.trim() === "" ? null : Number(input);
    if (next === row.revenue || (next !== null && Number.isNaN(next))) return;
    setError(null);
    try {
      await api("/api/attribution/revenue", { method: "PUT", body: JSON.stringify({ key, value: row.value, monthly_revenue: next ?? "" }) });
      await report.reload();
    } catch (err) {
      setError((err as Error).message);
    }
  };

  const tagged = (data?.customers ?? []).filter((row) => row.value !== UNTAGGED);
  const untagged = data?.customers.find((row) => row.value === UNTAGGED);
  const projected = (data?.customers ?? []).reduce((sum, row) => sum + row.projected, 0);
  const keys = Array.from(new Set([key, ...(data?.keys ?? [])]));
  const csv = scope.scoped("/api/attribution.csv", { key, timeframe: "" });

  return (
    <>
      <PageHeader title="Cost by customer" subtitle={`AI spend per ${key} this month, and what's left of their revenue after it.`}>
        <div className="toolbar">
          <select className="select" value={key} onChange={(e) => setKey(e.target.value)} aria-label="Group by tag">
            {keys.map((k) => <option key={k} value={k}>{k}</option>)}
          </select>
          <ScopeBar showTimeframe={false} />
          <a className="btn btn-sm" href={csv}>Export CSV</a>
        </div>
      </PageHeader>
      {(report.error || error) && <div className="alert alert-bad" style={{ marginBottom: 16 }}>{report.error || error}</div>}

      {data && !tagged.length ? (
        <div className="card panel">
          <Empty title={`No calls tagged with "${key}" this month`} icon={Users}>
            Wrap the work you do for each customer in a tag block. Every call inside it is counted against that customer.
          </Empty>
          <CodeBlock title="Python" code={`import stacksense\n\nwith stacksense.tags(customer=account.id):\n    reply = client.chat.completions.create(...)`} />
        </div>
      ) : (
        <>
          <div className="stats">
            <Stat label="Spent this month" value={formatCost(data?.total)} sub={data ? `${data.month} · day ${Math.ceil(data.days_elapsed)} of ${data.days_in_month}` : undefined} />
            <Stat label="Projected month end" value={formatCost(projected)} sub="at this month's pace" />
            <Stat label={`${capitalize(key)}s`} value={tagged.length} sub={tagged[0] ? `top: ${tagged[0].value}` : undefined} />
            <Stat label="Tagged" value={`${Math.round((data?.tagged_share ?? 0) * 100)}%`} sub={`of spend has a ${key} tag`} />
          </div>

          {data && untagged && data.tagged_share < GOOD_COVERAGE && (
            <div className="alert alert-warn" style={{ marginBottom: 16 }}>
              <span>
                {formatCost(untagged.cost)} this month has no {key} tag, so the numbers below miss it. Look for calls made outside
                a <code>stacksense.tags({key}=…)</code> block: background jobs and retries are the usual ones.
              </span>
            </div>
          )}
          {data?.truncated && <div className="alert alert-warn" style={{ marginBottom: 16 }}>This month has more calls than one report reads, so the oldest are left out. Narrow it with a project or environment.</div>}

          <div className="card panel">
            <div className="panel-head">
              <h3>This month</h3>
              <span className="hint">Enter what a {key} pays you per month to see the margin left after AI cost.</span>
            </div>
            <div className="table-wrap">
              <table className="data">
                <thead>
                  <tr>
                    <th>{capitalize(key)}</th><th className="num">So far</th><th className="num">Projected</th><th>vs last month</th>
                    <th className="num">Calls</th><th className="num">Per call</th><th className="num">Revenue / mo</th><th className="num">Margin</th>
                  </tr>
                </thead>
                <tbody>
                  {[...tagged, ...(untagged ? [untagged] : [])].map((row) => (
                    <tr key={row.value}>
                      <td className={row.value === UNTAGGED ? "faint" : "mono"}>{row.value}</td>
                      <td className="num">{formatCost(row.cost)}</td>
                      <td className="num">{formatCost(row.projected)}</td>
                      <td>{row.last_month ? <Change now={row.projected} before={row.last_month} /> : <span className="faint">new</span>}</td>
                      <td className="num">{formatCount(row.calls)}</td>
                      <td className="num">{formatCost(row.cost_per_call)}</td>
                      <td className="num">
                        {row.value === UNTAGGED ? "—" : (
                          <input
                            className="input num"
                            style={{ width: 96, height: 30 }}
                            type="number"
                            min="0"
                            step="1"
                            placeholder="$"
                            defaultValue={row.revenue ?? ""}
                            onBlur={(e) => saveRevenue(row, e.target.value)}
                            onKeyDown={(e) => e.key === "Enter" && (e.target as HTMLInputElement).blur()}
                            aria-label={`Monthly revenue from ${row.value}`}
                          />
                        )}
                      </td>
                      <td className="num"><Margin value={row.margin} /></td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        </>
      )}
    </>
  );
}

// Margin after projected AI cost. Under 50% is worth a look; below zero the customer costs more than they pay.
function Margin({ value }: { value: number | null }) {
  if (value === null) return <span className="faint">—</span>;
  const tone = value < 0 ? "badge-bad" : value < 0.5 ? "badge-warn" : "badge-good";
  return <span className={`badge ${tone}`}>{(value * 100).toFixed(0)}%</span>;
}

function capitalize(text: string) {
  return text.charAt(0).toUpperCase() + text.slice(1);
}
