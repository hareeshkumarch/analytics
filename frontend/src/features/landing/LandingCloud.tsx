"use client";

import React, { useEffect, useRef } from "react";
import { btn, cx } from "@/components/ui";
import { FIGURES, type Figure } from "@/features/landing/figures";
import { prefersReducedMotion, useInViewOnce } from "@/features/landing/motion";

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
 * soft spring toward where it belongs (its place in the cloud, or its place in the figure), and projected with
 * perspective. A finger dragging across it turns the scene and brushes dots aside; a mouse only clicks it, so a pointer
 * passing over the page leaves it still. The loop stops as soon as everything has settled (a finger resting on it
 * included), so an untouched page costs nothing. Reduced motion is followed live: switching it on settles the drawing.
 */
function createCloud(wrap: HTMLDivElement, canvas: HTMLCanvasElement) {
  const ctx = canvas.getContext("2d");
  const motion = window.matchMedia("(prefers-reduced-motion: reduce)");
  let still = motion.matches;
  let width = 0;
  let height = 0;
  let dots: Dot[] = [];
  let mode: Mode = "rows";
  let text = "";
  let spacing = 3;
  let frame = 0;
  let changedAt = 0;
  let ink = "rgb(17,17,17)";
  const pointer = { x: 0, y: 0, on: false, movedAt: 0 };
  const turn = { x: 0, y: 0, toX: 0, toY: 0 };

  const readInk = () => {
    const value = getComputedStyle(document.documentElement).getPropertyValue("--ink").trim();
    if (value) ink = `rgb(${value.split(/\s+/).join(",")})`;
  };

  /**
   * Scatters the dots through a wide, shallow ball that fills the scene. On a resize the cloud already there is
   * stretched to the new size, with dots added or taken away to keep its density, rather than scattered afresh.
   */
  const seed = (from?: { width: number; height: number }) => {
    const count = Math.max(900, Math.min(2600, Math.round((width * height) / 150)));
    const rx = width * 0.46;
    const ry = height * 0.42;
    const rz = Math.min(width, height) * 0.5;
    const fresh = () => {
      const u = Math.random() * 2 - 1;
      const angle = Math.random() * Math.PI * 2;
      const radius = Math.cbrt(Math.random());
      const ring = Math.sqrt(1 - u * u);
      const hx = radius * ring * Math.cos(angle) * rx;
      const hy = radius * ring * Math.sin(angle) * ry;
      const hz = radius * u * rz;
      return { x: hx, y: hy, z: hz, vx: 0, vy: 0, vz: 0, hx, hy, hz, tx: 0, ty: 0, placed: false, delay: Math.random() * 700 };
    };
    if (!from || !dots.length || !from.width || !from.height) {
      dots = Array.from({ length: count }, fresh);
      return;
    }
    const sx = width / from.width;
    const sy = height / from.height;
    const sz = Math.min(width, height) / Math.min(from.width, from.height);
    for (const dot of dots) {
      dot.hx *= sx;
      dot.x *= sx;
      dot.hy *= sy;
      dot.y *= sy;
      dot.hz *= sz;
      dot.z *= sz;
      dot.tx *= sx;
      dot.ty *= sy;
    }
    dots = dots.length > count ? dots.slice(0, count) : dots.concat(Array.from({ length: count - dots.length }, fresh));
  };

  /** One size for the figure, so every example is drawn at the same height. */
  const figureFont = (pen: CanvasRenderingContext2D, figure: string, family: string) => {
    let size = Math.min(height * 0.62, 220);
    pen.font = `500 ${size}px ${family}`;
    const measured = pen.measureText(figure).width;
    if (measured > width * 0.84) size *= (width * 0.84) / measured;
    pen.font = `500 ${size}px ${family}`;
  };

  /** Draws a figure on a sheet the size of the scene and returns its pixels. */
  const inkOf = (figure: string) => {
    const sheet = document.createElement("canvas");
    sheet.width = Math.round(width);
    sheet.height = Math.round(height);
    const pen = sheet.getContext("2d", { willReadFrequently: true });
    if (!pen) return null;
    const family = getComputedStyle(document.documentElement).getPropertyValue("--font-display").trim() || "Georgia, serif";
    figureFont(pen, figure, family);
    pen.textAlign = "center";
    pen.textBaseline = "middle";
    pen.fillStyle = "#000";
    pen.fillText(figure, sheet.width / 2, sheet.height / 2);
    return { pixels: pen.getImageData(0, 0, sheet.width, sheet.height).data, w: sheet.width, h: sheet.height };
  };

  /**
   * The dot pitch, set by the example with the most ink, so every figure on this canvas is made of the same size dots
   * on the same pitch: switching examples changes the number, not the texture.
   */
  const measurePitch = () => {
    if (width < 40 || height < 40) return;
    const target = Math.round(dots.length * 0.82);
    let most = 0;
    for (const f of FIGURES) {
      const sheet = inkOf(f.text);
      if (!sheet) continue;
      let inked = 0;
      for (let i = 3; i < sheet.pixels.length; i += 4) if (sheet.pixels[i] > 128) inked++;
      most = Math.max(most, inked);
    }
    spacing = Math.max(3, Math.sqrt(most / target));
  };

  /**
   * Draws the figure off screen in the page's display face and gives most of the dots a place inside it: on the shared
   * pitch, each nudged a little off the grid, so the strokes read as gathered rows rather than a dot-matrix display.
   */
  const place = () => {
    for (const dot of dots) dot.placed = false;
    if (!text || width < 40 || height < 40) return;
    const sheet = inkOf(text);
    if (!sheet) return;
    const { pixels, w, h } = sheet;
    const target = Math.round(dots.length * 0.82);
    const spots: number[] = [];
    for (let y = 0; y < h; y += spacing) {
      for (let x = 0; x < w; x += spacing) {
        const px = Math.floor(x);
        const py = Math.floor(y);
        if (pixels[(py * w + px) * 4 + 3] > 128) {
          spots.push(px - w / 2 + (Math.random() - 0.5) * 0.6 * spacing, py - h / 2 + (Math.random() - 0.5) * 0.6 * spacing);
        }
      }
    }
    const available = spots.length / 2;
    const wanted = Math.min(available, target);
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
      if (gathered && dot.placed) {
        ctx.beginPath();
        ctx.arc(sx, sy, spacing * 0.4 * scale, 0, Math.PI * 2);
        ctx.fill();
      } else {
        const side = 1.7 * scale;
        ctx.fillRect(sx - side / 2, sy - side / 2, side, side);
      }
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
    const touching = pointer.on && now - pointer.movedAt < 400;
    frame = movement > 0.6 || turning || settingOff || touching ? window.requestAnimationFrame(loop) : 0;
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

  let refit = 0;
  const fit = () => {
    const box = wrap.getBoundingClientRect();
    if (Math.abs(box.width - width) < 1 && Math.abs(box.height - height) < 1) return;
    const before = { width, height };
    width = box.width;
    height = box.height;
    const ratio = Math.min(window.devicePixelRatio || 1, 2);
    canvas.width = Math.round(width * ratio);
    canvas.height = Math.round(height * ratio);
    ctx?.setTransform(ratio, 0, 0, ratio, 0, 0);
    const first = !dots.length;
    seed(before);
    const show = () => {
      if (still) settle();
      else {
        draw(performance.now(), false);
        run();
      }
    };
    const reshape = () => {
      measurePitch();
      place();
      show();
    };
    // While a window is being resized the stretched figure stands in; it is drawn again once the size holds.
    window.clearTimeout(refit);
    if (first) reshape();
    else {
      show();
      refit = window.setTimeout(reshape, 150);
    }
  };

  const onMove = (event: PointerEvent) => {
    if (still || event.pointerType === "mouse") return;
    const box = wrap.getBoundingClientRect();
    pointer.x = event.clientX - box.left;
    pointer.y = event.clientY - box.top;
    pointer.on = true;
    pointer.movedAt = performance.now();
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

  const onMotion = () => {
    still = motion.matches;
    if (!still) return;
    window.cancelAnimationFrame(frame);
    frame = 0;
    settle();
  };

  readInk();
  fit();
  motion.addEventListener("change", onMotion);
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
    measurePitch();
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
    /** A small gust through the cloud, for each keystroke in the question box: a few dots drift, then settle back. */
    stir() {
      if (still || !dots.length) return;
      for (const dot of dots) {
        if (Math.random() > 0.14) continue;
        const angle = Math.random() * Math.PI * 2;
        const force = 1.5 + Math.random() * 3;
        dot.vx += Math.cos(angle) * force;
        dot.vy += Math.sin(angle) * force;
        dot.vz += (Math.random() - 0.5) * force;
      }
      run();
    },
    destroy() {
      window.cancelAnimationFrame(frame);
      window.clearTimeout(refit);
      resizeWatch.disconnect();
      themeWatch.disconnect();
      motion.removeEventListener("change", onMotion);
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
 * It answers the reader's hand. A finger dragged across it turns the cloud in 3D and brushes dots aside (a mouse
 * passing over leaves it still); clicking it, or the text button in its caption, scatters the figure back into rows
 * or gathers it again; typing in the question box above it stirs it (`stir` changes on each keystroke); picking an
 * example question brings that answer, and the dots flow from one figure to the next. It asks to gather once by itself when it scrolls into view (`onFirstSeen`)
 * and then only moves when touched. With reduced motion it is drawn already gathered and changes without animation.
 *
 * The parent (LandingAsk) owns which figure is shown and whether it is gathered, and announces changes to screen
 * readers. The canvas is hidden from them; the caption says what it shows. On large screens the drawing's height
 * follows the window so the whole first screen fits.
 */
export function LandingCloud({
  figure,
  gathered,
  ownQuestion,
  stir,
  onToggle,
  onFirstSeen,
}: {
  figure: Figure;
  gathered: boolean;
  /** The box holds a question of the reader's own, which only the app can answer. */
  ownQuestion: boolean;
  /** Changes on each keystroke in the question box. */
  stir: number;
  onToggle: () => void;
  onFirstSeen: () => void;
}) {
  const [wrapRef, seen] = useInViewOnce<HTMLDivElement>(0.35);
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const cloud = useRef<ReturnType<typeof createCloud> | null>(null);
  const mode: Mode = gathered ? "answer" : "rows";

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

  useEffect(() => {
    if (stir) cloud.current?.stir();
  }, [stir]);

  // Gather once when the cloud is first seen (straight away for reduced motion, where nothing animates).
  useEffect(() => {
    if (prefersReducedMotion()) {
      onFirstSeen();
      return;
    }
    if (!seen) return;
    const id = window.setTimeout(onFirstSeen, 500);
    return () => window.clearTimeout(id);
  }, [seen, onFirstSeen]);

  return (
    <figure className="mx-auto w-full">
      <div className="relative">
        {/* Clicking the drawing is a pointer shortcut; the button in the caption does the same for keyboards and screen readers. */}
        <div
          ref={wrapRef}
          aria-hidden="true"
          onClick={onToggle}
          // pan-y: a sideways drag turns the cloud, an up-and-down drag still scrolls the page.
          // From lg up the height follows the window: what is left once the hero above it (headline, question box and
          // examples, about 450px), the caption and the "Works with" row below it have their room, with a margin.
          className="relative h-[240px] w-full cursor-pointer touch-pan-y select-none sm:h-[320px] lg:h-[clamp(180px,calc(100svh_-_600px),420px)]"
        >
          <canvas ref={canvasRef} className="absolute inset-0 h-full w-full" />
        </div>
      </div>
      {/* While scattered the caption no longer states the answer; a question of the reader's own is answered in the app. */}
      <figcaption className="mx-auto mt-4 max-w-[600px] text-center text-sm leading-relaxed text-body [text-wrap:balance]">
        {gathered ? (
          <>
            <span className="font-medium text-ink">{figure.caption}.</span> Each dot is a row of data; together they make the answer.
          </>
        ) : ownQuestion ? (
          "Each dot is a row of data. Ask opens the app with your question."
        ) : (
          "Each dot is a row of data."
        )}{" "}
        {!ownQuestion && (
          <button type="button" onClick={onToggle} className={cx(btn.link, "align-baseline max-sm:mx-auto max-sm:mt-1 max-sm:flex max-sm:w-fit")}>
            {gathered ? "Show the rows" : "Show the answer"}
          </button>
        )}
        <span className="sr-only"> An interactive drawing: a cloud of dots that gathers to form the figure of an answer.</span>
      </figcaption>
    </figure>
  );
}
