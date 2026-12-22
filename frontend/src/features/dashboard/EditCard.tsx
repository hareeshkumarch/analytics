"use client";

import React, { memo, useLayoutEffect, useRef } from "react";
import type { PinOut } from "@/lib/api/types";
import { ActionMenu, type MenuAction } from "@/components/ActionMenu";
import { Icon } from "@/components/Icon";
import { coarseSquareCls, cx, iconBtnCls, popoverCls } from "@/components/ui";
import { TextCard, type CardLook } from "@/features/dashboard/DashboardGrid";
import { PinCard } from "@/features/dashboard/PinCard";
import { rowsFor } from "@/features/dashboard/grid";
import type { DragMode } from "@/features/dashboard/useCardDrag";

export interface Box {
  left: number;
  top: number;
  width: number;
  height: number;
}

export const gripId = (itemId: string) => `move-${itemId}`;

const nothing = () => {};

const Content = memo(function Content({ pin, text, ...look }: CardLook & { pin?: PinOut; text?: string }) {
  return pin ? <PinCard pin={pin} {...look} onOpenEvidence={nothing} onError={nothing} /> : <TextCard text={text ?? ""} />;
});

export function EditCard({
  itemId,
  label,
  pin,
  text,
  look: { compact, fill, heading },
  box,
  held,
  oneColumn,
  helpId,
  actions,
  onGrab,
  onKeyDown,
  onMeasure,
}: {
  itemId: string;
  label: string;
  pin?: PinOut;
  text?: string;
  look: CardLook;
  box: Box;
  held: Box | null;
  oneColumn: boolean;
  helpId: string;
  actions: MenuAction[];
  onGrab: (e: React.PointerEvent<HTMLElement>, mode: DragMode) => void;
  onKeyDown: (e: React.KeyboardEvent) => void;
  onMeasure: (itemId: string, rows: number) => void;
}) {
  const content = useRef<HTMLDivElement>(null);

  // How many rows the card needs at this width, read with its height let go for a moment.
  useLayoutEffect(() => {
    const card = content.current?.firstElementChild;
    if (!(card instanceof HTMLElement)) return;
    card.style.width = `${box.width}px`;
    card.style.height = "auto";
    onMeasure(itemId, rowsFor(card.offsetHeight));
    card.style.width = card.style.height = "";
  }, [itemId, pin, text, compact, fill, heading, box.width, onMeasure]);

  return (
    <li
      data-card
      data-editing
      style={held ?? box}
      className={cx(
        "group/card rounded-xl has-[[data-grip]:focus-visible]:outline has-[[data-grip]:focus-visible]:outline-2 has-[[data-grip]:focus-visible]:outline-offset-2 has-[[data-grip]:focus-visible]:outline-focus",
        held ? "fixed z-50 opacity-95 shadow-pop" : "absolute transition-[left,top,width,height] duration-150 ease-out",
      )}
    >
      <div ref={content} inert className="h-full">
        <Content pin={pin} text={text} compact={compact} fill={fill} heading={heading} />
      </div>
      <div
        aria-hidden="true"
        className={cx("absolute inset-0 rounded-xl ring-1 ring-inset ring-ink/20 hover:ring-ink/40", held ? "cursor-grabbing" : "cursor-grab")}
        onPointerDown={(e) => e.pointerType === "mouse" && onGrab(e, "move")}
      />
      <div className={cx(popoverCls, "absolute right-2 top-2 flex items-center rounded-md p-0.5")}>
        <button
          type="button"
          id={gripId(itemId)}
          data-grip
          aria-label={`Move ${label}`}
          aria-describedby={helpId}
          title="Drag to move, or use the arrow keys"
          className={cx(iconBtnCls, "touch-none", held ? "cursor-grabbing" : "cursor-grab")}
          onPointerDown={(e) => onGrab(e, "move")}
          onKeyDown={onKeyDown}
        >
          <Icon name="grip" strokeWidth={2.5} />
        </button>
        <ActionMenu menuLabel={`Arrange ${label}`} triggerText="" triggerLabel={`Arrange ${label}`} triggerClassName={iconBtnCls} actions={actions} />
      </div>
      <span
        aria-hidden="true"
        className={cx(
          "absolute bottom-0 right-0 flex h-7 w-7 touch-none items-end justify-end p-1.5 text-secondary hover:text-ink",
          coarseSquareCls,
          oneColumn ? "cursor-ns-resize" : "cursor-nwse-resize",
        )}
        onPointerDown={(e) => onGrab(e, "resize")}
      >
        <Icon name="corner" className="h-3 w-3" strokeWidth={2.5} />
      </span>
    </li>
  );
}
