import { useEffect } from "react";
import { useLocation } from "react-router-dom";
import { CodeBlock } from "../../components/CodeBlock";
import { PROVIDERS } from "../../lib/providers";

const SECTIONS = [
  { group: "Getting started", items: [["install", "Install"], ["quickstart", "Quickstart"], ["hosted", "Send to stacksense.xyz"], ["billed", "Connect provider bills"], ["dashboard", "Run the dashboard"]] },
  { group: "Tracking", items: [["providers", "Providers"], ["multi", "Multiple providers"], ["decorator", "Decorator"], ["middleware", "Middleware"], ["tags", "Tags"], ["gateway", "Local gateway"]] },
  { group: "Cost control", items: [["savings", "Savings finder"], ["budgets", "Budgets and forecast"]] },
  { group: "Operations", items: [["alerts", "Alerts"], ["export", "Export"], ["cli", "CLI"], ["config", "Configuration"]] },
];

// inApp renders the same docs inside the dashboard, so the sidebar stays on screen.
export function Docs({ inApp = false }: { inApp?: boolean }) {
  const Root = inApp ? "div" : "main";
  // Links like /docs#hosted arrive before the section exists, so scroll once it renders.
  const { hash } = useLocation();
  useEffect(() => {
    if (hash) document.getElementById(hash.slice(1))?.scrollIntoView();
  }, [hash]);
  return (
    <Root className={inApp ? "docs docs-in-app" : "container docs"}>
      <nav className="docs-nav">
        {SECTIONS.map((section) => (
          <div key={section.group}>
            <div className="group label">{section.group}</div>
            {section.items.map(([id, label]) => <a key={id} href={`#${id}`}>{label}</a>)}
          </div>
        ))}
      </nav>

      <article className="prose">
        <h1>Documentation</h1>
        <p>StackSense is a Python SDK that records the tokens, cost, latency and errors of every AI API call, plus a dashboard to explore them.</p>

        <h2 id="install">Install</h2>
        <p>Python 3.9 or newer. The dashboard extra adds the web server.</p>
        <CodeBlock plain code={`pip install stacksense\npip install "stacksense[dashboard]"     # web dashboard\npip install "stacksense[postgresql]"    # PostgreSQL driver`} />

        <h2 id="quickstart">Quickstart</h2>
        <p>Wrap the client you already use. Calls go through unchanged and are recorded as they complete.</p>
        <CodeBlock code={`from stacksense import StackSense
import openai

ss = StackSense()
client = ss.monitor(openai.OpenAI())

response = client.chat.completions.create(
    model="gpt-4o",
    messages=[{"role": "user", "content": "Hello!"}],
)

print(ss.get_metrics())
# {'total_calls': 1, 'total_tokens': 28, 'total_cost': 0.0004, ...}`} />

        <h2 id="hosted">Send to stacksense.xyz</h2>
        <p>To see your calls on this site instead of a dashboard you run yourself, <a href="/login">sign in</a>, open <b>API keys</b> and create a StackSense key. Set it where your app runs:</p>
        <CodeBlock plain code={`export STACKSENSE_API_KEY=ss_live_...`} />
        <p>The quickstart code stays the same. With a key set, the SDK sends each call to your account in the background, in batches, and retries when the network is down. Your app never waits on it. Prompts and responses are never sent: only the provider, model, token counts, cost, latency, whether the call failed (with its error message) and any tags you set.</p>
        <p>With a key and no <code>STACKSENSE_DB_URL</code>, nothing is written locally. Set both to keep a local copy too.</p>

        <h2 id="billed">Connect provider bills</h2>
        <p>The SDK only sees calls made through it. To see your whole bill, open <b>Billed spend</b> in the dashboard and connect a provider with a read key. StackSense pulls the provider's daily cost report once a day and shows it next to what your apps sent, so a service without the SDK, or a key used in a notebook, shows up as <b>not tracked</b>.</p>
        <ul>
          <li><b>OpenAI:</b> an Admin API key, from Settings → Organization → Admin keys. Only organization owners can create one.</li>
          <li><b>Anthropic:</b> an Admin API key (<code>sk-ant-admin01-…</code>) from the Claude Console. Only organization admins can create one.</li>
          <li><b>OpenRouter:</b> a management key, from Settings → Management keys.</li>
        </ul>
        <p>StackSense checks the key when you connect and only calls the cost report endpoint with it. Cost reports hold totals per model and day, never prompts. Providers publish a day's cost hours late, so the last full day is the newest one shown.</p>

        <h2 id="dashboard">Run the dashboard</h2>
        <p>The dashboard reads the same database the SDK writes to. Run it from the project that makes the calls:</p>
        <CodeBlock plain code={`stacksense dashboard               # http://127.0.0.1:5001\nstacksense dashboard --port 8080 --db-url postgresql://user:pass@host/stacksense`} />
        <p>On your own machine, local sign-in is enabled automatically. To let a team sign in with Google, set <code>STACKSENSE_GOOGLE_CLIENT_ID</code> and <code>STACKSENSE_GOOGLE_CLIENT_SECRET</code>.</p>

        <h2 id="providers">Providers</h2>
        <table>
          <thead><tr><th>Provider</th><th>Covers</th></tr></thead>
          <tbody>{PROVIDERS.map((p) => <tr key={p.name}><td>{p.name}</td><td>{p.models}</td></tr>)}</tbody>
        </table>

        <h2 id="multi">Multiple providers</h2>
        <p>One <code>StackSense</code> instance can watch several clients and break spend down by provider.</p>
        <CodeBlock code={`ss = StackSense()
oai = ss.monitor(openai.OpenAI())
claude = ss.monitor(anthropic.Anthropic())

ss.get_cost_breakdown()
# {'openai': 0.003, 'anthropic': 0.002}`} />

        <h2 id="decorator">Decorator</h2>
        <p>Track a function without wrapping a client. Works with <code>async</code> functions too.</p>
        <CodeBlock code={`import stacksense

@stacksense.track(provider="openai", model="gpt-4o")
def generate(prompt):
    return client.chat.completions.create(
        model="gpt-4o",
        messages=[{"role": "user", "content": prompt}],
    )`} />

        <h2 id="middleware">Middleware</h2>
        <p>Attribute AI calls to the web request that made them.</p>
        <CodeBlock title="FastAPI" code={`from stacksense.middleware import FastAPIMiddleware\n\napp.add_middleware(FastAPIMiddleware, stacksense=ss)`} />
        <CodeBlock title="Flask" code={`from stacksense.middleware import FlaskMiddleware\n\nFlaskMiddleware(app, stacksense=ss)`} />
        <CodeBlock title="Django settings.py" code={`MIDDLEWARE = [\n    ...,\n    "stacksense.middleware.DjangoMiddleware",\n]`} />

        <h2 id="tags">Tags</h2>
        <p>Attribute spend to a feature, route or customer. Every call tracked inside the block is stored with its tags; blocks nest and inner values win.</p>
        <CodeBlock code={`import stacksense

with stacksense.tags(feature="search", customer="acme"):
    client.chat.completions.create(model="gpt-4o", messages=messages)`} />
        <p>The <strong>Spend by tag</strong> panel on the Insights page groups cost, calls and errors by any tag key. Tags follow the current context, so they work across <code>async</code> code too.</p>
        <p>Tag calls with <code>customer=</code> and the <strong>Customers</strong> page shows month-to-date cost, projected month-end cost and cost per call for each customer. Enter a customer's monthly revenue to see their margin, and export the table as CSV for finance.</p>

        <h2 id="gateway">Local gateway</h2>
        <p>Track calls without changing code. The gateway is a small proxy on your machine: point the client's base URL at it and each call is priced and recorded, while the request and the streamed response pass through unchanged with your own API key.</p>
        <CodeBlock plain code={`pip install "stacksense[gateway]"
stacksense gateway --port 4000

export OPENAI_BASE_URL=http://localhost:4000/v1
export ANTHROPIC_BASE_URL=http://localhost:4000`} />
        <p>It tracks chat completions, responses, embeddings and Anthropic messages, streaming included. Tag a request with an <code>X-StackSense-Tags: feature=search,customer=acme</code> header. With <code>STACKSENSE_API_KEY</code> set, calls go to your stacksense.xyz dashboard like any SDK call.</p>
        <p>The gateway binds to <code>127.0.0.1</code> and has no auth of its own, so keep it off shared networks. In a local benchmark it added about 1 to 2.5 ms per call at the median.</p>

        <h2 id="savings">Savings finder</h2>
        <p>The Savings page takes each model you used, prices the same input and output tokens on a cheaper model from the same provider (for example <code>gpt-4o</code> to <code>gpt-4o-mini</code>, or <code>claude-sonnet-4</code> to <code>claude-3-5-haiku</code>) and scales the difference to a 30-day month.</p>
        <p>It compares list prices only. It does not judge answer quality, so roll a swap out to part of your traffic first.</p>

        <h2 id="budgets">Budgets and forecast</h2>
        <p>A budget is a monthly limit for one project and environment, or for all of them. It can alert you in Slack, block calls or switch them to a cheaper model. StackSense projects month-end spend as month-to-date spend plus the average daily spend of the last 7 days for each remaining day.</p>
        <table>
          <thead><tr><th>Status</th><th>Meaning</th></tr></thead>
          <tbody>
            <tr><td>On track</td><td>Below the warning threshold and not projected to exceed the limit</td></tr>
            <tr><td>Near limit</td><td>Month-to-date spend passed the warning threshold (80% by default)</td></tr>
            <tr><td>Will exceed</td><td>The projection is above the limit</td></tr>
            <tr><td>Over budget</td><td>Month-to-date spend already reached the limit</td></tr>
          </tbody>
        </table>

        <h3>Slack alerts</h3>
        <p>Save a Slack incoming webhook on the Budgets page. Each budget then posts once when month-to-date spend reaches its warning threshold and once when it passes the limit, every month. The webhook URL is stored encrypted and never shown again.</p>

        <h3>Block or switch models over the limit</h3>
        <p>Each budget has an action for when it is over its limit: <strong>Only alert</strong> (the default), <strong>Block calls</strong>, or <strong>Switch to a cheaper model</strong>. Blocking and switching happen in the SDK, so they need the hosted dashboard and an API key.</p>
        <CodeBlock code={`from stacksense import BudgetExceededError, StackSense
import openai

# STACKSENSE_API_KEY is set, as in the hosted setup above.
ss = StackSense(project_id="search-api", environment="production")
client = ss.monitor(openai.OpenAI())

try:
    client.chat.completions.create(model="gpt-4o", messages=messages)
except BudgetExceededError as error:
    # A budget covering search-api is over its limit and set to block.
    print(error)`} />
        <p>A switch only applies when the new model belongs to the same provider as the call, so a <code>gpt-4o-mini</code> fallback never reaches Anthropic. The SDK checks budget state in the background about once a minute and never makes a call wait for it. If StackSense can't be reached for five minutes, calls go through. Treat this as a guard against runaway spend, not a to-the-cent hard cap.</p>

        <h2 id="alerts">Alerts</h2>
        <CodeBlock code={`from stacksense.alerts import AlertManager, AlertRule

alerts = AlertManager(tracker=ss.tracker)
alerts.add_rule(AlertRule(name="Cost spike", metric="cost", threshold=5.0, window="1h"))
alerts.add_webhook("https://hooks.slack.com/services/...")
alerts.check()`} />

        <h2 id="export">Export</h2>
        <CodeBlock code={`from stacksense.exporters import Exporter

exporter = Exporter(ss.tracker)
exporter.to_csv("metrics.csv")
exporter.to_json("metrics.json")`} />

        <h2 id="cli">CLI</h2>
        <CodeBlock plain code={`stacksense status --timeframe 24h          # metrics summary
stacksense anomalies --timeframe 24h       # cost, latency and error spikes
stacksense dashboard                       # web dashboard
stacksense export csv -o out.csv
stacksense db init                         # create tables`} />

        <h2 id="config">Configuration</h2>
        <p>Everything is read from environment variables. SQLite is used when no database URL is set.</p>
        <table>
          <thead><tr><th>Variable</th><th>Default</th><th>Purpose</th></tr></thead>
          <tbody>
            <tr><td><code>STACKSENSE_API_KEY</code></td><td>none</td><td>Sends calls to your stacksense.xyz account</td></tr>
            <tr><td><code>STACKSENSE_API_URL</code></td><td>https://stacksense.xyz/v1</td><td>Where a self-hosted server receives events</td></tr>
            <tr><td><code>STACKSENSE_PROJECT_ID</code></td><td>default</td><td>Groups events by project</td></tr>
            <tr><td><code>STACKSENSE_ENVIRONMENT</code></td><td>production</td><td>Separates staging from production</td></tr>
            <tr><td><code>STACKSENSE_ENABLE_DB</code></td><td>true</td><td>Persist events to the database</td></tr>
            <tr><td><code>STACKSENSE_DB_URL</code></td><td>local SQLite</td><td>PostgreSQL or SQLite URL</td></tr>
            <tr><td><code>STACKSENSE_DEBUG</code></td><td>false</td><td>Log every tracked call</td></tr>
            <tr><td><code>STACKSENSE_AUTO_PRICES</code></td><td>true</td><td>Refresh model prices from stacksense.xyz once a day</td></tr>
          </tbody>
        </table>
      </article>
    </Root>
  );
}
