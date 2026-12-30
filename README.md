<p align="center">
  <a href="https://stacksense.xyz">
    <img src="https://raw.githubusercontent.com/Abdulkvng/stacksense/main/docs/assets/banner.png" alt="StackSense: every LLM call costs something. See all of it." width="100%">
  </a>
</p>

<p align="center">
  <strong>Monitor LLM costs, token usage, and latency across 39 AI providers — in two lines of Python.</strong>
</p>

<p align="center">
  <a href="https://pypi.org/project/stacksense/"><img src="https://img.shields.io/pypi/v/stacksense.svg?style=flat&labelColor=111215&color=ff5638" alt="PyPI"></a>
  &nbsp;
  <a href="https://pypi.org/project/stacksense/"><img src="https://img.shields.io/pypi/dm/stacksense?style=flat&labelColor=111215&color=ff5638" alt="Downloads"></a>
  &nbsp;
  <a href="https://github.com/Abdulkvng/stacksense/blob/main/LICENSE"><img src="https://img.shields.io/badge/license-MIT-blue?style=flat&labelColor=111215&color=ff5638" alt="License"></a>
  &nbsp;
  <a href="https://pypi.org/project/stacksense/"><img src="https://img.shields.io/pypi/pyversions/stacksense?style=flat&labelColor=111215&color=ff5638" alt="Python"></a>
  &nbsp;
  <img src="https://komarev.com/ghpvc/?username=Abdulkvng&repo=stacksense&label=views&color=6fa8ff&style=flat" alt="Views">
</p>

<p align="center">
  <a href="https://stacksense.xyz"><b>Website</b></a>&nbsp;&nbsp;&bull;&nbsp;&nbsp;
  <a href="https://stacksense.xyz/docs"><b>Docs</b></a>&nbsp;&nbsp;&bull;&nbsp;&nbsp;
  <a href="https://stacksense.xyz/login"><b>Dashboard</b></a>
</p>

<p align="center">
  <a href="#quickstart">Quickstart</a>&nbsp;&nbsp;&bull;&nbsp;&nbsp;
  <a href="#supported-providers">Providers</a>&nbsp;&nbsp;&bull;&nbsp;&nbsp;
  <a href="#features">Features</a>&nbsp;&nbsp;&bull;&nbsp;&nbsp;
  <a href="#framework-middleware">Middleware</a>&nbsp;&nbsp;&bull;&nbsp;&nbsp;
  <a href="#configuration">Config</a>&nbsp;&nbsp;&bull;&nbsp;&nbsp;
  <a href="#contributing">Contributing</a>
</p>

<br>

**StackSense** is a Python library for tracking LLM costs, token usage, and API latency across OpenAI, Anthropic, Gemini, Groq, and 35 more providers. It wraps your existing AI clients — no new infrastructure, no code changes to your business logic, no agents to run. Add one line, get full observability.

<br>

## Why Track LLM Costs?

You're shipping AI features. Costs are invisible until the invoice hits.

```
Month 1    $12        "No big deal."
Month 3    $480       "Wait, what?"
Month 5    $2,100     "Which call is doing this??"
```

StackSense wraps your existing AI clients and tracks every call — tokens, latency, cost — with **zero config** and **zero code changes** to your business logic.

<br>

## Quickstart

```bash
pip install stacksense                  # SDK and CLI
pip install "stacksense[dashboard]"     # adds the web dashboard
```

```python
from stacksense import StackSense
import openai

ss = StackSense()
client = ss.monitor(openai.OpenAI())

# Use client exactly as before — every call is now tracked
response = client.chat.completions.create(
    model="gpt-4o",
    messages=[{"role": "user", "content": "Hello!"}]
)

print(ss.get_metrics())
# {'total_calls': 1, 'total_tokens': 28, 'total_cost': 0.0004, ...}
```

That's it. No dashboards to configure. No agents to deploy. Just `monitor()` and go.

### See it on stacksense.xyz

Sign in at [stacksense.xyz](https://stacksense.xyz/login), create a key under **API keys**, and set it where your app runs. The code above stays the same:

```bash
export STACKSENSE_API_KEY=ss_live_...
```

Calls are sent to your account in the background, in batches. Prompts and responses are never sent. Prefer to keep everything on your own machine? Skip the key and run `stacksense dashboard`.

<br>

## Supported Providers

Pass any supported client to `ss.monitor()` — the provider is auto-detected.

<table>
  <tr>
    <td><strong>OpenAI</strong><br><sub>GPT-4o &bull; o1 &bull; o3 &bull; Embeddings</sub></td>
    <td><strong>Anthropic</strong><br><sub>Opus 4 &bull; Sonnet 4 &bull; Haiku</sub></td>
    <td><strong>Google</strong><br><sub>Gemini 2.0 Flash &bull; 1.5 Pro</sub></td>
    <td><strong>Mistral</strong><br><sub>Large &bull; Small &bull; Codestral</sub></td>
  </tr>
  <tr>
    <td><strong>Cohere</strong><br><sub>Command R/R+ &bull; Embed v4</sub></td>
    <td><strong>DeepSeek</strong><br><sub>Chat &bull; Reasoner</sub></td>
    <td><strong>AI21 Labs</strong><br><sub>Jamba 1.5 Large/Mini</sub></td>
    <td><strong>Together AI</strong><br><sub>Llama 3.1 &bull; Mixtral</sub></td>
  </tr>
  <tr>
    <td><strong>Groq</strong><br><sub>Llama 3.3 &bull; Mixtral &bull; Gemma2</sub></td>
    <td><strong>Perplexity</strong><br><sub>Sonar Pro &bull; Reasoning</sub></td>
    <td><strong>Replicate</strong><br><sub>Llama &bull; SDXL &bull; any model</sub></td>
    <td><strong>ElevenLabs</strong><br><sub>Voice models &bull; per-character</sub></td>
  </tr>
  <tr>
    <td><strong>Pinecone</strong><br><sub>Vector ops &bull; per-query</sub></td>
    <td colspan="3"><sub>More coming — <a href="https://github.com/Abdulkvng/stacksense/issues">request a provider</a></sub></td>
  </tr>
</table>

<br>

## Features

### Multi-Provider Cost Breakdown

Track spend across providers from a single `StackSense` instance.

```python
ss = StackSense()

oai = ss.monitor(openai.OpenAI())
claude = ss.monitor(anthropic.Anthropic())

oai.chat.completions.create(model="gpt-4o", messages=[...])
claude.messages.create(model="claude-sonnet-4-20250514", messages=[...])

ss.get_cost_breakdown()
# {'openai': 0.003, 'anthropic': 0.002}
```

### Decorator API

Track any function without wrapping a client:

```python
import stacksense

@stacksense.track(provider="openai", model="gpt-4o")
def generate(prompt):
    return client.chat.completions.create(
        model="gpt-4o",
        messages=[{"role": "user", "content": prompt}]
    )
```

Works with `async` functions too.

### Cost by Feature

Tag calls to see spend per feature, route or customer in the dashboard:

```python
import stacksense

with stacksense.tags(feature="search", customer="acme"):
    client.chat.completions.create(model="gpt-4o", messages=[...])
```

The dashboard also prices your real token usage on cheaper models (**Savings**) and projects month-end spend against per-project budgets (**Budgets**).

### Alerts & Webhooks

Get notified when costs spike.

```python
from stacksense.alerts import AlertManager, AlertRule

alerts = AlertManager(tracker=ss.tracker)
alerts.add_rule(AlertRule(
    name="Cost spike",
    metric="cost",
    threshold=5.0,
    window="1h",
))
alerts.add_webhook("https://hooks.slack.com/services/...")
alerts.check()
```

### Export

```python
from stacksense.exporters import Exporter

exporter = Exporter(ss.tracker)
exporter.to_csv("metrics.csv")
exporter.to_json("metrics.json")
```

<br>

## Framework Middleware

Drop-in middleware for popular frameworks — automatically tracks all AI calls per request.

<table>
<tr>
<td width="33%">

**FastAPI**

```python
from stacksense.middleware import (
    FastAPIMiddleware
)

app.add_middleware(
    FastAPIMiddleware,
    stacksense=ss
)
```

</td>
<td width="33%">

**Flask**

```python
from stacksense.middleware import (
    FlaskMiddleware
)

FlaskMiddleware(app, stacksense=ss)
```

</td>
<td width="33%">

**Django**

```python
# settings.py
MIDDLEWARE = [
    ...,
    'stacksense.middleware'
    '.DjangoMiddleware',
]
```

</td>
</tr>
</table>

<br>

## Local Gateway

Track calls without touching your code. The gateway is a small proxy on your machine: point your client's base URL at it and every call is priced and recorded, while requests and streams pass through unchanged with your own API key.

```bash
pip install "stacksense[gateway]"
stacksense gateway --port 4000

export OPENAI_BASE_URL=http://localhost:4000/v1
export ANTHROPIC_BASE_URL=http://localhost:4000
python your_app.py
```

- Tracks `/v1/chat/completions`, `/v1/responses`, `/v1/embeddings` and Anthropic `/v1/messages`, streaming included. Other paths are forwarded untracked.
- Add `X-StackSense-Tags: feature=search,customer=acme` to a request to tag it.
- Streaming chat completions get `stream_options.include_usage` so their tokens are counted; turn that off with `--no-usage-injection`.
- `--openai-upstream` sends OpenAI-style traffic to any compatible API instead of api.openai.com.
- It binds to 127.0.0.1 and has no auth of its own, so don't expose it on a shared network.
- In a local benchmark it added about 1 to 2.5 ms per call at the median.

<br>

## CLI

```bash
stacksense status              # View current metrics
stacksense dashboard           # Launch web dashboard (needs stacksense[dashboard])
stacksense gateway             # Local tracking proxy (needs stacksense[gateway])
stacksense export csv -o out.csv
stacksense db init             # Initialize database
```

<br>

## Configuration

SQLite by default — zero config. PostgreSQL for production:

```bash
pip install "stacksense[postgresql]"
```

```bash
STACKSENSE_PROJECT_ID=my-project
STACKSENSE_ENABLE_DB=true
STACKSENSE_DB_URL=postgresql://user:pass@host:5432/stacksense
STACKSENSE_ENVIRONMENT=production
STACKSENSE_DEBUG=false
STACKSENSE_API_KEY=ss_live_...        # send to your stacksense.xyz account
STACKSENSE_API_URL=https://...        # or to your own server's /v1
```

<br>

## OSS vs Enterprise

`pip install stacksense` ships only the open-source SDK, dashboard, and database helpers.

The local gateway and budget enforcement are part of the open-source package. Routing, governance and other team features live in a separate private add-on and are not included in the OSS wheel or source distribution.

Local repo layout:

- `stacksense/` — open-source package published to PyPI
- `tests/` — OSS test suite
- `enterprise/` — private local add-on workspace, kept out of the OSS git history

<br>

## Contributing

```bash
git clone https://github.com/Abdulkvng/stacksense.git
cd stacksense
pip install -e ".[dev]"
pytest tests/ -v
```

To build a release, run `make build`. It builds the React app in `web/`, copies it into `stacksense/dashboard/webapp/` so the wheel ships the dashboard UI, and writes the wheel and sdist to `dist/`. `make check-install` does the same build into a temp dir, installs it into a fresh venv and checks the CLI, event tracking and dashboard from outside the repo.

PRs welcome. Please open an issue first for large changes.

<br>

<p align="center">
  <sub>MIT License &copy; 2025 StackSense Contributors &middot; Built by <a href="https://kvng.dev/">Abdulrahman Sadiq</a></sub>
</p>
