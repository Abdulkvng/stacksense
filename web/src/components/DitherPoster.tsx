import { useEffect, useRef } from "react";

// A photo redrawn as an ordered dither in two or three flat colours, like the
// nature palette posters it is modelled on. Brightness picks the colour, so the
// palette runs from the darkest tone to the lightest. The top of the picture
// dissolves into the first colour, leaving the poster's empty sky.

const BAYER = [0, 8, 2, 10, 12, 4, 14, 6, 3, 11, 1, 9, 15, 7, 13, 5].map((n) => (n + 0.5) / 16);

interface Props {
  src: string;
  palette: string[];
  cols?: number;
  rows?: number;
  // Which part of the photo to keep when cropping to the poster's shape (0 to 1).
  focusX?: number;
  focusY?: number;
  // Use the photo's darks as the light colour, for subjects shot on a dark background.
  invert?: boolean;
  // Lift or sink the whole picture before it is dithered.
  gain?: number;
  // Share of the height, from the top, that fades into the first colour.
  sky?: number;
  // Pushes tones away from the middle so the subject reads as shapes, not grain.
  contrast?: number;
  className?: string;
}

function hexToRgb(hex: string): [number, number, number] {
  const n = parseInt(hex.slice(1), 16);
  return [(n >> 16) & 255, (n >> 8) & 255, n & 255];
}

export function DitherPoster({
  src, palette, cols = 150, rows = 344, focusX = 0.5, focusY = 0.5, invert = false, gain = 1, sky = 0.3, contrast = 1.5, className = "",
}: Props) {
  const canvasRef = useRef<HTMLCanvasElement>(null);

  useEffect(() => {
    const canvas = canvasRef.current;
    const context = canvas?.getContext("2d");
    if (!canvas || !context) return;
    canvas.width = cols;
    canvas.height = rows;

    const colors = palette.map(hexToRgb);
    const steps = colors.length - 1;
    // The picture is sampled a little taller than the canvas so it can drift.
    const drift = Math.round(rows * 0.08);
    const sampleRows = rows + drift;
    let light: Float32Array | null = null;
    let frame = 0;
    let visible = false;
    let started = 0;
    const still = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    const image = context.createImageData(cols, rows);

    const draw = (time: number) => {
      if (!light) return;
      const seconds = (time - started) / 1000;
      const offset = still ? 0 : Math.round(((Math.sin(seconds / 9) + 1) / 2) * drift);
      const fade = rows * sky;
      const pixels = image.data;
      for (let y = 0; y < rows; y++) {
        const toSky = y < fade ? (y / fade) ** 1.6 : 1;
        for (let x = 0; x < cols; x++) {
          let v = light[(y + offset) * cols + x];
          if (!still) v += 0.025 * Math.sin(y * 0.09 + x * 0.03 - seconds * 1.4);
          v *= toSky;
          const level = Math.min(Math.max(v, 0), 1) * steps;
          const base = Math.floor(level);
          const pick = Math.min(base + (level - base > BAYER[(y & 3) * 4 + (x & 3)] ? 1 : 0), steps);
          const [r, g, b] = colors[pick];
          const i = (y * cols + x) * 4;
          pixels[i] = r;
          pixels[i + 1] = g;
          pixels[i + 2] = b;
          pixels[i + 3] = 255;
        }
      }
      context.putImageData(image, 0, 0);
    };

    const loop = (time: number) => {
      draw(time);
      frame = visible && !still ? requestAnimationFrame(loop) : 0;
    };

    const photo = new Image();
    photo.onload = () => {
      // Crop the photo to the poster's shape around the focus point, then read brightness per cell.
      const target = cols / sampleRows;
      const ratio = photo.width / photo.height;
      const cropW = ratio > target ? photo.height * target : photo.width;
      const cropH = ratio > target ? photo.height : photo.width / target;
      const sx = (photo.width - cropW) * focusX;
      const sy = (photo.height - cropH) * focusY;
      const scratch = document.createElement("canvas");
      scratch.width = cols;
      scratch.height = sampleRows;
      const read = scratch.getContext("2d", { willReadFrequently: true })!;
      read.drawImage(photo, sx, sy, cropW, cropH, 0, 0, cols, sampleRows);
      const data = read.getImageData(0, 0, cols, sampleRows).data;
      light = new Float32Array(cols * sampleRows);
      for (let i = 0; i < light.length; i++) {
        const lum = (0.2126 * data[i * 4] + 0.7152 * data[i * 4 + 1] + 0.0722 * data[i * 4 + 2]) / 255;
        const tone = (invert ? 1 - lum : lum) * gain;
        light[i] = Math.min(Math.max((tone - 0.5) * contrast + 0.5, 0), 1);
      }
      started = performance.now();
      draw(started);
      if (visible && !still && !frame) frame = requestAnimationFrame(loop);
    };
    photo.src = src;

    // Only animate while the poster is on screen.
    const observer = new IntersectionObserver(([entry]) => {
      visible = entry.isIntersecting;
      if (visible && light && !still && !frame) frame = requestAnimationFrame(loop);
    });
    observer.observe(canvas);

    return () => {
      observer.disconnect();
      cancelAnimationFrame(frame);
    };
  }, [src, palette, cols, rows, focusX, focusY, invert, gain, sky, contrast]);

  return <canvas ref={canvasRef} className={`dither-poster ${className}`} aria-hidden="true" />;
}
