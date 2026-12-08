import { useEffect, useRef } from "react";

// Scanline-dithered landscapes after the NT nature posters. Like the posters, each scene sits on a
// solid color field: snow near the ridge, ink in shadow, and the opposite accent where light hits.
// Each scene comes from a fixed seed so it looks the same on every load. When it scrolls into
// view the scanlines draw in from the top, the way the poster videos build their image. A live
// scene keeps moving after that: example calls fall onto the ridge and a band of light sweeps the slopes.
const FIELDS = {
  blue: { ground: "#6fa8ff", snow: "#f5f5f2", shade: "#111215", lit: "#ff5638" },
  coral: { ground: "#ff5638", snow: "#f5f5f2", shade: "#111215", lit: "#6fa8ff" },
};

export type SceneKind = "summit" | "peaks" | "range" | "valley" | "dawn";

function random(seed: number) {
  return () => {
    seed = (seed + 0x6d2b79f5) | 0;
    let t = Math.imul(seed ^ (seed >>> 15), 1 | seed);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

// Smooth 1D noise: random values at integer points, eased in between.
function noise1d(count: number, rand: () => number) {
  const knots = Array.from({ length: count + 2 }, rand);
  return (x: number) => {
    const i = Math.floor(x);
    const f = x - i;
    const t = f * f * (3 - 2 * f);
    return knots[i] * (1 - t) + knots[i + 1] * t;
  };
}

const bump = (u: number, at: number, width: number, height: number) => Math.exp(-((u - at) ** 2) / width) * height;

// Silhouette height (0 to 1) at u across the scene, before noise.
const SHAPES: Record<SceneKind, (u: number) => number> = {
  summit: (u) => 0.08 + bump(u, 0.68, 0.025, 0.86) + bump(u, 0.9, 0.012, 0.5) + bump(u, 0.3, 0.03, 0.26),
  peaks: (u) => 0.1 + bump(u, 0.38, 0.03, 0.78) + bump(u, 0.74, 0.02, 0.42),
  range: (u) => 0.18 + bump(u, 0.12, 0.01, 0.38) + bump(u, 0.36, 0.008, 0.5) + bump(u, 0.6, 0.012, 0.34) + bump(u, 0.86, 0.01, 0.46),
  valley: (u) => 0.12 + bump(u, 0, 0.05, 0.7) + bump(u, 1, 0.06, 0.62),
  dawn: (u) => 0.08 + bump(u, 0.5, 0.06, 0.55) + bump(u, 0.2, 0.02, 0.22) + bump(u, 0.82, 0.02, 0.28),
};

type Scanline = { y: number; snow: number[]; ice: number[]; glow: number[] };

function render(kind: SceneKind, cols: number, rows: number, seed: number, glow: number) {
  const rand = random(seed);
  const coarse = noise1d(14, rand);
  const fine = noise1d(90, rand);
  const grain = noise1d(400, rand);
  const streak = noise1d(2400, rand);
  const ridge = Array.from({ length: cols }, (_, x) => {
    const u = x / cols;
    const height = SHAPES[kind](u) + (coarse(u * 13) - 0.5) * 0.14 + (fine(u * 89) - 0.5) * 0.06 + (grain(u * 399) - 0.5) * 0.015;
    return rows * (1 - Math.min(height, 0.97));
  });

  // One list of pixels per scanline, so the reveal can draw a few lines per frame.
  const lines: Scanline[] = [];
  for (let y = 0; y < rows; y += 3) {
    const line: Scanline = { y, snow: [], ice: [], glow: [] };
    for (let x = 0; x < cols; x++) {
      const top = ridge[x];
      if (y < top) continue;
      const depth = (y - top) / (rows - top + 1);
      // Slopes facing left catch the first light in diagonal streaks; the rest stay in ice-blue shadow.
      const facing = ridge[Math.max(0, x - 40)] - ridge[Math.min(cols - 1, x + 40)];
      const gully = streak((x * 0.35 + y * 0.6) * 0.5);
      const lit = facing > 0 ? gully > 1 - glow && depth < 0.7 : gully > 0.78 && depth < 0.3;
      const density = (lit ? 1.05 : 0.85) - depth * 1.05;
      if (rand() > density + (streak(y * 2.3 + x * 0.05) - 0.5) * 0.7) continue;
      if (lit) line.glow.push(x);
      else if (depth < 0.18 + gully * 0.25) line.snow.push(x);
      else line.ice.push(x);
    }
    lines.push(line);
  }
  return { lines, ridge };
}

const rgb = (hex: string) => [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16));

export function DitherMountain({
  kind = "peaks",
  seed = 7,
  glow = 0.7,
  field = "blue",
  cols = 900,
  rows = 460,
  className = "",
  live = false,
}: {
  kind?: SceneKind;
  seed?: number;
  // Share of left-facing slope lit by the accent, 0 to 1.
  glow?: number;
  field?: keyof typeof FIELDS;
  cols?: number;
  rows?: number;
  className?: string;
  live?: boolean;
}) {
  const canvas = useRef<HTMLCanvasElement>(null);

  useEffect(() => {
    const element = canvas.current;
    const context = element?.getContext("2d");
    if (!element || !context) return;
    element.width = cols;
    element.height = rows;
    const colors = FIELDS[field];
    context.fillStyle = colors.ground;
    context.fillRect(0, 0, cols, rows);
    const { lines, ridge } = render(kind, cols, rows, seed, glow);
    const drawLine = (line: Scanline) => {
      context.fillStyle = colors.snow;
      for (const x of line.snow) context.fillRect(x, line.y, 1, 1);
      context.fillStyle = colors.shade;
      for (const x of line.ice) context.fillRect(x, line.y, 1, 1);
      context.fillStyle = colors.lit;
      for (const x of line.glow) context.fillRect(x, line.y, 1, 1);
    };

    if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) {
      lines.forEach(drawLine);
      return;
    }
    let frame = 0;
    let next = 0;
    let visible = false;
    let base: ImageData | null = null;
    const work = context.createImageData(cols, rows);
    const pixels = work.data;
    const snow = rgb(colors.snow);
    const lit = rgb(colors.lit);
    const litPixels = lines.flatMap((line) => line.glow.map((x) => [x, line.y]));
    const calls: { x: number; y: number; speed: number }[] = [];
    const landed: { x: number; age: number }[] = [];
    const rand = random(seed + 1);
    const put = (x: number, y: number, [r, g, b]: number[]) => {
      if (y < 0 || y >= rows) return;
      const i = (y * cols + x) * 4;
      pixels[i] = r;
      pixels[i + 1] = g;
      pixels[i + 2] = b;
    };

    const animate = (now: number) => {
      if (!base) return;
      pixels.set(base.data);
      // The light band crosses the whole range every 9 seconds; lit slopes inside it flash to snow.
      const band = ((now / 9000) % 1.4 - 0.2) * cols;
      for (const [x, y] of litPixels) if (Math.abs(x - band) < cols * 0.07) put(x, y, snow);
      if (calls.length < 90) calls.push({ x: Math.floor(rand() * cols), y: 0, speed: 1 + rand() * 2.5 });
      for (let i = calls.length - 1; i >= 0; i--) {
        const call = calls[i];
        call.y += call.speed;
        if (call.y >= ridge[call.x]) {
          landed.push({ x: call.x, age: 0 });
          calls.splice(i, 1);
          continue;
        }
        for (let k = 0; k < 4; k++) { put(call.x, Math.floor(call.y) - k, snow); if (call.x + 1 < cols) put(call.x + 1, Math.floor(call.y) - k, snow); }
      }
      // Each landing leaves a short coral mark on the ridge.
      for (let i = landed.length - 1; i >= 0; i--) {
        const mark = landed[i];
        const top = Math.floor(ridge[mark.x]);
        for (let k = -1; k <= 1; k++) if (mark.x + k >= 0 && mark.x + k < cols) put(mark.x + k, top - 1, lit);
        if (++mark.age > 24) landed.splice(i, 1);
      }
      context.putImageData(work, 0, 0);
      if (visible) frame = requestAnimationFrame(animate);
    };
    const step = () => {
      const end = Math.min(next + 3, lines.length);
      for (; next < end; next++) drawLine(lines[next]);
      if (next < lines.length) frame = requestAnimationFrame(step);
      else if (live) {
        base = context.getImageData(0, 0, cols, rows);
        if (visible) frame = requestAnimationFrame(animate);
      }
    };
    const observer = new IntersectionObserver(([entry]) => {
      const wasVisible = visible;
      visible = entry.isIntersecting;
      if (!visible) {
        // Pause the live loop offscreen; a reveal in progress finishes on its own.
        if (base) cancelAnimationFrame(frame);
        return;
      }
      if (next === 0) frame = requestAnimationFrame(step);
      else if (base && !wasVisible) frame = requestAnimationFrame(animate);
      if (!live) observer.disconnect();
    }, { threshold: 0.1 });
    observer.observe(element);
    return () => {
      observer.disconnect();
      cancelAnimationFrame(frame);
    };
  }, [kind, seed, glow, field, cols, rows, live]);

  return <canvas ref={canvas} className={`dither ${className}`} aria-hidden="true" style={{ aspectRatio: `${cols} / ${rows}` }} />;
}
