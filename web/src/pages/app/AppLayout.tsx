import { useMemo } from "react";
import { NavLink, Outlet, useNavigate, useOutletContext, useSearchParams } from "react-router-dom";
import { BookOpen, ChartColumn, KeyRound, LayoutGrid, PiggyBank, Receipt, Rows3, Settings, Users, Wallet, type LucideIcon } from "lucide-react";
import { CommandMenu, type Command } from "../../components/CommandMenu";
import { DitherMountain } from "../../components/DitherMountain";
import { Logo } from "../../components/Logo";
import { withScope, type Forecast, type SavingsReport, type Timeframe, type User } from "../../lib/api";
import { formatCost } from "../../lib/format";
import { useApi } from "../../lib/useApi";

export interface Scope {
  timeframe: Timeframe;
  setTimeframe: (value: Timeframe) => void;
  projectId: string;
  setProjectId: (value: string) => void;
  environment: string;
  setEnvironment: (value: string) => void;
  // Adds timeframe/project/environment query params to an API path.
  scoped: (path: string, extra?: Record<string, string>) => string;
  // "?range=7d&project=web", for links that should keep the current scope.
  search: string;
}

const NAV: { label: string; items: [string, string, LucideIcon][] }[] = [
  {
    label: "Monitor",
    items: [
      ["/dashboard", "Overview", LayoutGrid],
      ["/dashboard/requests", "Requests", Rows3],
      ["/dashboard/insights", "Insights", ChartColumn],
      ["/dashboard/customers", "Customers", Users],
    ],
  },
  {
    label: "Control",
    items: [
      ["/dashboard/savings", "Savings", PiggyBank],
      ["/dashboard/budgets", "Budgets", Wallet],
      ["/dashboard/billed", "Billed spend", Receipt],
    ],
  },
  {
    label: "Account",
    items: [
      ["/dashboard/keys", "API keys", KeyRound],
      ["/dashboard/settings", "Settings", Settings],
      ["/dashboard/docs", "Docs", BookOpen],
    ],
  },
];

const TIMEFRAMES: Timeframe[] = ["1h", "24h", "7d", "30d"];

// "g" then this key jumps to the page.
const JUMP_KEYS: Record<string, string> = {
  "/dashboard": "o",
  "/dashboard/requests": "r",
  "/dashboard/insights": "i",
  "/dashboard/customers": "c",
  "/dashboard/savings": "s",
  "/dashboard/budgets": "b",
  "/dashboard/billed": "l",
  "/dashboard/keys": "k",
  "/dashboard/settings": "e",
};

function scopeSearch(timeframe: string, projectId: string, environment: string) {
  const params = new URLSearchParams();
  if (timeframe !== "24h") params.set("range", timeframe);
  if (projectId) params.set("project", projectId);
  if (environment) params.set("env", environment);
  const text = params.toString();
  return text ? `?${text}` : "";
}

export function AppLayout() {
  const me = useApi<{ user: User }>("/api/me");
  // Scope lives in the URL (?range=7d&project=web&env=production) so any view can be shared
  // and the sidebar carries it from page to page.
  const [params, setParams] = useSearchParams();
  const timeframe = (TIMEFRAMES.includes(params.get("range") as Timeframe) ? params.get("range") : "24h") as Timeframe;
  const projectId = params.get("project") ?? "";
  const environment = params.get("env") ?? "";
  const setParam = (key: string, fallback: string) => (value: string) =>
    setParams((current) => {
      const next = new URLSearchParams(current);
      if (value && value !== fallback) next.set(key, value);
      else next.delete(key);
      return next;
    }, { replace: true });

  const scope = useMemo<Scope>(
    () => ({
      timeframe, setTimeframe: setParam("range", "24h"), projectId, setProjectId: setParam("project", ""),
      environment, setEnvironment: setParam("env", ""),
      search: scopeSearch(timeframe, projectId, environment),
      scoped: (path, extra = {}) =>
        withScope(path, { timeframe, project_id: projectId.trim(), environment: environment.trim(), ...extra }),
    }),
    // setParam only closes over setParams, which react-router keeps stable.
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [timeframe, projectId, environment],
  );

  // Money waiting to be saved and budgets in trouble, visible from every page.
  const savings = useApi<SavingsReport>(me.data ? scope.scoped("/api/optimizer/savings", { timeframe: "7d" }) : null);
  const forecast = useApi<Forecast>(me.data ? scope.scoped("/api/spend/forecast", { timeframe: "" }) : null);
  const atRisk = forecast.data?.budgets.filter((budget) => budget.status === "over" || budget.status === "at_risk").length ?? 0;
  const badges: Record<string, string | undefined> = {
    "/dashboard/savings": savings.data?.monthly_savings ? formatCost(savings.data.monthly_savings) : undefined,
    "/dashboard/budgets": atRisk ? String(atRisk) : undefined,
  };

  const navigate = useNavigate();
  const { commands, jumps } = useMemo(() => {
    const pages = NAV.flatMap((group) => group.items).filter(([to]) => JUMP_KEYS[to]);
    const commands: Command[] = [
      ...pages.map(([to, label]) => ({ label: `Go to ${label}`, hint: `g ${JUMP_KEYS[to]}`, run: () => navigate(`${to}${scope.search}`) })),
      ...TIMEFRAMES.map((value) => ({ label: `Show the last ${value}`, run: () => scope.setTimeframe(value) })),
      { label: "Show failed requests", run: () => navigate(`/dashboard/requests${scope.search}${scope.search ? "&" : "?"}status=error`) },
      { label: "Open the docs", run: () => navigate(`/dashboard/docs${scope.search}`) },
    ];
    const jumps = Object.fromEntries(pages.map(([to]) => [JUMP_KEYS[to], `${to}${scope.search}`]));
    return { commands, jumps };
  }, [navigate, scope]);

  const user = me.data?.user;
  const initial = (user?.name || user?.email || "?").charAt(0).toUpperCase();

  return (
    <div className="app">
      <aside className="sidebar">
        <NavLink to="/" className="brand"><Logo /></NavLink>
        <nav>
          {NAV.map((group) => (
            <div key={group.label} style={{ display: "contents" }}>
              <div className="label">{group.label}</div>
              {group.items.map(([to, label, Icon]) => (
                <NavLink key={to} to={to.startsWith("/dashboard") ? `${to}${scope.search}` : to} end={to === "/dashboard"}>
                  <Icon strokeWidth={1.75} />
                  {label}
                  {badges[to] && <span className="nav-badge">{badges[to]}</span>}
                </NavLink>
              ))}
            </div>
          ))}
        </nav>
        <DitherMountain kind="range" seed={12} glow={0.6} cols={216} rows={90} className="sidebar-art" />
        <button type="button" className="kbd-hint" onClick={() => window.dispatchEvent(new KeyboardEvent("keydown", { key: "k", metaKey: true }))}>
          Search and shortcuts <span><kbd>⌘</kbd><kbd>K</kbd></span>
        </button>
        <div className="user">
          <div className="avatar">{user?.avatar_url ? <img src={user.avatar_url} alt="" /> : initial}</div>
          <div style={{ minWidth: 0, flex: 1, lineHeight: 1.3 }}>
            <div style={{ fontWeight: 500, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{user?.name ?? " "}</div>
            <a href="/logout" className="faint">Sign out</a>
          </div>
        </div>
      </aside>
      <CommandMenu commands={commands} jumps={jumps} />
      <main className="main">
        {me.data ? <Outlet context={scope} /> : me.error ? <div className="alert alert-bad">{me.error}</div> : null}
      </main>
    </div>
  );
}

export const useScope = () => useOutletContext<Scope>();

export function ScopeBar({ showTimeframe = true }: { showTimeframe?: boolean }) {
  const scope = useScope();
  return (
    <div className="toolbar">
      <input
        className="input"
        placeholder="Project ID"
        value={scope.projectId}
        onChange={(event) => scope.setProjectId(event.target.value)}
        style={{ width: 130 }}
      />
      <select className="select" value={scope.environment} onChange={(event) => scope.setEnvironment(event.target.value)}>
        <option value="">All environments</option>
        <option value="production">production</option>
        <option value="staging">staging</option>
        <option value="development">development</option>
      </select>
      {showTimeframe && (
        <div className="segmented">
          {(["1h", "24h", "7d", "30d"] as Timeframe[]).map((value) => (
            <button key={value} className={scope.timeframe === value ? "on" : ""} onClick={() => scope.setTimeframe(value)}>
              {value}
            </button>
          ))}
        </div>
      )}
    </div>
  );
}
