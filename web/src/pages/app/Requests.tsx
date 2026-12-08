import { useEffect, useMemo, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { ChevronLeft, ChevronRight, Download, RefreshCw, Search, X } from "lucide-react";
import { api, type StackEvent } from "../../lib/api";
import { formatCost, formatCount, formatLatency, formatTime } from "../../lib/format";
import { useApi } from "../../lib/useApi";
import { ScopeBar, useScope } from "./AppLayout";
import { Empty, PageHeader, ProviderDot, StatusBadge } from "./widgets";
import { providerName } from "../../lib/providers";

type StatusFilter = "all" | "ok" | "error";

const PAGE_SIZE = 25;
// Rows fetched per request; "Load older" pages further back with a before_id cursor.
const BATCH = 200;

export function Requests() {
  const scope = useScope();
  // Filters live in the URL so the Overview can link here with a model, provider, tag or
  // status already applied. Text search filters the loaded rows; everything else filters on the server.
  const [params, setParams] = useSearchParams();
  const provider = params.get("provider") ?? "";
  const model = params.get("model") ?? "";
  const tag = params.get("tag") ?? "";
  const status = (params.get("status") ?? "all") as StatusFilter;
  const search = params.get("q") ?? "";
  const setFilter = (key: string) => (value: string) =>
    setParams((current) => {
      const next = new URLSearchParams(current);
      if (value && value !== "all") next.set(key, value);
      else next.delete(key);
      return next;
    }, { replace: true });
  const setProvider = setFilter("provider");
  const setStatus = setFilter("status");
  const setSearch = setFilter("q");

  const path = scope.scoped("/api/events/recent", { limit: String(BATCH), provider, model, tag, status: status === "all" ? "" : status });
  const events = useApi<StackEvent[]>(path);
  const [selected, setSelected] = useState<StackEvent | null>(null);
  const [page, setPage] = useState(0);
  // Older batches fetched with "Load older", keyed to the query that produced them.
  const [older, setOlder] = useState<{ path: string; events: StackEvent[]; done: boolean }>({ path: "", events: [], done: false });
  const [loadingOlder, setLoadingOlder] = useState(false);
  const loaded = useMemo(
    () => [...(events.data ?? []), ...(older.path === path ? older.events : [])],
    [events.data, older, path],
  );
  const exhausted = (events.data?.length ?? 0) < BATCH || (older.path === path && older.done);

  const loadOlder = async () => {
    const last = loaded[loaded.length - 1];
    if (!last) return;
    setLoadingOlder(true);
    try {
      const batch = await api<StackEvent[]>(`${path}&before_id=${last.id}`);
      setOlder((current) => ({
        path,
        events: [...(current.path === path ? current.events : []), ...batch],
        done: batch.length < BATCH,
      }));
    } finally {
      setLoadingOlder(false);
    }
  };

  const providers = useMemo(
    () => [...new Set([provider, ...loaded.map((event) => event.provider)].filter(Boolean))].sort(),
    [loaded, provider],
  );
  const [tagKey, tagValue] = tag.split(":");
  const rows = useMemo(() => {
    const needle = search.trim().toLowerCase();
    if (!needle) return loaded;
    return loaded.filter((event) => `${event.model} ${event.method} ${event.error}`.toLowerCase().includes(needle));
  }, [loaded, search]);
  useEffect(() => setPage(0), [path, search]);
  const pageCount = Math.max(1, Math.ceil(rows.length / PAGE_SIZE));
  const visible = rows.slice(page * PAGE_SIZE, (page + 1) * PAGE_SIZE);

  return (
    <>
      <PageHeader title="Requests"><ScopeBar /></PageHeader>
      <div className="card panel-flush">
        <div className="filters">
          <div className="toolbar">
            <div style={{ position: "relative" }}>
              <Search size={14} style={{ position: "absolute", left: 10, top: 9, color: "var(--gray-700)" }} />
              <input className="input" placeholder="Search model, method, error" value={search} onChange={(event) => setSearch(event.target.value)} style={{ width: 260, paddingLeft: 30 }} />
            </div>
            <select className="select" value={provider} onChange={(event) => setProvider(event.target.value)}>
              <option value="">All providers</option>
              {providers.map((name) => <option key={name} value={name}>{providerName(name)}</option>)}
            </select>
            <div className="segmented">
              {(["all", "ok", "error"] as StatusFilter[]).map((value) => (
                <button key={value} className={status === value ? "on" : ""} onClick={() => setStatus(value)}>
                  {value === "all" ? "All" : value === "ok" ? "Succeeded" : "Failed"}
                </button>
              ))}
            </div>
          </div>
          {(model || tag) && (
            <div className="toolbar">
              {model && <button className="chip" onClick={() => setFilter("model")("")}>model: {model} ×</button>}
              {tag && <button className="chip" onClick={() => setFilter("tag")("")}>{tagKey}: {tagValue} ×</button>}
            </div>
          )}
          <div className="toolbar">
            <button className="btn btn-sm" onClick={() => downloadCsv(rows)} disabled={!rows.length}><Download />Export</button>
            <button className="btn btn-sm btn-icon" onClick={events.reload} disabled={events.loading} aria-label="Refresh"><RefreshCw /></button>
          </div>
        </div>
        {events.error && <div className="alert alert-bad" style={{ margin: "0 20px 12px" }}>{events.error}</div>}
        {visible.length ? (
          <>
            <div className="table-wrap">
              <table className="data">
                <thead>
                  <tr><th>Time</th><th>Provider</th><th>Model</th><th>Method</th><th className="num">Input</th><th className="num">Output</th><th className="num">Cost</th><th className="num">Latency</th><th>Status</th></tr>
                </thead>
                <tbody>
                  {visible.map((event) => (
                    <tr key={event.id} className="clickable" onClick={() => setSelected(event)}>
                      <td className="faint">{formatTime(event.timestamp)}</td>
                      <td><ProviderDot provider={event.provider} /></td>
                      <td className="mono">{event.model ?? "—"}</td>
                      <td className="mono faint">{event.method ?? "—"}</td>
                      <td className="num">{formatCount(event.tokens.input)}</td>
                      <td className="num">{formatCount(event.tokens.output)}</td>
                      <td className="num">{formatCost(event.cost)}</td>
                      <td className="num">{formatLatency(event.latency)}</td>
                      <td><StatusBadge success={event.success} /></td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <div className="pager">
              <span>
                {page * PAGE_SIZE + 1}–{Math.min((page + 1) * PAGE_SIZE, rows.length)} of {rows.length}
                {exhausted ? "" : " most recent"}
              </span>
              <div className="toolbar">
                {!exhausted && page >= pageCount - 1 && (
                  <button className="btn btn-sm" onClick={loadOlder} disabled={loadingOlder}>{loadingOlder ? "Loading…" : "Load older"}</button>
                )}
                <button className="btn btn-sm btn-icon" onClick={() => setPage(page - 1)} disabled={page === 0} aria-label="Previous page"><ChevronLeft /></button>
                <button className="btn btn-sm btn-icon" onClick={() => setPage(page + 1)} disabled={page >= pageCount - 1} aria-label="Next page"><ChevronRight /></button>
              </div>
            </div>
          </>
        ) : (
          !events.loading && (
            provider || model || tag || status !== "all" || search ? (
              <Empty title="No matching requests">Try a wider timeframe or clear the filters.</Empty>
            ) : (
              <Empty title="No requests in this timeframe">
                Calls show up here as soon as a monitored client makes them. New here? <Link to="/dashboard/docs" style={{ color: "var(--signal)" }}>Wrap your first client</Link> in two lines.
              </Empty>
            )
          )
        )}
      </div>
      {selected && <EventDrawer event={selected} onClose={() => setSelected(null)} />}
    </>
  );
}

export function EventDrawer({ event, onClose }: { event: StackEvent; onClose: () => void }) {
  const metadata = Object.keys(event.metadata ?? {}).length ? JSON.stringify(event.metadata, null, 2) : null;
  return (
    <>
      <div className="drawer-backdrop" onClick={onClose} />
      <aside className="drawer" role="dialog" aria-label="Call details">
        <div className="panel-head" style={{ marginBottom: 0 }}>
          <h3>Request {event.id}</h3>
          <button className="btn btn-sm btn-icon btn-ghost" onClick={onClose} aria-label="Close"><X /></button>
        </div>
        <dl className="kv">
          <dt>Time</dt><dd>{formatTime(event.timestamp)}</dd>
          <dt>Provider</dt><dd><ProviderDot provider={event.provider} /></dd>
          <dt>Model</dt><dd className="mono">{event.model ?? "—"}</dd>
          <dt>Method</dt><dd className="mono">{event.method ?? "—"}</dd>
          <dt>Project</dt><dd>{event.project_id ?? "—"}</dd>
          <dt>Environment</dt><dd>{event.environment ?? "—"}</dd>
          <dt>Tokens</dt><dd>{event.tokens.input ?? 0} in · {event.tokens.output ?? 0} out</dd>
          <dt>Cost</dt><dd>{formatCost(event.cost)}</dd>
          <dt>Latency</dt><dd>{formatLatency(event.latency)}</dd>
          <dt>Status</dt><dd><StatusBadge success={event.success} /></dd>
        </dl>
        {event.error && <div className="alert alert-bad mono">{event.error}</div>}
        {metadata && <div className="code"><pre>{metadata}</pre></div>}
      </aside>
    </>
  );
}

const CSV_COLUMNS: [string, (event: StackEvent) => unknown][] = [
  ["timestamp_utc", (e) => e.timestamp],
  ["project_id", (e) => e.project_id],
  ["environment", (e) => e.environment],
  ["provider", (e) => e.provider],
  ["model", (e) => e.model],
  ["method", (e) => e.method],
  ["input_tokens", (e) => e.tokens.input],
  ["output_tokens", (e) => e.tokens.output],
  ["cost_usd", (e) => e.cost],
  ["latency_ms", (e) => e.latency],
  ["success", (e) => e.success],
  ["error", (e) => e.error],
  ["tags", (e) => (e.metadata?.tags ? JSON.stringify(e.metadata.tags) : "")],
];

const csvCell = (value: unknown) => {
  const text = value === null || value === undefined ? "" : String(value);
  return /[",\n]/.test(text) ? `"${text.replace(/"/g, '""')}"` : text;
};

// Exports the loaded rows after filters. Timestamps are UTC, as stored.
function downloadCsv(rows: StackEvent[]) {
  const lines = [CSV_COLUMNS.map(([name]) => name).join(","), ...rows.map((row) => CSV_COLUMNS.map(([, get]) => csvCell(get(row))).join(","))];
  const url = URL.createObjectURL(new Blob([lines.join("\n")], { type: "text/csv" }));
  const link = document.createElement("a");
  link.href = url;
  link.download = `stacksense-calls-${new Date().toISOString().slice(0, 10)}.csv`;
  link.click();
  URL.revokeObjectURL(url);
}
