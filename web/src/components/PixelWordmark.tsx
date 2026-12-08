import { useEffect, useRef } from "react";

// The footer's closing wordmark. "stacksense" is drawn from loose pixels, like the calls in the hero:
// they start scattered above and settle into the letters as the reader reaches the bottom of the
// page. Pixels near the pointer scatter away and drift back.
const COLS = 300;
const INK = [17, 18, 21];
const DEEP = [43, 58, 92];
const CORAL = [255, 86, 56];
const BLUE = [111, 168, 255];

function random(seed: number) {
  return () => {
    seed = (seed + 0x6d2b79f5) | 0;
    let t = Math.imul(seed ^ (seed >>> 15), 1 | seed);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

// Lay the word out in a scratch canvas and keep every pixel the letters cover.
function letterPixels(word: string) {
  const scratch = document.createElement("canvas");
  const context = scratch.getContext("2d")!;
  const size = 100;
  context.font = `800 ${size}px "Schibsted Grotesk", sans-serif`;
  context.letterSpacing = `${-0.04 * size}px`;
  // The trailing letter spacing is negative, so add it back to fit the last letter exactly.
  const width = context.measureText(word).width + 0.04 * size;
  const scale = COLS / width;
  const rows = Math.ceil(size * 0.82 * scale) + 2;
  scratch.width = COLS;
  scratch.height = rows;
  context.font = `800 ${size * scale}px "Schibsted Grotesk", sans-serif`;
  context.letterSpacing = `${-0.04 * size * scale}px`;
  context.textBaseline = "alphabetic";
  context.fillText(word, 0, rows - 2 - size * 0.02 * scale);
  const data = context.getImageData(0, 0, COLS, rows).data;
  const points: [number, number][] = [];
  for (let y = 0; y < rows; y++) for (let x = 0; x < COLS; x++) if (data[(y * COLS + x) * 4 + 3] > 128) points.push([x, y]);
  return { points, rows };
}

export function PixelWordmark({ word = "stacksense" }: { word?: string }) {
  const canvas = useRef<HTMLCanvasElement>(null);

  useEffect(() => {
    const element = canvas.current;
    const context = element?.getContext("2d");
    if (!element || !context) return;
    let frame = 0;
    let stopped = false;
    let cleanup = () => {};

    document.fonts.ready.then(() => {
      if (stopped) return;
      const { points, rows } = letterPixels(word);
      element.width = COLS;
      element.height = rows;
      const image = context.createImageData(COLS, rows);
      const pixels = image.data;
      const rand = random(21);
      const count = points.length;
      const tx = new Float32Array(count);
      const ty = new Float32Array(count);
      const sx = new Float32Array(count);
      const sy = new Float32Array(count);
      const x = new Float32Array(count);
      const y = new Float32Array(count);
      const vx = new Float32Array(count);
      const vy = new Float32Array(count);
      const delay = new Float32Array(count);
      const tint = new Uint8Array(count);
      points.forEach(([px, py], i) => {
        tx[i] = px;
        ty[i] = py;
        sx[i] = px + (rand() - 0.5) * 60;
        sy[i] = -rows * (0.3 + rand() * 1.4);
        x[i] = sx[i];
        y[i] = sy[i];
        // Letters fill left to right, with some scatter so it reads as pixels arriving, not a wipe.
        delay[i] = (px / COLS) * 0.45 + rand() * 0.2;
        tint[i] = rand() < 0.04 ? 1 : rand() < 0.025 ? 2 : 0;
      });

      const still = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
      let progress = still ? 1 : 0;
      let pointer: { x: number; y: number } | null = null;
      let visible = false;

      const draw = (now: number) => {
        pixels.fill(0);
        const blink = Math.floor(now / 400);
        for (let i = 0; i < count; i++) {
          const t = Math.min(Math.max((progress - delay[i]) / 0.35, 0), 1);
          const ease = 1 - (1 - t) ** 3;
          const goalX = sx[i] + (tx[i] - sx[i]) * ease;
          const goalY = sy[i] + (ty[i] - sy[i]) * ease;
          if (still) {
            x[i] = goalX;
            y[i] = goalY;
          } else {
            vx[i] += (goalX - x[i]) * 0.08;
            vy[i] += (goalY - y[i]) * 0.08;
            if (pointer) {
              const dx = x[i] - pointer.x;
              const dy = y[i] - pointer.y;
              const distance = dx * dx + dy * dy;
              if (distance < 220) {
                const push = (220 - distance) / 220;
                vx[i] += (dx / Math.sqrt(distance + 0.01)) * push * 2.4;
                vy[i] += (dy / Math.sqrt(distance + 0.01)) * push * 2.4;
              }
            }
            vx[i] *= 0.72;
            vy[i] *= 0.72;
            x[i] += vx[i];
            y[i] += vy[i];
          }
          const px = Math.round(x[i]);
          const py = Math.round(y[i]);
          if (px < 0 || px >= COLS || py < 0 || py >= rows) continue;
          const settled = Math.abs(px - tx[i]) < 1 && Math.abs(py - ty[i]) < 1;
          const color = !settled ? CORAL : tint[i] === 1 && (blink + i) % 7 === 0 ? CORAL : tint[i] === 2 ? BLUE : py % 3 === 2 ? DEEP : INK;
          const at = (py * COLS + px) * 4;
          pixels[at] = color[0];
          pixels[at + 1] = color[1];
          pixels[at + 2] = color[2];
          pixels[at + 3] = 255;
        }
        context.putImageData(image, 0, 0);
        if (visible && !still) frame = requestAnimationFrame(draw);
      };

      const onScroll = () => {
        const box = element.getBoundingClientRect();
        // Fully assembled once the reader reaches the bottom of the page, just under the wordmark.
        progress = Math.min(Math.max((window.innerHeight - box.top) / (box.height + 40), 0), 1);
        if (still) draw(0);
      };
      const onMove = (event: PointerEvent) => {
        const box = element.getBoundingClientRect();
        pointer = { x: ((event.clientX - box.left) / box.width) * COLS, y: ((event.clientY - box.top) / box.height) * rows };
      };
      const onLeave = () => {
        pointer = null;
      };
      const observer = new IntersectionObserver(([entry]) => {
        const was = visible;
        visible = entry.isIntersecting;
        if (visible && !was) frame = requestAnimationFrame(draw);
        if (!visible) cancelAnimationFrame(frame);
      });
      observer.observe(element);
      window.addEventListener("scroll", onScroll, { passive: true });
      element.addEventListener("pointermove", onMove);
      element.addEventListener("pointerleave", onLeave);
      onScroll();
      draw(0);
      cleanup = () => {
        observer.disconnect();
        window.removeEventListener("scroll", onScroll);
        element.removeEventListener("pointermove", onMove);
        element.removeEventListener("pointerleave", onLeave);
      };
    });

    return () => {
      stopped = true;
      cancelAnimationFrame(frame);
      cleanup();
    };
  }, [word]);

  return <canvas ref={canvas} className="pixel-wordmark" aria-hidden="true" />;
}
