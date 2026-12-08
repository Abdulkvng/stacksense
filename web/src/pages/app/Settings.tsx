import { CodeBlock } from "../../components/CodeBlock";
import type { Integrations } from "../../lib/api";
import { formatTime } from "../../lib/format";
import { useApi } from "../../lib/useApi";
import { useScope } from "./AppLayout";
import { PageHeader } from "./widgets";

export function Settings() {
  const scope = useScope();
  const status = useApi<Integrations>(scope.scoped("/api/integrations/status", { timeframe: "" }));
  const data = status.data;

  return (
    <>
      <PageHeader title="Settings" />
      {status.error && <div className="alert alert-bad" style={{ marginBottom: 16 }}>{status.error}</div>}
      {data && (
        <>
          <div className="grid-even">
            <div className="card panel">
              <div className="panel-head"><h3>Account</h3></div>
              <dl className="kv">
                <dt>Name</dt><dd>{data.user.name ?? "—"}</dd>
                <dt>Email</dt><dd>{data.user.email}</dd>
                <dt>Sign-in</dt>
                <dd>
                  <span className={`badge ${data.google.connected ? "badge-good" : "badge-neutral"}`}>
                    {data.google.connected ? "Google" : "Local"}
                  </span>
                </dd>
                <dt>Member since</dt><dd>{formatTime(data.user.created_at)}</dd>
              </dl>
              {!data.google.configured && (
                <div className="alert alert-warn" style={{ marginTop: 16 }}>
                  Google sign-in is off. Set STACKSENSE_GOOGLE_CLIENT_ID and STACKSENSE_GOOGLE_CLIENT_SECRET on the server to enable it.
                </div>
              )}
            </div>
            <div className="card panel">
              <div className="panel-head"><h3>Data source</h3></div>
              <dl className="kv">
                <dt>Database</dt><dd className="mono">{data.cli.database}</dd>
                <dt>Project</dt><dd className="mono">{data.cli.project_id}</dd>
                <dt>Environment</dt><dd className="mono">{data.cli.environment}</dd>
                <dt>Provider keys</dt><dd>{data.provider_keys.count} saved{data.provider_keys.providers.length ? ` (${data.provider_keys.providers.join(", ")})` : ""}</dd>
              </dl>
            </div>
          </div>
          <div className="card panel">
            <div className="panel-head"><h3>CLI</h3><span className="faint" style={{ fontSize: 13 }}>Same data, from your terminal</span></div>
            <CodeBlock plain code={data.cli.commands.join("\n")} />
          </div>
        </>
      )}
    </>
  );
}
