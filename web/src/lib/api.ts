// Types mirror the JSON returned by stacksense/dashboard/server.py.

export type Timeframe = "1h" | "24h" | "7d" | "30d";

export interface User {
  id: number;
  email: string;
  name: string | null;
  avatar_url: string | null;
  created_at: string | null;
  last_login_at: string | null;
}

export interface WindowStats {
  total_calls: number;
  total_tokens: number;
  total_cost: number;
  avg_cost_per_call: number;
  avg_latency: number;
  error_rate: number;
  error_count?: number;
  failed_cost?: number;
}

export interface Summary extends WindowStats {
  previous?: WindowStats;
  matching_events: number;
  project_id: string | null;
  environment: string | null;
  timeframe: string;
  database: string;
}

export interface UsagePoint {
  timestamp: string;
  calls: number;
  tokens: number;
  cost: number;
}

export interface Detailed {
  models: { model: string; calls: number; cost: number; tokens: number }[];
  providers: { provider: string; calls: number; cost: number; avg_latency: number; tokens: number }[];
  expensive_calls: {
    timestamp: string | null;
    model: string;
    provider: string;
    cost: number;
    tokens: number;
    latency: number;
  }[];
  token_stats: {
    total_prompt_tokens?: number;
    total_completion_tokens?: number;
    avg_prompt_tokens?: number;
    avg_completion_tokens?: number;
  };
}

export interface Anomaly {
  id: string;
  type: string;
  metric: string;
  severity: "critical" | "warning" | string;
  title: string;
  description: string;
  value: number;
  baseline: number;
  score: number;
  timestamp: string | null;
}

export interface AnomalyReport {
  generated_at: string;
  timeframe: string;
  status: string;
  current_events: number;
  baseline_events: number;
  critical_count: number;
  warning_count: number;
  anomalies: Anomaly[];
}

export interface StackEvent {
  id: number;
  timestamp: string | null;
  project_id: string | null;
  environment: string | null;
  event_type: string;
  provider: string;
  model: string | null;
  tokens: { input: number | null; output: number | null };
  total_tokens: number | null;
  cost: number | null;
  latency: number | null;
  success: boolean;
  error: string | null;
  metadata: Record<string, unknown>;
  method: string | null;
}

export interface LiveStats {
  timestamp: string;
  summary: Summary;
  live: {
    calls_last_minute: number;
    cost_last_minute: number;
    tokens_last_minute: number;
    errors_last_five_minutes: number;
    last_event: StackEvent | null;
  };
  anomaly_detection: AnomalyReport;
  error?: string;
}

export interface ApiKey {
  id: number;
  provider: string;
  label: string;
  key_hint: string;
  is_active: boolean;
  created_at: string | null;
  updated_at?: string | null;
}

export interface IngestKey {
  id: number;
  name: string;
  prefix: string;
  created_at: string | null;
  last_used_at: string | null;
  revoked_at: string | null;
}

// Only the create response carries the full key.
export interface NewIngestKey extends IngestKey {
  key: string;
}

export interface Integrations {
  user: User;
  google: { connected: boolean; configured: boolean; auth_method: string; email: string };
  cli: { project_id: string; environment: string; database: string; commands: string[] };
  provider_keys: { count: number; providers: string[]; keys: ApiKey[] };
}

export class AuthError extends Error {}

export async function api<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(path, {
    credentials: "same-origin",
    headers: init?.body ? { "Content-Type": "application/json" } : undefined,
    ...init,
  });
  if (response.status === 401) throw new AuthError("Sign in required");
  const body = await response.json().catch(() => null);
  if (!response.ok) throw new Error(body?.error ?? `Request failed (${response.status})`);
  return body as T;
}

export function withScope(path: string, params: Record<string, string | undefined>): string {
  const query = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) if (value) query.set(key, value);
  const text = query.toString();
  return text ? `${path}?${text}` : path;
}

export interface SavingsRecommendation {
  provider: string;
  model: string;
  alternative: string;
  calls: number;
  recorded_cost: number;
  current_cost: number;
  alternative_cost: number;
  savings: number;
  savings_pct: number;
  monthly_savings: number;
  avg_input_tokens: number;
  avg_output_tokens: number;
}

export interface SavingsReport {
  timeframe: string;
  recommendations: SavingsRecommendation[];
  total_savings: number;
  monthly_savings: number;
}

export type BudgetStatus = "ok" | "warning" | "at_risk" | "over";
export type BudgetAction = "alert" | "block" | "downgrade";

export interface SlackWebhook {
  configured: boolean;
  url_hint?: string;
  created_at?: string | null;
}

export interface Budget {
  id: number;
  name: string;
  project_id: string | null;
  environment: string | null;
  monthly_limit: number;
  alert_threshold_pct: number;
  action: BudgetAction;
  downgrade_model: string | null;
  alerts_sent: ("warning" | "over")[];
  created_at: string | null;
  month_to_date: number;
  projected: number;
  status: BudgetStatus;
}

export interface Forecast {
  month: string;
  month_to_date: number;
  run_rate_per_day: number;
  projected: number;
  days_elapsed: number;
  days_in_month: number;
  daily: { date: string; cost: number }[];
  budgets: Budget[];
}

export interface TagBreakdown {
  timeframe: string;
  keys: string[];
  key: string | null;
  truncated: boolean;
  groups: { value: string; calls: number; cost: number; tokens: number; errors: number }[];
}

export interface DetailedMetrics {
  models: { model: string | null; calls: number; cost: number; tokens: number }[];
  providers: { provider: string; calls: number; cost: number; avg_latency: number; tokens: number }[];
}

export interface ProviderConnection {
  id: number;
  provider: string;
  label: string;
  key_hint: string;
  last_synced_at: string | null;
  last_error: string | null;
  created_at: string | null;
}

export interface Reconciliation {
  start: string;
  end: string;
  connections: ProviderConnection[];
  providers: { provider: string; billed: number; tracked: number; untracked: number }[];
  daily: { day: string; billed: number; tracked: number }[];
  models: { provider: string; model: string; billed: number; tracked: number }[];
}

export interface CustomerCost {
  value: string;
  cost: number;
  calls: number;
  cost_per_call: number;
  projected: number;
  last_month: number;
  share: number;
  revenue: number | null;
  margin: number | null;
}

export interface Attribution {
  key: string;
  keys: string[];
  month: string;
  days_elapsed: number;
  days_in_month: number;
  total: number;
  tagged_share: number;
  truncated: boolean;
  customers: CustomerCost[];
}
