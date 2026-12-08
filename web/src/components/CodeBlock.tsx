import { useState, type ReactNode } from "react";
import { Check, Copy } from "lucide-react";

const TOKEN = /(#[^\n]*|"(?:[^"\\\n]|\\.)*"|'(?:[^'\\\n]|\\.)*'|\b(?:from|import|def|return|async|await|with|as|for|in|if|else|export|pip)\b|\b\d+(?:\.\d+)?\b)/g;

function highlight(code: string): ReactNode[] {
  return code.split(TOKEN).map((part, index) => {
    if (index % 2 === 0) return part;
    const kind = part.startsWith("#") ? "c" : /^["']/.test(part) ? "s" : /^\d/.test(part) ? "n" : "k";
    return <span key={index} className={`tok-${kind}`}>{part}</span>;
  });
}

export function useCopy(text: string) {
  const [copied, setCopied] = useState(false);
  const copy = async () => {
    await navigator.clipboard.writeText(text);
    setCopied(true);
    setTimeout(() => setCopied(false), 1500);
  };
  return { copied, copy };
}

export function CodeBlock({ code, title, plain = false }: { code: string; title?: string; plain?: boolean }) {
  const { copied, copy } = useCopy(code);
  return (
    <div className="code">
      {title && <div className="code-title">{title}</div>}
      <button className="copy" onClick={copy} aria-label="Copy code">{copied ? <Check /> : <Copy />}</button>
      <pre><code>{plain ? code : highlight(code)}</code></pre>
    </div>
  );
}

export function InstallCommand({ command = "pip install stacksense" }: { command?: string }) {
  const { copied, copy } = useCopy(command);
  return (
    <div className="install-cmd">
      <span>$</span>
      {command}
      <button onClick={copy} aria-label="Copy install command">{copied ? <Check /> : <Copy />}</button>
    </div>
  );
}
