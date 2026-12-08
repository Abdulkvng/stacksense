import { useEffect, useMemo, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";

export interface Command {
  label: string;
  hint?: string;
  run: () => void;
}

// Cmd-K opens a filterable list of pages and actions. "?" shows the keyboard shortcuts.
// "g" followed by a letter jumps straight to a page, the way Linear and GitHub do it.
export function CommandMenu({ commands, jumps }: { commands: Command[]; jumps: Record<string, string> }) {
  const navigate = useNavigate();
  const [open, setOpen] = useState<"menu" | "help" | null>(null);
  const [query, setQuery] = useState("");
  const [active, setActive] = useState(0);
  const input = useRef<HTMLInputElement>(null);

  useEffect(() => {
    let pendingG = 0;
    const onKey = (event: KeyboardEvent) => {
      if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === "k") {
        event.preventDefault();
        setOpen((value) => (value === "menu" ? null : "menu"));
        return;
      }
      if (event.key === "Escape") return setOpen(null);
      const target = event.target as HTMLElement;
      if (target.closest("input, textarea, select, [contenteditable]") || event.metaKey || event.ctrlKey || event.altKey) return;
      if (event.key === "?") return setOpen((value) => (value === "help" ? null : "help"));
      if (event.key === "g") {
        pendingG = Date.now();
        return;
      }
      if (Date.now() - pendingG < 1000 && jumps[event.key]) {
        pendingG = 0;
        navigate(jumps[event.key]);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [jumps, navigate]);

  useEffect(() => {
    if (open === "menu") {
      setQuery("");
      setActive(0);
      input.current?.focus();
    }
  }, [open]);

  const matches = useMemo(() => {
    const needle = query.trim().toLowerCase();
    return needle ? commands.filter((command) => command.label.toLowerCase().includes(needle)) : commands;
  }, [commands, query]);

  if (!open) return null;

  const run = (command?: Command) => {
    if (!command) return;
    setOpen(null);
    command.run();
  };

  return (
    <div className="overlay" onMouseDown={() => setOpen(null)}>
      <div className="palette" role="dialog" aria-modal="true" onMouseDown={(event) => event.stopPropagation()}>
        {open === "menu" ? (
          <>
            <input
              ref={input}
              className="palette-input"
              placeholder="Jump to a page or change the range…"
              value={query}
              onChange={(event) => {
                setQuery(event.target.value);
                setActive(0);
              }}
              onKeyDown={(event) => {
                if (event.key === "ArrowDown") setActive((index) => Math.min(index + 1, matches.length - 1));
                else if (event.key === "ArrowUp") setActive((index) => Math.max(index - 1, 0));
                else if (event.key === "Enter") run(matches[active]);
                else return;
                event.preventDefault();
              }}
            />
            <ul className="palette-list">
              {matches.map((command, index) => (
                <li key={command.label} className={index === active ? "active" : ""} onMouseEnter={() => setActive(index)} onClick={() => run(command)}>
                  <span>{command.label}</span>
                  {command.hint && <kbd>{command.hint}</kbd>}
                </li>
              ))}
              {!matches.length && <li className="faint">Nothing matches “{query}”</li>}
            </ul>
          </>
        ) : (
          <div className="shortcuts">
            <h3>Keyboard shortcuts</h3>
            <dl>
              <dt><kbd>⌘</kbd><kbd>K</kbd></dt><dd>Command menu</dd>
              {commands.filter((command) => command.hint).map((command) => (
                <div key={command.label} style={{ display: "contents" }}>
                  <dt>{command.hint!.split(" ").map((key) => <kbd key={key}>{key}</kbd>)}</dt>
                  <dd>{command.label}</dd>
                </div>
              ))}
              <dt><kbd>?</kbd></dt><dd>This list</dd>
              <dt><kbd>Esc</kbd></dt><dd>Close</dd>
            </dl>
          </div>
        )}
      </div>
    </div>
  );
}
