import { useEffect, useRef, useState, type ReactNode } from "react";

// The landing walkthrough. A dithered sunrise stays pinned behind the page while chapters scroll
// over it, and each chapter changes the scene:
//   0  every falling pixel is an LLM call, and calls stack up into the mountain range
//   1  the range splits into bands, one per model, to show where spend goes
//   2  the tallest peak is shaved down, leaving a ghost of what a cheaper model saves
//   3  a budget line crosses the sky and anything above it turns coral
// Drawn at low resolution and scaled up with hard pixels, in the nature-poster palette.
const BLUE = [111, 168, 255];
const CORAL = [255, 86, 56];
const PAPER = [245, 245, 242];
const INK = [17, 18, 21];
const DEEP = [43, 58, 92];
const SKY_LINE = [98, 152, 238];
// Distant ranges fade toward the sky so the scene reads in depth.
const FAR = [178, 204, 255];
const FAR_LINE = [156, 188, 250];
const MID = [72, 106, 182];
// Scanline color of each model band in chapter 1, left to right.
const BANDS = [BLUE, CORAL, PAPER];
const BAYER = [0, 8, 2, 10, 12, 4, 14, 6, 3, 11, 1, 9, 15, 7, 13, 5].map((v) => (v + 0.5) / 16);

const ROWS = 260;
const MAX_CALLS = 260;
const BUDGET_HEIGHT = 0.36;
const PEAK = 0.7;

// Example call costs in dollars, drawn at random as pixels land. Not real traffic.
const SAMPLE_COSTS = [0.0096, 0.0081, 0.0003, 0.0002, 0.0017, 0.0051, 0.0008, 0.02];

function random(seed: number) {
  return () => {
    seed = (seed + 0x6d2b79f5) | 0;
    let t = Math.imul(seed ^ (seed >>> 15), 1 | seed);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

const bump = (u: number, at: number, width: number, height: number) => Math.exp(-((u - at) ** 2) / width) * height;
const smooth = (value: number, from: number, to: number) => {
  const t = Math.min(Math.max((value - from) / (to - from), 0), 1);
  return t * t * (3 - 2 * t);
};

// A soft background range: a few random bumps over a gentle base, wider than the screen so it can drift.
function backRange(cols: number, rand: () => number, base: number, height: number) {
  const peaks = Array.from({ length: 7 }, () => [rand(), 0.004 + rand() * 0.01, height * (0.4 + rand() * 0.6)]);
  return Array.from({ length: cols }, (_, x) => {
    const u = x / cols;
    return ROWS * (base + peaks.reduce((sum, [at, width, tall]) => sum + bump(u, at, width, tall), 0));
  });
}

function ridgeLine(cols: number, rand: () => number) {
  const knots = Array.from({ length: 40 }, rand);
  const noise = (u: number) => {
    const i = Math.floor(u * 38);
    const f = u * 38 - i;
    return knots[i] * (1 - f) + knots[i + 1] * f;
  };
  return Array.from({ length: cols }, (_, x) => {
    const u = x / cols;
    const height = 0.08 + bump(u, PEAK, 0.02, 0.42) + bump(u, 0.9, 0.01, 0.24) + bump(u, 0.42, 0.015, 0.18) + (noise(u) - 0.5) * 0.06;
    return ROWS * height;
  });
}

export function StoryScene({ hero, chapters, labels }: { hero: ReactNode; chapters: ReactNode[]; labels: string[] }) {
  const story = useRef<HTMLElement>(null);
  const [active, setActive] = useState(0);
  const canvas = useRef<HTMLCanvasElement>(null);
  const progress = useRef(0);
  const tally = useRef({ calls: 0, spend: 0 });
  const [counts, setCounts] = useState({ calls: 0, spend: 0 });

  useEffect(() => {
    const element = canvas.current;
    const section = story.current;
    const context = element?.getContext("2d");
    if (!element || !section || !context) return;
    const aspect = element.clientWidth / Math.max(element.clientHeight, 1);
    const cols = Math.max(160, Math.round(ROWS * aspect));
    element.width = cols;
    element.height = ROWS;
    const image = context.createImageData(cols, ROWS);
    const pixels = image.data;
    const rand = random(11);
    const base = ridgeLine(cols, rand);
    const far = backRange(cols * 2, rand, 0.16, 0.12);
    const mid = backRange(cols * 2, rand, 0.1, 0.16);
    let shown = 0;
    const stack = new Float32Array(cols);
    const calls: { x: number; y: number; speed: number }[] = [];
    const still = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    const budgetY = Math.round(ROWS * (1 - BUDGET_HEIGHT));
    let light = 0.25;
    let targetLight = 0.25;
    let frame = 0;
    const start = performance.now();

    const put = (x: number, y: number, [r, g, b]: number[]) => {
      const i = (y * cols + x) * 4;
      pixels[i] = r;
      pixels[i + 1] = g;
      pixels[i + 2] = b;
      pixels[i + 3] = 255;
    };

    const draw = (now: number) => {
      const time = (now - start) / 1000;
      // Ease toward the scroll position so stage changes glide instead of jumping.
      shown = still ? progress.current : shown + (progress.current - shown) * 0.08;
      const p = shown;
      // Moving through the story pulls the camera toward the range: near ground rises fastest.
      const nearLift = ROWS * 0.05 * p;
      const midLift = ROWS * 0.022 * p;
      const farLift = ROWS * 0.008 * p;
      const midShift = Math.round(cols * 0.05 * p);
      const farShift = Math.round(cols * 0.018 * p);
      const split = smooth(p, 0.5, 1.2);
      const shave = smooth(p, 1.5, 2.2);
      const budget = smooth(p, 2.3, 2.9);
      light += (targetLight - light) * 0.05;
      const horizon = ROWS * 0.78;
      // The sun rises over the first 20 seconds and keeps climbing as the reader scrolls.
      const sunY = ROWS * (0.74 - 0.22 * Math.min(time / 20, 1) - 0.08 * Math.min(p / 3, 1));
      const sunX = cols * 0.56;
      const sunR = ROWS * 0.1;

      for (let y = 0; y < ROWS; y++) {
        const scan = y % 3 === 2;
        for (let x = 0; x < cols; x++) {
          const threshold = BAYER[(y & 3) * 4 + (x & 3)];
          const u = x / cols;
          const full = base[x] + stack[x] + nearLift;
          const cut = 1 - 0.4 * shave * Math.exp(-((u - PEAK) ** 2) / 0.006);
          const top = ROWS - full * cut;
          if (y >= top) {
            // Mountain: snow near the ridge, coral on slopes facing the light, ink in shadow.
            const depth = (y - top) / (ROWS - top + 1);
            const left = base[Math.max(0, x - 6)] + stack[Math.max(0, x - 6)];
            const right = base[Math.min(cols - 1, x + 6)] + stack[Math.min(cols - 1, x + 6)];
            const facing = (u < light ? left - right : right - left) > 0;
            const streak = Math.sin(x * 0.35 + y * 0.9 + time * 0.6) * 0.5 + 0.5;
            const overBudget = budget > threshold && y < budgetY;
            if (depth < 0.08 + streak * 0.08 && threshold < 0.8) put(x, y, overBudget ? CORAL : PAPER);
            else if (overBudget && (scan || Math.sin(time * 4) > 0)) put(x, y, CORAL);
            else if (split > threshold && scan) put(x, y, BANDS[u < 0.55 ? 0 : u < 0.82 ? 1 : 2]);
            else if (facing && depth < 0.5 && streak * (1 - depth) * (1 - split) > threshold) put(x, y, CORAL);
            else put(x, y, scan ? DEEP : INK);
            continue;
          }
          // Ghost of the shaved peak: what moving these calls to a cheaper model saves.
          if (shave > 0 && y >= ROWS - full && threshold < 0.22 * shave) {
            put(x, y, PAPER);
            continue;
          }
          if (budget > 0 && (y === budgetY || y === budgetY + 1) && u < budget && x % 8 < 5) {
            put(x, y, INK);
            continue;
          }
          if (y >= ROWS - mid[x + midShift] - midLift) {
            put(x, y, scan ? DEEP : MID);
            continue;
          }
          if (y >= ROWS - far[x + farShift] - farLift) {
            put(x, y, scan ? FAR_LINE : FAR);
            continue;
          }
          const dx = x - sunX;
          const dy = y - sunY;
          if (dx * dx + dy * dy < sunR * sunR) {
            put(x, y, scan ? CORAL : PAPER);
            continue;
          }
          // Sky: calm blue with faint scanlines, warming to coral only near the horizon.
          const warmth = Math.max(0, Math.min(1, (y / horizon) ** 5 + Math.sin(x * 0.04 + time * 0.8) * 0.03));
          put(x, y, y > horizon * 0.5 && warmth > threshold ? CORAL : scan ? SKY_LINE : BLUE);
        }
      }

      if (!still) {
        // New calls fall from the top; each one that lands adds to the ridge below it.
        if (calls.length < MAX_CALLS) for (let n = 0; n < 3; n++) calls.push({ x: Math.floor(rand() * cols), y: 0, speed: 0.8 + rand() * 1.6 });
        for (let i = calls.length - 1; i >= 0; i--) {
          const call = calls[i];
          call.y += call.speed;
          const top = ROWS - (base[call.x] + stack[call.x] + nearLift);
          if (call.y >= top - 1) {
            for (let k = -2; k <= 2; k++) {
              const at = call.x + k;
              if (at >= 0 && at < cols) stack[at] += 1.1 * (1 - Math.abs(k) / 3);
            }
            tally.current.calls += 1;
            tally.current.spend += SAMPLE_COSTS[Math.floor(rand() * SAMPLE_COSTS.length)];
            calls.splice(i, 1);
            continue;
          }
          put(call.x, Math.floor(call.y), PAPER);
          if (call.y > 1) put(call.x, Math.floor(call.y) - 1, PAPER);
        }
        // Old spend settles slowly so the range keeps moving without filling the sky.
        for (let x = 0; x < cols; x++) stack[x] *= 0.998;
      }

      context.putImageData(image, 0, 0);
      if (!still) frame = requestAnimationFrame(draw);
    };

    const onScroll = () => {
      const box = section.getBoundingClientRect();
      progress.current = Math.min(Math.max(-box.top / window.innerHeight, 0), chapters.length);
      setActive(Math.min(Math.floor(progress.current + 0.5), chapters.length));
      if (still) requestAnimationFrame(draw);
    };
    const onMove = (event: PointerEvent) => {
      targetLight = Math.min(Math.max(event.clientX / window.innerWidth, 0), 1);
    };
    const counter = window.setInterval(() => setCounts({ ...tally.current }), 200);
    window.addEventListener("scroll", onScroll, { passive: true });
    window.addEventListener("pointermove", onMove);
    onScroll();
    frame = requestAnimationFrame(draw);
    return () => {
      cancelAnimationFrame(frame);
      window.clearInterval(counter);
      window.removeEventListener("scroll", onScroll);
      window.removeEventListener("pointermove", onMove);
    };
  }, [chapters.length]);

  return (
    <section ref={story} className="story">
      <div className="story-stage">
        <canvas ref={canvas} className="scene-canvas" aria-hidden="true" />
        <ol className="story-rail" aria-hidden="true">
          {labels.map((label, index) => (
            <li key={label} className={index === active ? "on" : index < active ? "done" : undefined}>
              <span>{String(index).padStart(2, "0")}</span>
              {label}
            </li>
          ))}
        </ol>
        <div className="container scene-meter" aria-hidden="true">
          <span>Calls <b>{counts.calls.toLocaleString()}</b></span>
          <span>Spend <b>${counts.spend.toFixed(4)}</b></span>
          <span className="faint-on">Each falling pixel is one example call</span>
        </div>
      </div>
      <div className="story-chapters">
        <div className="container story-hero">{hero}</div>
        {chapters.map((chapter, index) => (
          <div key={index} className={`container story-chapter${index + 1 === active ? " on" : ""}`}>{chapter}</div>
        ))}
      </div>
    </section>
  );
}
