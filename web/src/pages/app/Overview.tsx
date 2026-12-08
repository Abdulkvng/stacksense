import { useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { Area, AreaChart, CartesianGrid, ReferenceDot, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import type { Budget, DetailedMetrics, Forecast, LiveStats, SavingsReport, StackEvent, TagBreakdown, UsagePoint } from "../../lib/api";
import { formatCost, formatCount, formatLatency, formatPercent, parseServerTime } from "../../lib/format";
import { providerName } from "../../lib/providers";
import { CHART } from "../../lib/theme";
import { useApi } from "../../lib/useApi";
import { ScopeBar, useScope } from "./AppLayout";
import { EventDrawer } from "./Requests";
import { Change, Empty, PageHeader, Stat } from "./widgets";

// Initial numbers come from /api/live/stats; the SSE stream then pushes a fresh copy every 5 seconds.
function useLiveStats(statsPath: string, streamPath: string) {
  const initial = useApi<LiveStats>(statsPath);
  const [streamed, setStreamed] = useState<LiveStats | null>(null);
  const [connected, setConnected] = useState(false);

  useEffect(() => {
    setStreamed(null);
    const source = new EventSource(streamPath);
    source.onopen = () => setConnected(true);
    source.onerror = () => setConnected(false);
    source.onmessage = (message) => {
      const payload = JSON.parse(message.data) as LiveStats;
      if (!payload.error) setStreamed(payload);
    };
    return () => source.close();
  }, [streamPath]);

  return { stats: streamed ?? initial.data, error: initial.error, connected };
}

const isAtRisk = (budget: Budget) => budget.status === "over" || budget.status === "at_risk";

// The day month-to-date spend crosses the limit at the current daily run rate.
function breachDate(budget: Budget, runRate: number): Date | null {
  if (budget.month_to_date >= budget.monthly_limit) return new Date();
  if (runRate <= 0) return null;
  const days = Math.ceil((budget.monthly_limit - budget.month_to_date) / runRate);
  const date = new Date();
  date.setDate(date.getDate() + days);
  return date;
}

const shortDate = (date: Date) => date.toLocaleDateString(undefined, { month: "short", day: "numeric" });

const routeTag = (event: StackEvent) => {
  const tags = event.metadata?.tags as Record<string, string> | undefined;
  return tags ? tags.route ?? tags.feature ?? Object.values(tags)[0] : undefined;
};

export function Overview() {
  const scope = useScope();
  const { stats, error, connected } = useLiveStats(scope.scoped("/api/live/stats"), scope.scoped("/api/live/stream"));
  const longRange = scope.timeframe === "7d" || scope.timeframe === "30d";
  const totalCalls = stats?.summary.total_calls;

  const usage = useApi<UsagePoint[]>(scope.scoped("/api/metrics/usage-over-time", { interval: longRange ? "1d" : "1h" }));
  const detailed = useApi<DetailedMetrics>(scope.scoped("/api/metrics/detailed"));
  const recent = useApi<StackEvent[]>(scope.scoped("/api/events/recent", { limit: "8" }));
  const forecast = useApi<Forecast>(scope.scoped("/api/spend/forecast", { timeframe: "" }));
  // A week of history keeps the monthly estimate steady whatever timeframe is selected.
  const savings = useApi<SavingsReport>(scope.scoped("/api/optimizer/savings", { timeframe: "7d" }));

  // Refetch whenever the live stream reports new calls.
  const { reload: reloadUsage } = usage;
  const { reload: reloadDetailed } = detailed;
  const { reload: reloadRecent } = recent;
  const seenCalls = useRef(totalCalls);
  useEffect(() => {
    const previous = seenCalls.current;
    seenCalls.current = totalCalls;
    if (previous === undefined || totalCalls === undefined || previous === totalCalls) return;
    reloadUsage();
    reloadDetailed();
    reloadRecent();
  }, [totalCalls, reloadUsage, reloadDetailed, reloadRecent]);

  const [selected, setSelected] = useState<StackEvent | null>(null);
  const summary = stats?.summary;
  const failedCost = summary?.failed_cost ?? 0;
  const previous = summary?.previous;
  const anomalies = stats?.anomaly_detection.anomalies ?? [];
  const budgets = forecast.data?.budgets ?? [];
  const watched = [...budgets].filter(isAtRisk).sort((a, b) => b.projected - b.monthly_limit - (a.projected - a.monthly_limit))[0];
  const topSwap = savings.data?.recommendations[0];

  // Pin each anomaly to the chart bucket it happened in, so a spike carries its own explanation.
  const points = usage.data ?? [];
  const starts = points.map((point) => parseServerTime(point.timestamp).getTime());
  const chartData = points.map((point, index) => ({
    ...point,
    label: new Date(starts[index]).toLocaleString(undefined, longRange ? { month: "short", day: "numeric" } : { hour: "numeric" }),
    notes: anomalies
      .filter((anomaly) => {
        if (!anomaly.timestamp) return false;
        const at = parseServerTime(anomaly.timestamp).getTime();
        return at >= starts[index] && (index === points.length - 1 || at < starts[index + 1]);
      })
      .map((anomaly) => anomaly.description),
  }));
  const flagged = chartData.filter((point) => point.notes.length);
  // What each bucket can cost and still land on budget: the limit spread evenly over the month.
  const pace = watched && forecast.data ? watched.monthly_limit / forecast.data.days_in_month / (longRange ? 1 : 24) : null;

  const month = forecast.data ? new Date(`${forecast.data.month}-01T00:00:00`).toLocaleDateString(undefined, { month: "long", year: "numeric" }) : "";

  return (
    <>
      <PageHeader title="Overview">
        <ScopeBar />
      </PageHeader>
      {error && <div className="alert alert-bad" style={{ marginBottom: 16 }}>{error}</div>}

      <div className="statement-head">
        <div>
          <div className="eyebrow">Statement{month && ` · ${month}`}</div>
          {forecast.data && <Headline forecast={forecast.data} worst={watched} />}
        </div>
        <div className="statement-status">
          <span className="live"><span className={`live-dot${connected ? "" : " off"}`} />{connected ? "Live" : "Reconnecting"}</span>
          <span>{stats?.live.calls_last_minute ?? 0} calls in the last minute</span>
        </div>
      </div>

      <div className="stats ledger-stats">
        <Stat label="Spend" tone="ice" value={formatCost(summary?.total_cost)} spark={usage.data?.map((point) => point.cost)} sub={<Change now={summary?.total_cost} before={previous?.total_cost} />} />
        <Stat label="Requests" tone="blue" value={formatCount(summary?.total_calls)} spark={usage.data?.map((point) => point.calls)} sub={<Change now={summary?.total_calls} before={previous?.total_calls} neutral />} />
        <Stat label="Tokens" value={formatCount(summary?.total_tokens)} spark={usage.data?.map((point) => point.tokens)} sub={<Change now={summary?.total_tokens} before={previous?.total_tokens} />} />
        <Stat label="Avg latency" value={formatLatency(summary?.avg_latency)} sub={<Change now={summary?.avg_latency} before={previous?.avg_latency} />} />
        <Stat label="Error rate" value={formatPercent(summary?.error_rate)} sub={<Change now={summary?.error_rate} before={previous?.error_rate} />} />
        <Stat
          label="Projected month-end"
          tone={watched ? "glow" : undefined}
          value={formatCost(forecast.data?.projected)}
          sub={watched ? <span className="change">+{formatCost(watched.projected - watched.monthly_limit)} over budget</span> : `${formatCost(forecast.data?.month_to_date)} so far`}
        />
      </div>

      <div className="grid-2">
        <div className="card panel">
          <div className="panel-head">
            <h3 className="serif-title">Spend over time</h3>
            <span className="hint">{longRange ? "Per day" : "Per hour"}{flagged.length > 0 && ` · ${flagged.length} flagged`}</span>
          </div>
          {chartData.length ? (
            <>
              <ResponsiveContainer width="100%" height={250}>
                <AreaChart data={chartData} margin={{ top: 8, right: 4, left: 0, bottom: 0 }}>
                  <defs>
                    {/* Scanline fill, after the dithered nature posters the palette comes from. */}
                    <pattern id="spend" width="4" height="3" patternUnits="userSpaceOnUse">
                      <rect width="4" height="1" fill={CHART.blue} fillOpacity={0.55} />
                    </pattern>
                  </defs>
                  <CartesianGrid stroke={CHART.grid} vertical={false} />
                  <XAxis dataKey="label" tickLine={false} axisLine={false} fontSize={11} stroke={CHART.axis} minTickGap={32} dy={6} fontFamily="var(--mono)" />
                  <YAxis tickLine={false} axisLine={false} fontSize={11} stroke={CHART.axis} width={52} tickFormatter={(value: number) => formatCost(value)} fontFamily="var(--mono)" />
                  <Tooltip content={<SpendTooltip />} cursor={{ stroke: CHART.cursor, strokeDasharray: "3 3" }} />
                  {pace !== null && <ReferenceLine y={pace} stroke={CHART.warn} strokeDasharray="4 4" strokeWidth={1} />}
                  <Area type="monotone" dataKey="cost" stroke={CHART.blue} strokeWidth={1.5} fill="url(#spend)" activeDot={{ r: 3, strokeWidth: 0, fill: CHART.blue }} />
                  {flagged.map((point) => (
                    <ReferenceDot key={point.timestamp} x={point.label} y={point.cost} r={5} fill="#f5f5f2" stroke={CHART.warn} strokeWidth={1.5} />
                  ))}
                </AreaChart>
              </ResponsiveContainer>
              <div className="chart-legend">
                <span><i className="line" />Spend</span>
                {pace !== null && <span><i className="line dashed" />Budget pace ({formatCost(pace)} per {longRange ? "day" : "hour"})</span>}
                {flagged.length > 0 && <span><i className="ring" />Anomaly, hover for the cause</span>}
              </div>
            </>
          ) : (
            <Empty title="No requests in this window">
              Wrap a client with <code>ss.monitor()</code> and requests appear here within seconds.
            </Empty>
          )}
        </div>

        <div className="card panel">
          <div className="panel-head"><h3 className="serif-title">Do this next</h3></div>
          {!topSwap && !watched && !failedCost ? (
            <Empty title="Nothing to act on">No cheaper swaps found and every budget is on track.</Empty>
          ) : (
            <div className="actions">
              {topSwap && (
                <div className="action good">
                  <div className="action-head"><span>Model swap</span><span>save {formatCost(topSwap.monthly_savings)}/mo</span></div>
                  <p>
                    Switch <code>{topSwap.model}</code> to <code>{topSwap.alternative}</code>. Its {formatCount(topSwap.calls)} calls
                    in the last 7 days average {formatCount(topSwap.avg_input_tokens)} tokens in and {formatCount(topSwap.avg_output_tokens)} out.
                  </p>
                  <Link to="/dashboard/savings" className="action-link">Review all swaps</Link>
                </div>
              )}
              {watched && forecast.data && (
                <div className="action">
                  <div className="action-head">
                    <span>Budget warning</span>
                    <span>{watched.status === "over" ? "over now" : (() => { const date = breachDate(watched, forecast.data.run_rate_per_day); return date ? `breaks ${shortDate(date)}` : "at risk"; })()}</span>
                  </div>
                  <p>
                    “{watched.name}” ({formatCost(watched.monthly_limit)} a month) is projected to reach {formatCost(watched.projected)} at the
                    current {formatCost(forecast.data.run_rate_per_day)} a day.
                  </p>
                  <Link to="/dashboard/budgets" className="action-link">Adjust the budget</Link>
                </div>
              )}
              {failedCost > 0 && (
                <div className="action info">
                  <div className="action-head"><span>Failed calls</span><span>{formatCost(failedCost)} wasted</span></div>
                  <p>
                    {formatCount(summary?.error_count)} calls failed in this timeframe. StackSense recorded {formatCost(failedCost)} of
                    token usage on them that produced no answer.
                  </p>
                  <Link to={`/dashboard/requests${scope.search}${scope.search ? "&" : "?"}status=error`} className="action-link">See the failures</Link>
                </div>
              )}
            </div>
          )}
        </div>
      </div>

      <div className="grid-even">
        <ModelShare metrics={detailed.data} />
        <TagShare />
      </div>

      <div className="card panel">
        <div className="panel-head">
          <h3 className="serif-title">Latest requests</h3>
          <span className="hint">Click a row for details · <Link to={`/dashboard/requests${scope.search}`}>All requests</Link></span>
        </div>
        {recent.data?.length ? (
          <div className="table-wrap">
            <table className="data">
              <thead>
                <tr><th>Time</th><th>Provider</th><th>Model</th><th>Route / tag</th><th className="num">Tokens in / out</th><th className="num">Cost</th><th className="num">Latency</th><th>Status</th></tr>
              </thead>
              <tbody>
                {recent.data.map((event) => {
                  const slow = anomalies.some((anomaly) => anomaly.id === `latency-${event.id}`);
                  return (
                    <tr key={event.id} className="clickable" onClick={() => setSelected(event)}>
                      <td className="mono faint">{event.timestamp ? parseServerTime(event.timestamp).toLocaleTimeString(undefined, { hour12: false }) : "—"}</td>
                      <td>{providerName(event.provider)}</td>
                      <td className="mono">{event.model ?? "—"}</td>
                      <td>{routeTag(event) ? <span className="tag">{routeTag(event)}</span> : <span className="faint">—</span>}</td>
                      <td className="num">{formatCount(event.tokens.input ?? 0)} / {formatCount(event.tokens.output ?? 0)}</td>
                      <td className="num">{formatCost(event.cost)}</td>
                      <td className={`num${slow ? " pen" : ""}`}>{formatLatency(event.latency)}</td>
                      <td><span className={`status${event.success ? "" : " bad"}`}>{event.success ? "OK" : "Error"}</span></td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        ) : (
          <Empty title="No requests yet" />
        )}
      </div>
      {selected && <EventDrawer event={selected} onClose={() => setSelected(null)} />}
    </>
  );
}

// The month in one sentence: what was spent, where it's heading, and which budget it breaks.
function Headline({ forecast, worst }: { forecast: Forecast; worst?: Budget }) {
  return (
    <p className="headline-sentence">
      You've spent {formatCost(forecast.month_to_date)} this month and are on pace for {formatCost(forecast.projected)}
      {worst ? (
        <>, <span className="over">{formatCost(worst.projected - worst.monthly_limit)} over</span> your {formatCost(worst.monthly_limit)} “{worst.name}” budget.</>
      ) : forecast.budgets.length ? (
        <>, within every budget.</>
      ) : (
        "."
      )}
    </p>
  );
}

type ShareRow = { name: string; detail?: string; cost: number; href?: string };

function ShareRows({ rows, total }: { rows: ShareRow[]; total: number }) {
  return (
    <div className="share-rows">
      {rows.map((row, index) => (
        <Link key={row.name} to={row.href ?? "#"} className="share-row" title="Open these requests">
          <div className="share-name">
            <span className="mono">{row.name}</span>
            {row.detail && <span className="faint">{row.detail}</span>}
          </div>
          <span className="num">{formatCost(row.cost)}</span>
          <span className="num faint">{total ? ((row.cost / total) * 100).toFixed(1) : "0.0"}%</span>
          <div className="share-bar"><span className={index === 0 ? "lead" : undefined} style={{ width: `${total ? (row.cost / total) * 100 : 0}%` }} /></div>
        </Link>
      ))}
    </div>
  );
}

// A Requests link that keeps the current scope and adds one drill-down filter.
function requestsLink(search: string, key: string, value: string) {
  const params = new URLSearchParams(search);
  params.set(key, value);
  return `/dashboard/requests?${params}`;
}

function ModelShare({ metrics }: { metrics?: DetailedMetrics | null }) {
  const { search } = useScope();
  const models = [...(metrics?.models ?? [])].sort((a, b) => b.cost - a.cost);
  const total = models.reduce((sum, row) => sum + row.cost, 0);
  return (
    <div className="card panel">
      <div className="panel-head"><h3 className="serif-title">Where it goes, by model</h3><span className="hint">{formatCost(total)} total</span></div>
      {models.length ? <ShareRows rows={models.slice(0, 6).map((row) => ({ name: row.model ?? "unknown", cost: row.cost, href: row.model ? requestsLink(search, "model", row.model) : undefined }))} total={total} /> : <Empty title="No spend yet" />}
    </div>
  );
}

function TagShare() {
  const scope = useScope();
  const [key, setKey] = useState<string | null>(null);
  const index = useApi<TagBreakdown>(scope.scoped("/api/metrics/by-tag"));
  const keys = index.data?.keys ?? [];
  const active = key && keys.includes(key) ? key : (keys.find((name) => name === "feature" || name === "route") ?? keys[0]);
  const breakdown = useApi<TagBreakdown>(active ? scope.scoped("/api/metrics/by-tag", { key: active }) : null);
  const groups = breakdown.data?.groups ?? [];
  const total = groups.reduce((sum, group) => sum + group.cost, 0);

  return (
    <div className="card panel">
      <div className="panel-head">
        <h3 className="serif-title">Where it goes, by tag</h3>
        {keys.length > 1 && (
          <div className="toggle">
            {keys.map((name) => (
              <button key={name} type="button" aria-pressed={name === active} onClick={() => setKey(name)}>{name}</button>
            ))}
          </div>
        )}
      </div>
      {groups.length ? (
        <ShareRows rows={groups.slice(0, 6).map((group) => ({ name: group.value, detail: `${formatCount(group.calls)} calls`, cost: group.cost, href: requestsLink(scope.search, "tag", `${active}:${group.value}`) }))} total={total} />
      ) : (
        <Empty title="No tagged spend">
          Wrap code in <code>stacksense.tags(feature="search")</code> to see cost per feature or customer.
        </Empty>
      )}
    </div>
  );
}

type SpendPoint = { label: string; cost: number; calls: number; notes: string[] };

function SpendTooltip({ active, payload }: { active?: boolean; payload?: { payload: SpendPoint }[] }) {
  const point = active ? payload?.[0]?.payload : undefined;
  if (!point) return null;
  return (
    <div className="chart-tip">
      <div className="faint">{point.label}</div>
      <div><b>{formatCost(point.cost)}</b> across {formatCount(point.calls)} calls</div>
      {point.notes.map((note) => <div key={note} className="tip-note">{note}</div>)}
    </div>
  );
}
