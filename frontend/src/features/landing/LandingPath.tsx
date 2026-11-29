"use client";

import React, { useRef, useState } from "react";
import { cx } from "@/components/ui";
import { FIGURES } from "@/features/landing/figures";
import { prefersReducedMotion, useIsoLayoutEffect } from "@/features/landing/motion";

const STAGES = [
  {
    title: "Your data",
    body: "Upload a CSV, Excel or Parquet file, or connect PostgreSQL, MySQL, BigQuery, Stripe and more.",
  },
  {
    title: "A read-only copy",
    body: "Ledgerline imports a snapshot and works on that copy. Your source is never written to.",
  },
  {
    title: "What the numbers mean",
    body: "You approve how revenue, orders and refunds are counted. Answers use those definitions first.",
  },
  {
    title: "A checked answer",
    body: "Every figure is matched to the rows it came from. Anything that doesn't add up is flagged.",
  },
] as const;

const ANSWER = FIGURES[0];

interface Point {
  x: number;
  y: number;
}

interface Mote {
  /** Where along its trip the dot starts, 0..1. */
  phase: number;
  /** Trips per second. */
  speed: number;
  /** Sideways distance from the line, in px. */
  lane: number;
  wobble: number;
}

/**
 * The stream itself, outside React: dots travelling along one line through the stage markers to the answer. Scroll
 * decides how far the stream has got (`setReach`); the dots keep flowing only while the section is on screen, and
 * not at all with reduced motion, when they are drawn once, spread along the whole line.
 */
function createStream(
  wrap: HTMLElement,
  canvas: HTMLCanvasElement,
  anchors: () => Point[],
  /** Told how many points the stream has reached, whenever that changes, so the stages light as the dots arrive. */
  onReached: (count: number) => void,
) {
  const ctx = canvas.getContext("2d");
  const still = prefersReducedMotion();
  let width = 0;
  let height = 0;
  let path: Point[] = [];
  let lengths: number[] = [];
  let total = 0;
  let reach = still ? 1 : 0;
  let reachTo = reach;
  let frame = 0;
  let visible = false;
  let ink = "17,17,17";
  let reached = -1;
  const motes: Mote[] = Array.from({ length: 200 }, () => ({
    phase: Math.random(),
    speed: 0.05 + Math.random() * 0.07,
    lane: (Math.random() + Math.random() + Math.random() - 1.5) * 7,
    wobble: Math.random() * Math.PI * 2,
  }));

  const readInk = () => {
    const value = getComputedStyle(document.documentElement).getPropertyValue("--ink").trim();
    if (value) ink = value.split(/\s+/).join(",");
  };

  /** How many of the points the stream has passed, from where it has actually got to (not where it is heading). */
  const report = () => {
    if (!total) return;
    const count = lengths.filter((d) => d <= reach * total + 0.5).length;
    if (count !== reached) {
      reached = count;
      onReached(count);
    }
  };

  const measure = () => {
    const box = wrap.getBoundingClientRect();
    width = box.width;
    height = box.height;
    const ratio = Math.min(window.devicePixelRatio || 1, 2);
    canvas.width = Math.round(width * ratio);
    canvas.height = Math.round(height * ratio);
    ctx?.setTransform(ratio, 0, 0, ratio, 0, 0);
    path = anchors();
    lengths = [0];
    for (let i = 1; i < path.length; i++) {
      lengths.push(lengths[i - 1] + Math.hypot(path[i].x - path[i - 1].x, path[i].y - path[i - 1].y));
    }
    total = lengths[lengths.length - 1] || 0;
    report();
  };

  /** The point `distance` px along the path, and the direction of the path there. */
  const at = (distance: number) => {
    let i = 1;
    while (i < lengths.length - 1 && lengths[i] < distance) i++;
    const a = path[i - 1];
    const b = path[i];
    const span = lengths[i] - lengths[i - 1] || 1;
    const t = Math.min(1, Math.max(0, (distance - lengths[i - 1]) / span));
    const dx = (b.x - a.x) / span;
    const dy = (b.y - a.y) / span;
    return { x: a.x + (b.x - a.x) * t, y: a.y + (b.y - a.y) * t, nx: -dy, ny: dx };
  };

  const draw = (now: number) => {
    if (!ctx || path.length < 2) return;
    ctx.clearRect(0, 0, width, height);
    const end = reach * total;
    // The line: faint all the way, firmer where the stream has already been.
    ctx.lineWidth = 1;
    ctx.strokeStyle = `rgba(${ink},0.18)`;
    ctx.beginPath();
    ctx.moveTo(path[0].x, path[0].y);
    for (const p of path.slice(1)) ctx.lineTo(p.x, p.y);
    ctx.stroke();
    if (end > 0) {
      ctx.strokeStyle = `rgba(${ink},0.55)`;
      ctx.beginPath();
      ctx.moveTo(path[0].x, path[0].y);
      for (let i = 1; i < path.length; i++) {
        if (lengths[i] <= end) ctx.lineTo(path[i].x, path[i].y);
        else {
          const p = at(end);
          ctx.lineTo(p.x, p.y);
          break;
        }
      }
      ctx.stroke();
    }
    if (end < 4) return;
    const seconds = now / 1000;
    for (const mote of motes) {
      const trip = still ? mote.phase : (mote.phase + seconds * mote.speed) % 1;
      const distance = trip * end;
      const p = at(distance);
      const sway = still ? 0 : Math.sin(seconds * 1.6 + mote.wobble) * 1.5;
      const x = p.x + p.nx * (mote.lane + sway);
      const y = p.y + p.ny * (mote.lane + sway);
      // Fade in as they leave the source and out as they reach the front of the stream (or the answer).
      const alpha = Math.min(1, trip / 0.06) * Math.min(1, (1 - trip) / 0.12);
      ctx.fillStyle = `rgba(${ink},${(0.2 + 0.7 * alpha).toFixed(3)})`;
      ctx.fillRect(x - 1.1, y - 1.1, 2.2, 2.2);
    }
  };

  const loop = (now: number) => {
    reach += (reachTo - reach) * 0.08;
    report();
    draw(now);
    frame = visible ? window.requestAnimationFrame(loop) : 0;
  };

  const start = () => {
    if (still) {
      draw(0);
      return;
    }
    if (!frame && visible) frame = window.requestAnimationFrame(loop);
  };

  readInk();
  measure();
  draw(0);

  const resizeWatch = new ResizeObserver(() => {
    measure();
    if (still || !frame) draw(performance.now());
  });
  resizeWatch.observe(wrap);
  const themeWatch = new MutationObserver(() => {
    readInk();
    if (still || !frame) draw(performance.now());
  });
  themeWatch.observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme"] });
  const viewWatch = new IntersectionObserver(([entry]) => {
    visible = entry.isIntersecting;
    start();
  });
  viewWatch.observe(wrap);

  return {
    setReach(next: number) {
      reachTo = still ? 1 : next;
      if (still) draw(0);
      // Off screen the loop isn't running, so jump straight there: it is out of sight anyway.
      if (!visible) {
        reach = reachTo;
        report();
      }
    },
    destroy() {
      window.cancelAnimationFrame(frame);
      resizeWatch.disconnect();
      themeWatch.disconnect();
      viewWatch.disconnect();
    },
  };
}

/**
 * "How it works" as one path instead of three boxes: a line runs from your data through the stages to a checked
 * answer, and dots (the same rows as the hero's cloud) stream along it. Scrolling decides how far the stream has
 * got: each stage lights as the stream reaches it, and the answer's figure firms up when it arrives.
 *
 * Wide screens draw the path across the page, with the stages in four columns under it; phones draw it down the
 * left edge, beside the stages. Everything is rendered lit and readable first; only once the script knows the
 * section is below the fold (and motion is allowed) does it dim the stages so scrolling can light them, so nothing
 * flickers and nothing is missing without the script.
 */
export function LandingPath() {
  const wrapRef = useRef<HTMLDivElement>(null);
  const canvasRef = useRef<HTMLCanvasElement>(null);
  // One point per stage, then the answer's: the path runs through all five.
  const markerRefs = useRef<(HTMLSpanElement | null)[]>([]);
  const [lit, setLit] = useState(STAGES.length + 1);

  useIsoLayoutEffect(() => {
    const wrap = wrapRef.current;
    const canvas = canvasRef.current;
    if (!wrap || !canvas) return;

    const anchors = (): Point[] => {
      const box = wrap.getBoundingClientRect();
      return markerRefs.current
        .filter((el): el is HTMLSpanElement => el !== null)
        .map((el) => {
          const r = el.getBoundingClientRect();
          return { x: r.left + r.width / 2 - box.left, y: r.top + r.height / 2 - box.top };
        });
    };

    // Everything is rendered lit first (readable without the script). Below the fold, with motion allowed, the
    // stages wait for the stream; above it, or with reduced motion, they stay lit.
    const startsBelow = !prefersReducedMotion() && wrap.getBoundingClientRect().top >= window.innerHeight * 0.92;
    const stream = createStream(wrap, canvas, anchors, (count) => {
      if (startsBelow) setLit(count);
    });
    if (prefersReducedMotion()) return () => stream.destroy();

    let ticking = false;
    const update = () => {
      ticking = false;
      const box = wrap.getBoundingClientRect();
      const vh = window.innerHeight;
      // 0 when the top of the path reaches three quarters of the way down the window, 1 once the whole of it has
      // scrolled about a tenth of a window past that point.
      const progress = Math.min(1, Math.max(0, (vh * 0.75 - box.top) / (box.height + vh * 0.1)));
      stream.setReach(progress);
    };
    const onScroll = () => {
      if (!ticking) {
        ticking = true;
        window.requestAnimationFrame(update);
      }
    };
    update();
    window.addEventListener("scroll", onScroll, { passive: true });
    window.addEventListener("resize", onScroll);
    return () => {
      window.removeEventListener("scroll", onScroll);
      window.removeEventListener("resize", onScroll);
      stream.destroy();
    };
  }, []);

  const marker = (i: number, on: boolean) => (
    <span
      ref={(el) => {
        markerRefs.current[i] = el;
      }}
      aria-hidden="true"
      // On the left edge on phones and tablets; on the line above the text from 1024px.
      className={cx(
        "absolute -left-9 top-1 block h-3 w-3 rounded-full border transition-colors duration-300 lg:left-0 lg:top-[-1.75rem] lg:-translate-y-1/2",
        on ? "border-ink bg-ink" : "border-ink/30 bg-canvas",
      )}
    />
  );
  const answerLit = lit > STAGES.length;

  return (
    <div ref={wrapRef} className="relative mt-12">
      <canvas ref={canvasRef} aria-hidden="true" className="pointer-events-none absolute inset-0 h-full w-full" />
      <ol className="relative grid gap-9 pl-9 lg:grid-cols-[repeat(4,minmax(0,1fr))_minmax(0,0.85fr)] lg:gap-8 lg:pl-0 lg:pt-14">
        {STAGES.map((stage, i) => {
          const on = i < lit;
          return (
            <li key={stage.title} className="relative">
              {marker(i, on)}
              <p className={cx("text-xs font-medium uppercase tracking-[0.14em] transition-colors duration-300", on ? "text-ink" : "text-secondary")}>
                0{i + 1}
              </p>
              <h3 className={cx("mt-2 text-[17px] font-semibold leading-snug transition-colors duration-300", on ? "text-ink" : "text-secondary")}>
                {stage.title}
              </h3>
              <p className="mt-2 text-md leading-relaxed text-body">{stage.body}</p>
            </li>
          );
        })}
        {/* Where the stream arrives: the figure of the hero's first answer, firm once the stream reaches it. */}
        <li className="relative">
          {marker(STAGES.length, answerLit)}
          <p className={cx("text-xs font-medium uppercase tracking-[0.14em] transition-colors duration-300", answerLit ? "text-ink" : "text-secondary")}>
            Answer
          </p>
          <p
            className={cx(
              "mt-2 font-display text-[44px] font-[360] leading-none tracking-[-0.02em] text-ink tabular-nums transition-opacity duration-500",
              answerLit ? "opacity-100" : "opacity-30",
            )}
          >
            {ANSWER.text}
          </p>
          <p className="mt-2 text-sm leading-snug text-secondary">{ANSWER.caption}</p>
        </li>
      </ol>
    </div>
  );
}
