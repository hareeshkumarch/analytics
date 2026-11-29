"use client";

import React, { useEffect, useRef, useState } from "react";
import { btnSm, chipBtnCls, chipBtnOnCls, cx } from "@/components/ui";
import { CornerMarks } from "@/features/landing/CornerMarks";
import { prefersReducedMotion, useInViewOnce } from "@/features/landing/motion";

/** Example questions and the answers the dots gather into. Sample figures, labelled as such on the page. */
const FIGURES = [
  { id: "revenue", question: "What was net revenue last quarter?", text: "$1.84M", caption: "Net revenue last quarter" },
  { id: "churn", question: "How many customers left the Starter plan?", text: "212", caption: "Customers who left the Starter plan this year" },
  { id: "refunds", question: "What was the refund rate in September?", text: "3.1%", caption: "Refund rate in September" },
] as const;

type Figure = (typeof FIGURES)[number];
type FigureId = Figure["id"];
type Mode = "rows" | "answer";

interface Dot {
  x: number;
  y: number;
  z: number;
  vx: number;
  vy: number;
  vz: number;
  /** Where the dot rests in the cloud. */
  hx: number;
  hy: number;
  hz: number;
  /** Its place in the figure, when it has one. */
  tx: number;
  ty: number;
  placed: boolean;
  /** Milliseconds after a change before this dot sets off, so the cloud moves as a wave, not a block. */
  delay: number;
}

/**
 * The drawing itself, kept outside React: a few thousand dots in 3D, drawn on a canvas. Each dot is pulled by a
 * soft spring toward where it belongs (its place in the cloud, or its place in the figure), pushed aside by the
 * pointer, and projected with perspective after the whole scene is turned toward the pointer. The loop stops as
 * soon as everything has settled, so an untouched page costs nothing.
 */
function createCloud(wrap: HTMLDivElement, canvas: HTMLCanvasElement) {
  const ctx = canvas.getContext("2d");
  const still = prefersReducedMotion();
  let width = 0;
  let height = 0;
  let dots: Dot[] = [];
  let mode: Mode = "rows";
  let text = "";
  let frame = 0;
  let changedAt = 0;
  let ink = "rgb(17,17,17)";
  const pointer = { x: 0, y: 0, on: false };
  const turn = { x: 0, y: 0, toX: 0, toY: 0 };

  const readInk = () => {
    const value = getComputedStyle(document.documentElement).getPropertyValue("--ink").trim();
    if (value) ink = `rgb(${value.split(/\s+/).join(",")})`;
  };

  /** Scatters the dots through a wide, shallow ball that fills the scene. */
  const seed = () => {
    const count = Math.max(900, Math.min(2600, Math.round((width * height) / 150)));
    const rx = width * 0.46;
    const ry = height * 0.42;
    const rz = Math.min(width, height) * 0.5;
    dots = Array.from({ length: count }, () => {
      const u = Math.random() * 2 - 1;
      const angle = Math.random() * Math.PI * 2;
      const radius = Math.cbrt(Math.random());
      const ring = Math.sqrt(1 - u * u);
      const hx = radius * ring * Math.cos(angle) * rx;
      const hy = radius * ring * Math.sin(angle) * ry;
      const hz = radius * u * rz;
      return { x: hx, y: hy, z: hz, vx: 0, vy: 0, vz: 0, hx, hy, hz, tx: 0, ty: 0, placed: false, delay: Math.random() * 700 };
    });
  };

  /** Draws the figure off screen in the page's display face and gives most of the dots a place inside it. */
  const place = () => {
    for (const dot of dots) dot.placed = false;
    if (!text || width < 40 || height < 40) return;
    const sheet = document.createElement("canvas");
    sheet.width = Math.round(width);
    sheet.height = Math.round(height);
    const pen = sheet.getContext("2d", { willReadFrequently: true });
    if (!pen) return;
    const family = getComputedStyle(document.documentElement).getPropertyValue("--font-display").trim() || "Georgia, serif";
    let size = Math.min(height * 0.62, 220);
    pen.font = `500 ${size}px ${family}`;
    const measured = pen.measureText(text).width;
    if (measured > width * 0.84) size *= (width * 0.84) / measured;
    pen.font = `500 ${size}px ${family}`;
    pen.textAlign = "center";
    pen.textBaseline = "middle";
    pen.fillStyle = "#000";
    pen.fillText(text, sheet.width / 2, sheet.height / 2);
    const pixels = pen.getImageData(0, 0, sheet.width, sheet.height).data;
    const spots: number[] = [];
    for (let y = 0; y < sheet.height; y += 3) {
      for (let x = 0; x < sheet.width; x += 3) {
        if (pixels[(y * sheet.width + x) * 4 + 3] > 128) spots.push(x - sheet.width / 2, y - sheet.height / 2);
      }
    }
    const available = spots.length / 2;
    const wanted = Math.min(available, Math.round(dots.length * 0.82));
    const order = Array.from({ length: available }, (_, i) => i);
    for (let i = order.length - 1; i > 0; i--) {
      const j = Math.floor(Math.random() * (i + 1));
      [order[i], order[j]] = [order[j], order[i]];
    }
    for (let i = 0; i < wanted; i++) {
      const spot = order[i] * 2;
      dots[i].tx = spots[spot];
      dots[i].ty = spots[spot + 1];
      dots[i].placed = true;
    }
  };

  /** Draws one frame. With `advance` it also moves every dot a step; it returns how much movement is left. */
  const draw = (now: number, advance: boolean) => {
    if (!ctx) return 0;
    ctx.clearRect(0, 0, width, height);
    ctx.fillStyle = ink;
    const cx = width / 2;
    const cy = height / 2;
    const focal = 900;
    // The figure only leans a little, so it stays readable; the loose cloud turns freely.
    const lean = mode === "answer" ? 0.35 : 1;
    const cosY = Math.cos(turn.y * lean);
    const sinY = Math.sin(turn.y * lean);
    const cosX = Math.cos(turn.x * lean);
    const sinX = Math.sin(turn.x * lean);
    let movement = 0;
    for (const dot of dots) {
      const gathered = mode === "answer" && now - changedAt >= dot.delay;
      const goalX = gathered ? (dot.placed ? dot.tx : dot.hx * 1.25) : dot.hx;
      const goalY = gathered ? (dot.placed ? dot.ty : dot.hy * 1.3) : dot.hy;
      const goalZ = gathered && dot.placed ? 0 : dot.hz;
      if (advance) {
        dot.vx = (dot.vx + (goalX - dot.x) * 0.055) * 0.84;
        dot.vy = (dot.vy + (goalY - dot.y) * 0.055) * 0.84;
        dot.vz = (dot.vz + (goalZ - dot.z) * 0.055) * 0.84;
        dot.x += dot.vx;
        dot.y += dot.vy;
        dot.z += dot.vz;
        movement += Math.abs(dot.vx) + Math.abs(dot.vy) + Math.abs(dot.vz);
      }
      const x1 = dot.x * cosY + dot.z * sinY;
      const z1 = -dot.x * sinY + dot.z * cosY;
      const y1 = dot.y * cosX - z1 * sinX;
      const depth = dot.y * sinX + z1 * cosX;
      const scale = focal / (focal + depth);
      const sx = cx + x1 * scale;
      const sy = cy + y1 * scale;
      if (advance && pointer.on) {
        const dx = sx - pointer.x;
        const dy = sy - pointer.y;
        const d2 = dx * dx + dy * dy;
        if (d2 < 4900 && d2 > 0.01) {
          const distance = Math.sqrt(d2);
          const push = (1 - distance / 70) * 1.8;
          dot.vx += (dx / distance) * push;
          dot.vy += (dy / distance) * push;
        }
      }
      // Dots in the figure are solid; the rest of the cloud is fainter the further away it is, and fainter still
      // around a gathered figure so the rows it left behind stay in view without competing with it.
      const near = Math.min(1, Math.max(0, (scale - 0.72) / 0.6));
      ctx.globalAlpha = gathered ? (dot.placed ? 0.92 : 0.1 + 0.2 * near) : 0.2 + 0.6 * near;
      const side = (gathered && dot.placed ? 2.1 : 1.7) * scale;
      ctx.fillRect(sx - side / 2, sy - side / 2, side, side);
    }
    ctx.globalAlpha = 1;
    return movement;
  };

  const loop = (now: number) => {
    turn.x += (turn.toX - turn.x) * 0.08;
    turn.y += (turn.toY - turn.y) * 0.08;
    const movement = draw(now, true);
    const turning = Math.abs(turn.toX - turn.x) + Math.abs(turn.toY - turn.y) > 0.001;
    const settingOff = now - changedAt < 800;
    frame = movement > 0.6 || turning || settingOff || pointer.on ? window.requestAnimationFrame(loop) : 0;
  };

  const run = () => {
    if (!frame) frame = window.requestAnimationFrame(loop);
  };

  /** For reduced motion: put every dot where it belongs and draw once. */
  const settle = () => {
    for (const dot of dots) {
      const gathered = mode === "answer";
      dot.x = gathered ? (dot.placed ? dot.tx : dot.hx * 1.25) : dot.hx;
      dot.y = gathered ? (dot.placed ? dot.ty : dot.hy * 1.3) : dot.hy;
      dot.z = gathered && dot.placed ? 0 : dot.hz;
      dot.vx = dot.vy = dot.vz = 0;
    }
    draw(performance.now() + 60_000, false);
  };

  const refresh = () => {
    changedAt = performance.now();
    if (still) settle();
    else run();
  };

  const fit = () => {
    const box = wrap.getBoundingClientRect();
    if (Math.abs(box.width - width) < 1 && Math.abs(box.height - height) < 1) return;
    width = box.width;
    height = box.height;
    const ratio = Math.min(window.devicePixelRatio || 1, 2);
    canvas.width = Math.round(width * ratio);
    canvas.height = Math.round(height * ratio);
    ctx?.setTransform(ratio, 0, 0, ratio, 0, 0);
    seed();
    place();
    if (still) settle();
    else {
      draw(performance.now(), false);
      run();
    }
  };

  const onMove = (event: PointerEvent) => {
    if (still) return;
    const box = wrap.getBoundingClientRect();
    pointer.x = event.clientX - box.left;
    pointer.y = event.clientY - box.top;
    pointer.on = true;
    turn.toY = ((pointer.x / box.width) * 2 - 1) * 0.55;
    turn.toX = -((pointer.y / box.height) * 2 - 1) * 0.3;
    run();
  };
  const onLeave = () => {
    pointer.on = false;
    turn.toX = 0;
    turn.toY = 0;
    if (!still) run();
  };
  const onUp = (event: PointerEvent) => {
    if (event.pointerType !== "mouse") onLeave();
  };

  readInk();
  fit();
  const resizeWatch = new ResizeObserver(fit);
  resizeWatch.observe(wrap);
  // The dots are drawn in the page's ink colour, so they follow a theme change.
  const themeWatch = new MutationObserver(() => {
    readInk();
    if (still) settle();
    else if (!frame) draw(performance.now(), false);
  });
  themeWatch.observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme"] });
  // The figure is drawn in the display face; place the dots again once that face has loaded.
  void document.fonts?.ready.then(() => {
    place();
    refresh();
  });
  wrap.addEventListener("pointermove", onMove);
  wrap.addEventListener("pointerleave", onLeave);
  wrap.addEventListener("pointercancel", onLeave);
  wrap.addEventListener("pointerup", onUp);

  return {
    setMode(next: Mode) {
      if (next === mode) return;
      mode = next;
      refresh();
    },
    setText(next: string) {
      if (next === text) return;
      text = next;
      place();
      refresh();
    },
    destroy() {
      window.cancelAnimationFrame(frame);
      resizeWatch.disconnect();
      themeWatch.disconnect();
      wrap.removeEventListener("pointermove", onMove);
      wrap.removeEventListener("pointerleave", onLeave);
      wrap.removeEventListener("pointercancel", onLeave);
      wrap.removeEventListener("pointerup", onUp);
    },
  };
}

/**
 * The landing page's centrepiece: a cloud of dots, standing for the rows of your data, that gathers into the
 * figure of an answer. It makes the product's idea (every number is made of rows you can go back to) without
 * drawing cards, charts, the app's screens or a query.
 *
 * It answers the reader's hand. Moving the pointer turns the whole cloud in 3D and brushes dots aside; clicking
 * (or the button in its corner) scatters the figure back into rows or gathers it again; the example questions
 * under it each bring their own answer, and the dots flow from one figure to the next. It gathers once by itself
 * when it scrolls into view and then only moves when touched. With reduced motion it is drawn already gathered
 * and changes without animation.
 *
 * It is laid out like a figure on a printed sheet: a crop mark at each corner instead of a box, a small note in
 * each corner, and a caption underneath. On large screens its height follows the window so the whole drawing
 * sits on the first screen. The canvas and its notes are hidden from screen readers; the caption says what it
 * shows, and a change the reader asks for is announced.
 */
export function LandingCloud() {
  const [wrapRef, seen] = useInViewOnce<HTMLDivElement>(0.35);
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const cloud = useRef<ReturnType<typeof createCloud> | null>(null);
  const [mode, setMode] = useState<Mode>("rows");
  const [figureId, setFigureId] = useState<FigureId>(FIGURES[0].id);
  // Said to screen readers only after something the reader did, never for the cloud gathering by itself.
  const [said, setSaid] = useState("");
  const figure = FIGURES.find((f) => f.id === figureId) ?? FIGURES[0];

  useEffect(() => {
    const wrap = wrapRef.current;
    const canvas = canvasRef.current;
    if (!wrap || !canvas) return;
    const created = createCloud(wrap, canvas);
    cloud.current = created;
    return () => {
      created.destroy();
      cloud.current = null;
    };
  }, [wrapRef]);

  useEffect(() => {
    cloud.current?.setText(figure.text);
  }, [figure.text]);

  useEffect(() => {
    cloud.current?.setMode(mode);
  }, [mode]);

  // Gather once when the cloud is first seen (straight away for reduced motion, where nothing animates).
  useEffect(() => {
    if (prefersReducedMotion()) {
      setMode("answer");
      return;
    }
    if (!seen) return;
    const id = window.setTimeout(() => setMode("answer"), 500);
    return () => window.clearTimeout(id);
  }, [seen]);

  const answerOf = (f: Figure) => `${f.caption}: ${f.text}.`;

  const toggle = () => {
    const next: Mode = mode === "answer" ? "rows" : "answer";
    setMode(next);
    setSaid(next === "answer" ? answerOf(figure) : "The answer is scattered back into rows.");
  };

  const ask = (next: Figure) => {
    setFigureId(next.id);
    setMode("answer");
    setSaid(answerOf(next));
  };

  const gathered = mode === "answer";
  const note = "pointer-events-none absolute text-2xs font-medium uppercase tracking-[0.14em] text-secondary";

  return (
    <div className="mx-auto w-full">
      <figure>
        <div className="relative">
          <CornerMarks />
          {/* Clicking the drawing is a pointer shortcut; the button in its corner does the same for keyboards and screen readers. */}
          <div
            ref={wrapRef}
            aria-hidden="true"
            onClick={toggle}
            // pan-y: a sideways drag turns the cloud, an up-and-down drag still scrolls the page.
            // From lg up the height follows the window: what is left once the hero's text above it (394px) and the
            // caption and questions below it (about 100px) have their room, so all of it sits on the first screen.
            className="relative h-[260px] w-full cursor-pointer touch-pan-y select-none sm:h-[340px] lg:h-[clamp(240px,calc(100svh_-_492px),440px)]"
          >
            <canvas ref={canvasRef} className="absolute inset-0 h-full w-full" />
            <span className={cx(note, "left-3 top-2.5")}>Fig. 1</span>
            <span className={cx(note, "right-3 top-2.5")}>Sample data</span>
            <span className="pointer-events-none absolute bottom-3 left-3 max-w-[calc(100%-11rem)] text-left text-xs leading-snug text-secondary">
              <span className="[@media(hover:none)]:hidden">Move the pointer to turn the dots. Click to {gathered ? "scatter" : "gather"} them.</span>
              <span className="hidden [@media(hover:none)]:inline">Drag sideways to turn the dots. Tap to {gathered ? "scatter" : "gather"} them.</span>
            </span>
          </div>
          <button type="button" onClick={toggle} className={cx(btnSm.secondary, "absolute bottom-2.5 right-3")}>
            {gathered ? "Scatter into rows" : "Gather the answer"}
          </button>
        </div>
        <figcaption className="mt-4 text-center text-sm leading-relaxed text-body">
          <span className="font-medium text-ink">{figure.caption}.</span> Every dot stands for rows in your data, and the answer is made of them.
          <span className="sr-only"> An interactive drawing: a cloud of dots gathers to form the figure {figure.text}.</span>
        </figcaption>
      </figure>

      <div role="group" aria-label="Example questions" className="mt-3 flex flex-wrap items-center justify-center gap-2">
        <span aria-hidden="true" className="w-full text-center text-xs text-secondary xl:mr-1 xl:w-auto">
          Try a question
        </span>
        {FIGURES.map((f) => (
          <button key={f.id} type="button" aria-pressed={f.id === figure.id} onClick={() => ask(f)} className={cx(chipBtnCls, f.id === figure.id && chipBtnOnCls)}>
            {f.question}
          </button>
        ))}
      </div>
      <p role="status" className="sr-only">
        {said}
      </p>
    </div>
  );
}
