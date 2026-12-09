import { useEffect, useRef, useState } from "react";

const STEP_MS = 5000;

// Screenshots of the real dashboard with demo data, captured at 1440x810.
// `box` is the sidebar link's position in the shot as [left, top, width, height] percentages.
const PAGES = [
  { id: "overview", label: "Overview", box: [0.83, 13.21, 14.93, 3.95] },
  { id: "requests", label: "Requests", box: [0.83, 17.28, 14.93, 3.95] },
  { id: "insights", label: "Insights", box: [0.83, 21.36, 14.93, 3.95] },
  { id: "customers", label: "Customers", box: [0.83, 25.43, 14.93, 3.95] },
  { id: "savings", label: "Savings", box: [0.83, 34.07, 14.93, 3.95] },
  { id: "budgets", label: "Budgets", box: [0.83, 38.15, 14.93, 3.95] },
  { id: "billed", label: "Billed spend", box: [0.83, 42.22, 14.93, 3.95] },
];

export function DashboardTour() {
  const frame = useRef<HTMLDivElement>(null);
  const [active, setActive] = useState(0);
  const [round, setRound] = useState(0); // bumped on click so the timer and progress bar restart
  const [visible, setVisible] = useState(false);
  const autoplay = visible && !window.matchMedia("(prefers-reduced-motion: reduce)").matches;

  useEffect(() => {
    const node = frame.current;
    if (!node) return;
    const observer = new IntersectionObserver(([entry]) => setVisible(entry.isIntersecting), { threshold: 0.4 });
    observer.observe(node);
    return () => observer.disconnect();
  }, []);

  useEffect(() => {
    if (!autoplay) return;
    const timer = window.setTimeout(() => setActive((index) => (index + 1) % PAGES.length), STEP_MS);
    return () => window.clearTimeout(timer);
  }, [autoplay, active, round]);

  return (
    <div className="tour">
      <p className="spec tour-hint">Demo data · click the sidebar to switch pages</p>
      <div className="product-shot tour-frame" ref={frame}>
        {PAGES.map((page, index) => (
          <img
            key={page.id}
            src={`/shots/tour/${page.id}.webp`}
            alt={index === active ? `StackSense ${page.label} page` : ""}
            aria-hidden={index !== active}
            className={index === active ? "is-active" : undefined}
            loading={index === 0 ? "eager" : "lazy"}
            width={2880}
            height={1620}
          />
        ))}
        <nav aria-label="Dashboard pages">
          {PAGES.map((page, index) => {
            const [left, top, width, height] = page.box;
            return (
              <button
                key={page.id}
                type="button"
                className="tour-link"
                style={{ left: `${left}%`, top: `${top}%`, width: `${width}%`, height: `${height}%` }}
                aria-label={page.label}
                aria-current={index === active ? "page" : undefined}
                onClick={() => { setActive(index); setRound((value) => value + 1); }}
              >
                {index === active && autoplay && <span key={round} className="tour-progress" />}
              </button>
            );
          })}
        </nav>
      </div>
    </div>
  );
}
