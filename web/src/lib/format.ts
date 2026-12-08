const money = new Intl.NumberFormat("en-US", { style: "currency", currency: "USD", maximumFractionDigits: 2 });
const preciseMoney = new Intl.NumberFormat("en-US", { style: "currency", currency: "USD", maximumFractionDigits: 5 });
const compact = new Intl.NumberFormat("en-US", { notation: "compact", maximumFractionDigits: 1 });

export const formatCost = (value: number | null | undefined) => {
  const amount = value ?? 0;
  return amount !== 0 && Math.abs(amount) < 0.01 ? preciseMoney.format(amount) : money.format(amount);
};

export const formatCount = (value: number | null | undefined) => compact.format(value ?? 0);

// Latency is stored in milliseconds by the SDK tracker.
export const formatLatency = (ms: number | null | undefined) => {
  const value = ms ?? 0;
  return value >= 1000 ? `${(value / 1000).toFixed(2)} s` : `${Math.round(value)} ms`;
};

export const formatPercent = (value: number | null | undefined) => `${(value ?? 0).toFixed(1)}%`;

// The server stores naive UTC timestamps, so treat strings without a zone as UTC.
export const parseServerTime = (iso: string) => new Date(/[zZ]|[+-]\d\d:\d\d$/.test(iso) ? iso : `${iso}Z`);

export const formatTime = (iso: string | null | undefined) =>
  iso ? parseServerTime(iso).toLocaleString(undefined, { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" }) : "—";

export const formatRelative = (iso: string | null | undefined) => {
  if (!iso) return "never";
  const seconds = Math.round((Date.now() - parseServerTime(iso).getTime()) / 1000);
  if (seconds < 60) return `${Math.max(seconds, 0)}s ago`;
  if (seconds < 3600) return `${Math.floor(seconds / 60)}m ago`;
  if (seconds < 86400) return `${Math.floor(seconds / 3600)}h ago`;
  return `${Math.floor(seconds / 86400)}d ago`;
};
