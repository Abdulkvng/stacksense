import { Link } from "react-router-dom";
import { InstallCommand } from "../../components/CodeBlock";
import { DitherMountain } from "../../components/DitherMountain";
import { Reveal, useScrollVar } from "../../components/Motion";
import { StoryScene } from "../../components/StoryScene";
import { SetupShowcase } from "../../components/SetupShowcase";
import { GITHUB } from "../../components/SiteLayout";

const FLOW = [
  { title: "Your app calls the model", body: "Through the same client object, with the same arguments. Nothing is routed through StackSense.", tone: "ink" },
  { title: "The provider answers", body: "The response comes back to your code unchanged, at the same speed.", tone: "blue" },
  { title: "StackSense reads the usage", body: "Tokens, latency and errors are read off the response and priced for that model.", tone: "coral" },
  { title: "One row in your database", body: "SQLite by default or your own Postgres. The dashboard reads from there.", tone: "paper" },
];

// Every provider name StackSense().monitor() can report (stacksense/core/client.py).
const PROVIDERS = [
  "OpenAI", "Anthropic", "Google Gemini", "Azure OpenAI", "AWS Bedrock", "xAI Grok",
  "Mistral", "Cohere", "DeepSeek", "Moonshot Kimi", "Qwen", "Zhipu GLM",
  "MiniMax", "Groq", "Cerebras", "SambaNova", "Together", "Fireworks",
  "OpenRouter", "DeepInfra", "Novita", "Hyperbolic", "Nebius", "Lambda",
  "NVIDIA NIM", "Baseten", "SiliconFlow", "Vercel AI Gateway", "Cloudflare", "Hugging Face",
  "LiteLLM", "Ollama", "Perplexity", "AI21", "Writer", "Voyage",
  "Replicate", "ElevenLabs", "Pinecone",
];

const FACTS: [string, string][] = [
  [String(PROVIDERS.length), "providers"],
  ["4,500+", "model prices, synced from public lists"],
  ["2", "lines to set up"],
  ["0", "proxies in the request path"],
  ["MIT", "licensed, open source"],
];

// Example calls for the moving strip under the hero. Prices are illustrative, not quotes.
const FEED: [string, string, string, string, string?][] = [
  ["openai/gpt-5.5", "1.1K", "$0.0130", "834ms", "swap"],
  ["anthropic/claude-sonnet-5-5", "956", "$0.0040", "1.07s"],
  ["openai/gpt-5.4-mini", "712", "$0.0013", "412ms"],
  ["google/gemini-3.8-flash", "2.2K", "$0.0026", "610ms"],
  ["xai/grok-4.7", "2.9K", "$0.0078", "1.43s", "slow"],
  ["anthropic/claude-haiku-5-5", "2.4K", "$0.0004", "754ms"],
  ["deepseek/deepseek-v4-pro", "1.3K", "$0.0025", "690ms"],
];

const CHAPTERS = [
  { code: "01 / WHERE IT GOES", title: "Split spend by model.", body: "Every call is priced the moment it returns, so you see which model, feature and customer the money goes to." },
  { code: "02 / CUT WASTE", title: "Shave the tallest peak.", body: "StackSense prices your real token usage on cheaper models and ranks the swaps by what they save each month." },
  { code: "03 / BUDGETS", title: "Know before you cross the line.", body: "It projects month-end spend from the last seven days and tells you the day a budget will break." },
];

export function Home() {
  useScrollVar();
  return (
    <main className="landing">
      <StoryScene
        labels={["Track", "Split", "Cut", "Budget"]}
        hero={
          <>
            <h1 className="display">Every LLM call costs something. See all of it.</h1>
            <p className="lede">Open-source cost monitoring for {PROVIDERS.length} providers. It runs on your own database and tells you what to cut.</p>
            <div className="hero-actions">
              <Link to="/login" className="btn btn-primary btn-xl">Start for free</Link>
              <InstallCommand />
            </div>
            <p className="story-cue">Scroll to follow the calls</p>
          </>
        }
        chapters={CHAPTERS.map((chapter) => (
          <div className="chapter-card">
            <span className="spec">{chapter.code}</span>
            <h2>{chapter.title}</h2>
            <p>{chapter.body}</p>
          </div>
        ))}
      />

      <div className="feed-strip" aria-label="Example calls">
        <div className="feed-track">
          {[...FEED, ...FEED].map(([model, tokens, cost, latency, flag], index) => (
            <span key={index} aria-hidden={index >= FEED.length} className={flag ? `feed-${flag}` : undefined}>
              <b>{model}</b> {tokens} tok · {cost} · {latency}{flag === "slow" ? " · slow" : flag === "swap" ? " · cheaper model available" : ""}
            </span>
          ))}
        </div>
      </div>

      <section className="band">
        <div className="container section">
          <Reveal className="product-shot">
            <img src="/shots/overview.png" alt="StackSense overview: spend this month, projected month-end, spend over time and suggested actions" loading="lazy" />
          </Reveal>
        </div>
      </section>

      <section className="band">
        <div className="container section">
          <Reveal><SetupShowcase /></Reveal>
        </div>
      </section>

      <section className="band flow-band">
        <div className="container section">
          <Reveal>
            <span className="spec">HOW IT WORKS</span>
            <h2 className="headline">Your requests never leave their path.</h2>
          </Reveal>
          <ol className="flow">
            {FLOW.map((step, index) => (
              <Reveal key={step.title} delay={index * 90} className={`flow-step tone-${step.tone}`}>
                <span className="spec">{String(index + 1).padStart(2, "0")}</span>
                <h3>{step.title}</h3>
                <p>{step.body}</p>
              </Reveal>
            ))}
          </ol>
        </div>
      </section>

      <section className="band">
        <div className="container section providers">
          <Reveal>
            <span className="spec">PROVIDERS</span>
            <h2 className="headline">{PROVIDERS.length} providers, priced per call.</h2>
            <p className="lede">The provider is detected from the client you pass in, including OpenAI clients pointed at another host with <code>base_url</code>. Calls to models without a known price are still counted, at $0.</p>
            <p className="providers-also"><span className="spec">PRICES KEEP THEMSELVES CURRENT</span> Over 4,500 model prices are synced from LiteLLM's price list and OpenRouter. Installed SDKs fetch the latest list once a day, so new models are priced without an upgrade.</p>
          </Reveal>
          <Reveal delay={100}>
            <ul className="provider-grid">
              {PROVIDERS.map((name) => <li key={name}>{name}</li>)}
              <li className="provider-ask"><a href={`${GITHUB}/issues`} target="_blank" rel="noreferrer">Need another? Open an issue ↗</a></li>
            </ul>
          </Reveal>
        </div>
      </section>

      <section className="facts">
        <div className="container facts-row">
          {FACTS.map(([value, label]) => (
            <div key={label}><b>{value}</b><span>{label}</span></div>
          ))}
        </div>
      </section>

      <section className="finale">
        <div className="container finale-copy">
          <Reveal><h2 className="display">Stop paying for lines you don't need.</h2></Reveal>
          <Reveal delay={100}>
            <div className="hero-actions">
              <Link to="/docs" className="btn btn-primary btn-xl">Read the quickstart</Link>
              <Link to="/login" className="btn btn-xl">Open the dashboard</Link>
            </div>
          </Reveal>
        </div>
        <DitherMountain kind="dawn" seed={3} glow={0.6} field="coral" cols={1100} rows={380} className="finale-art" live />
      </section>
    </main>
  );
}
