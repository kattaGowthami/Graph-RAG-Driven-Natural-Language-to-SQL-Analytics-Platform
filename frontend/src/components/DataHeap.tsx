import { useEffect, useRef } from "react";

/** The login picture: a heap of raw numbers. Five of them light up, rise out and line up as a clear answer. */

const PICKED = ["9,412", "7,380", "5,265", "3,918", "2,047"];
const SHARE = [1, 0.784, 0.559, 0.416, 0.217]; // the bars match the numbers
const START = [0.36, 0.66, 0.2, 0.52, 0.8]; // where each one lies in the heap
const MONO = "ui-monospace, Menlo, Consolas, 'DejaVu Sans Mono', monospace";
const RISE_MS = 1300;

/** Same heap on every visit. */
function randomizer(seed: number) {
  return () => {
    seed = (seed * 16807) % 2147483647;
    return seed / 2147483647;
  };
}

const ease = (t: number) => (t <= 0 ? 0 : t >= 1 ? 1 : 1 - (1 - t) ** 3);

function drawHeap(ctx: CanvasRenderingContext2D, w: number, h: number, top: number) {
  const rnd = randomizer(77);
  ctx.textAlign = "center";
  for (let y = top; y < h + 14; y += 13) {
    for (let x = -10; x < w + 20; x += 33) {
      const px = x + rnd() * 30;
      const py = y + rnd() * 12;
      const text = rnd() < 0.3 ? rnd().toFixed(2) : Math.floor(rnd() ** 2 * 99999).toLocaleString("en-US");
      const tilt = (rnd() - 0.5) * 1.3;
      const shade = rnd();
      const surface = top + (h - top) * 0.62 * (1 - Math.sin((Math.PI * Math.min(Math.max(px / w, 0), 1)) ** 1.02));
      if (py < surface) continue;
      const depth = (py - top) / (h - top);
      ctx.save();
      ctx.translate(px, py);
      ctx.rotate(tilt);
      ctx.font = `${12 + shade * 4}px ${MONO}`;
      ctx.fillStyle = `rgba(150, 176, 212, ${0.24 + shade * 0.4 - depth * 0.12})`;
      ctx.fillText(text, 0, 0);
      ctx.restore();
    }
  }
}

export default function DataHeap() {
  const box = useRef<HTMLDivElement>(null);
  const canvas = useRef<HTMLCanvasElement>(null);

  useEffect(() => {
    const el = canvas.current!;
    const ctx = el.getContext("2d");
    if (!ctx) return;
    const heap = document.createElement("canvas"); // drawn once, then copied into every frame
    let frame = 0;
    let w = 0;
    let h = 0;
    let top = 0;
    const started = performance.now();
    const still = window.matchMedia("(prefers-reduced-motion: reduce)").matches;

    function draw() {
      const t = still ? 1e6 : performance.now() - started;
      const ratio = window.devicePixelRatio || 1;
      ctx!.setTransform(ratio, 0, 0, ratio, 0, 0);
      ctx!.clearRect(0, 0, w, h);
      ctx!.drawImage(heap, 0, 0, w, h);

      const left = Math.min(Math.max(w * 0.092, 24), 72);
      const gap = Math.min(34, (top - 6) / PICKED.length);
      const size = Math.min(20, gap * 0.62);
      ctx!.textAlign = "right";
      ctx!.textBaseline = "middle";
      PICKED.forEach((text, i) => {
        const p = ease((t - 500 - i * 170) / RISE_MS);
        const x = w * START[i] + (left + size * 3.1 - w * START[i]) * p;
        const from = top + (h - top) * (0.34 + (i % 3) * 0.14);
        const y = from + (gap * (i + 0.5) - from) * p;
        ctx!.save();
        ctx!.translate(x, y);
        ctx!.rotate((i % 2 ? 0.5 : -0.4) * (1 - p));
        ctx!.font = `600 ${size}px ${MONO}`;
        ctx!.fillStyle = "#ffc933";
        ctx!.fillText(text, 0, 0);
        ctx!.restore();
        const grow = ease((t - 500 - i * 170 - RISE_MS * 0.8) / 700);
        const full = Math.min(w - left * 2 - size * 4, 430);
        ctx!.fillStyle = "#ffc933";
        ctx!.fillRect(left + size * 3.9, y - gap * 0.27, full * SHARE[i] * grow, gap * 0.54);
      });
      if (t < 4000) frame = requestAnimationFrame(draw);
    }

    const observer = new ResizeObserver(() => {
      if (!box.current) return; // the page is already closing
      const ratio = window.devicePixelRatio || 1;
      w = box.current.clientWidth;
      h = box.current.clientHeight;
      top = Math.min(h * 0.45, 180);
      for (const c of [el, heap]) {
        c.width = w * ratio;
        c.height = h * ratio;
      }
      const hc = heap.getContext("2d")!;
      hc.scale(ratio, ratio);
      drawHeap(hc, w, h, top + 14);
      cancelAnimationFrame(frame);
      draw();
    });
    observer.observe(box.current!);
    return () => {
      observer.disconnect();
      cancelAnimationFrame(frame);
    };
  }, []);

  return (
    <div className="heap" ref={box} role="img"
      aria-label="A heap of numbers. Five of them rise out and line up as a small bar chart.">
      <canvas ref={canvas} />
    </div>
  );
}
