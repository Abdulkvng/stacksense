import { useEffect, useState } from "react";
import { CodeBlock } from "./CodeBlock";

// Setup on the landing page: three steps on the left, and an editor on the right with one tab per
// client and the line StackSense logs for each call when debug is on.
const CLIENTS = [
  {
    name: "OpenAI",
    code: `import openai
from stacksense import StackSense

ss = StackSense(debug=True)
client = ss.monitor(openai.OpenAI())

client.chat.completions.create(
    model="gpt-5.4-mini",
    messages=messages,
)`,
    log: "Tracked openai call: gpt-5.4-mini | Tokens: 712 | Cost: $0.0013 | Latency: 412.00ms",
  },
  {
    name: "Anthropic",
    code: `import anthropic
from stacksense import StackSense

ss = StackSense(debug=True)
client = ss.monitor(anthropic.Anthropic())

client.messages.create(
    model="claude-sonnet-5-5",
    max_tokens=512,
    messages=messages,
)`,
    log: "Tracked anthropic call: claude-sonnet-5-5 | Tokens: 956 | Cost: $0.0040 | Latency: 1070.00ms",
  },
  {
    name: "Gemini",
    code: `from google import genai
from stacksense import StackSense

ss = StackSense(debug=True)
client = ss.monitor(genai.Client())

client.models.generate_content(
    model="gemini-3.8-flash",
    contents=prompt,
)`,
    log: "Tracked google call: gemini-3.8-flash | Tokens: 2210 | Cost: $0.0026 | Latency: 610.00ms",
  },
];

const STEPS = [
  { title: "Install", body: "One package from PyPI. Python 3.9 and up.", code: "pip install stacksense" },
  { title: "Wrap your client", body: "monitor() returns the same client, so the rest of your code stays as it is.", code: "client = ss.monitor(openai.OpenAI())" },
  { title: "Open the dashboard", body: "Spend, savings and budgets from your own database.", code: "stacksense dashboard" },
];

// Types the log line out a few characters at a time, like a terminal.
function useTyped(text: string) {
  const [length, setLength] = useState(0);
  useEffect(() => {
    if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) {
      setLength(text.length);
      return;
    }
    setLength(0);
    const timer = window.setInterval(() => {
      setLength((value) => {
        if (value >= text.length) window.clearInterval(timer);
        return Math.min(value + 3, text.length);
      });
    }, 30);
    return () => window.clearInterval(timer);
  }, [text]);
  return text.slice(0, length);
}

export function SetupShowcase() {
  const [active, setActive] = useState(0);
  const client = CLIENTS[active];
  const typed = useTyped(client.log);

  return (
    <div className="setup-grid">
      <div>
        <span className="spec">SETUP</span>
        <h2 className="headline">Two lines of code. No proxy.</h2>
        <p className="lede">
          StackSense wraps the client you already use. Requests go straight to the provider, and StackSense reads the token
          usage off each response and prices it.
        </p>
        <ol className="steps">
          {STEPS.map((step, index) => (
            <li key={step.title}>
              <span className="step-number">{String(index + 1).padStart(2, "0")}</span>
              <div>
                <h3>{step.title}</h3>
                <p>{step.body}</p>
                <code>{step.code}</code>
              </div>
            </li>
          ))}
        </ol>
      </div>

      <div className="editor">
        <div className="editor-bar">
          <span className="editor-dots" aria-hidden="true"><i /><i /><i /></span>
          <div className="editor-tabs" role="tablist" aria-label="Client">
            {CLIENTS.map((item, index) => (
              <button key={item.name} role="tab" aria-selected={index === active} className={index === active ? "on" : undefined} onClick={() => setActive(index)}>
                {item.name}
              </button>
            ))}
          </div>
          <span className="editor-file">app.py</span>
        </div>
        <div className="code-light"><CodeBlock code={client.code} /></div>
        <div className="editor-log" aria-label="Example log output">
          <span className="editor-log-label">DEBUG LOG · EXAMPLE</span>
          <p>
            {typed}
            <span className="caret" aria-hidden="true" />
          </p>
        </div>
      </div>
    </div>
  );
}
