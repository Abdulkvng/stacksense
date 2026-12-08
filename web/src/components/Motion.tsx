import { useEffect, useRef, useState, type ReactNode } from "react";

const reducedMotion = () => window.matchMedia("(prefers-reduced-motion: reduce)").matches;

// Calls back once, the first time the element scrolls into view.
function useInView<T extends Element>(onEnter: () => void) {
  const ref = useRef<T>(null);
  useEffect(() => {
    const element = ref.current;
    if (!element) return;
    const observer = new IntersectionObserver(([entry]) => {
      if (!entry.isIntersecting) return;
      observer.disconnect();
      onEnter();
    }, { threshold: 0.2 });
    observer.observe(element);
    return () => observer.disconnect();
    // onEnter is only read on the first intersection.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  return ref;
}

// Fades and lifts its children in when they scroll into view. `delay` staggers siblings.
export function Reveal({ children, delay = 0, className = "" }: { children: ReactNode; delay?: number; className?: string }) {
  const [shown, setShown] = useState(false);
  const ref = useInView<HTMLDivElement>(() => setShown(true));
  return (
    <div ref={ref} className={`reveal ${shown ? "in" : ""} ${className}`} style={{ transitionDelay: `${delay}ms` }}>
      {children}
    </div>
  );
}

// Counts a figure like "$12.52/mo" or "Dec 18" up from zero, keeping the text around the number.
export function CountUp({ value, duration = 1200 }: { value: string; duration?: number }) {
  const match = value.match(/^(\D*)(\d+(?:\.\d+)?)(.*)$/);
  const [text, setText] = useState(match ? `${match[1]}${(0).toFixed(decimals(match[2]))}${match[3]}` : value);
  const ref = useInView<HTMLSpanElement>(() => {
    if (!match || reducedMotion()) return setText(value);
    const [, before, number, after] = match;
    const target = Number(number);
    const start = performance.now();
    const tick = (now: number) => {
      const t = Math.min((now - start) / duration, 1);
      const eased = 1 - (1 - t) ** 3;
      setText(`${before}${(target * eased).toFixed(decimals(number))}${after}`);
      if (t < 1) requestAnimationFrame(tick);
    };
    requestAnimationFrame(tick);
  });
  return <span ref={ref}>{text}</span>;
}

const decimals = (number: string) => number.split(".")[1]?.length ?? 0;

// Sets --scroll (pixels scrolled) on the root so CSS can move layers at different speeds.
export function useScrollVar() {
  useEffect(() => {
    if (reducedMotion()) return;
    let frame = 0;
    const update = () => {
      frame = 0;
      document.documentElement.style.setProperty("--scroll", String(window.scrollY));
    };
    const onScroll = () => {
      if (!frame) frame = requestAnimationFrame(update);
    };
    update();
    window.addEventListener("scroll", onScroll, { passive: true });
    return () => {
      window.removeEventListener("scroll", onScroll);
      cancelAnimationFrame(frame);
      document.documentElement.style.removeProperty("--scroll");
    };
  }, []);
}
