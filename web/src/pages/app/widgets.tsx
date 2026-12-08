import type { ReactNode } from "react";
import type { LucideIcon } from "lucide-react";
import { Inbox } from "lucide-react";
import type { Anomaly } from "../../lib/api";
import { formatCost } from "../../lib/format";
import { providerColor, providerName } from "../../lib/providers";

// Percent change against the previous window of the same length. A rise in spend, latency or
// errors is marked in red pen; pass neutral for numbers where neither direction is bad news.
export function Change({ now, before, neutral = false }: { now?: number; before?: number; neutral?: boolean }) {
  if (now === undefined || !before) return null;
  const pct = ((now - before) / before) * 100;
  if (Math.abs(pct) < 0.5) return <span className="change">flat vs prev</span>;
  const worse = !neutral && pct > 0;
  // Past 3x, a multiple reads better than "+4795%".
  const text = now >= before * 3 ? `${(now / before).toFixed(0)}× prev` : `${pct > 0 ? "+" : "−"}${Math.abs(pct).toFixed(0)}% vs prev`;
  return <span className={`change${worse ? " worse" : ""}`}>{text}</span>;
}

export function Stat({ label, value, sub, change, spark, tone }: { label: string; value: ReactNode; sub?: ReactNode; change?: ReactNode; spark?: number[]; tone?: "ice" | "blue" | "glow" }) {
  return (
    <div className={tone ? `stat tone-${tone}` : "stat"}>
      <div className="label">{label}{change}</div>
      <div className="value">{value}</div>
      {sub && <div className="sub">{sub}</div>}
      {spark && <Sparkline values={spark} />}
    </div>
  );
}

// The shape of the period at a glance; the number above it carries the exact value.
export function Sparkline({ values }: { values: number[] }) {
  if (values.length < 2) return null;
  const max = Math.max(...values) || 1;
  const points = values.map((value, index) => `${(index / (values.length - 1)) * 100},${24 - (value / max) * 22}`).join(" ");
  return (
    <svg className="spark" viewBox="0 0 100 26" preserveAspectRatio="none" aria-hidden="true">
      <polyline points={points} fill="none" stroke="currentColor" strokeWidth="1.5" vectorEffect="non-scaling-stroke" strokeLinejoin="round" />
    </svg>
  );
}

export function Empty({ title, icon: Icon = Inbox, children }: { title: string; icon?: LucideIcon; children?: ReactNode }) {
  return (
    <div className="empty">
      <div className="empty-icon"><Icon /></div>
      <h3>{title}</h3>
      {children && <p>{children}</p>}
    </div>
  );
}

export function StatusBadge({ success }: { success: boolean }) {
  return <span className={`badge ${success ? "badge-good" : "badge-bad"}`}>{success ? "OK" : "Error"}</span>;
}

export function ProviderDot({ provider }: { provider: string }) {
  return (
    <span className="provider">
      <i style={{ background: providerColor(provider) }} />
      {providerName(provider)}
    </span>
  );
}

export function CostBars({ rows, models = false }: { rows: { name: string; cost: number }[]; models?: boolean }) {
  const max = Math.max(...rows.map((row) => row.cost), 0);
  if (!rows.length) return <Empty title="No spend yet" />;
  return (
    <div>
      {rows.map((row) => (
        <div key={row.name} className="bar-row">
          {models ? <span className="mono bar-label">{row.name}</span> : <ProviderDot provider={row.name} />}
          <div className="bar">
            <span style={{ width: `${max ? (row.cost / max) * 100 : 0}%`, background: models ? "var(--fg)" : providerColor(row.name) }} />
          </div>
          <span className="num">{formatCost(row.cost)}</span>
        </div>
      ))}
    </div>
  );
}

export function AnomalyList({ anomalies }: { anomalies: Anomaly[] }) {
  if (!anomalies.length) return <Empty title="Nothing unusual">Cost, latency and error rates match the previous window.</Empty>;
  return (
    <div className="scroll-list">
      {anomalies.map((anomaly) => (
        <div key={anomaly.id} className="anomaly">
          <span className={`badge ${anomaly.severity === "critical" ? "badge-bad" : "badge-warn"}`}>{anomaly.severity}</span>
          <h4>{anomaly.title}</h4>
          <p>{anomaly.description}</p>
        </div>
      ))}
    </div>
  );
}

export function PageHeader({ title, subtitle, children }: { title: string; subtitle?: string; children?: ReactNode }) {
  return (
    <div className="topbar">
      <div>
        <h1>{title}</h1>
        {subtitle && <p className="subtitle">{subtitle}</p>}
      </div>
      {children}
    </div>
  );
}
