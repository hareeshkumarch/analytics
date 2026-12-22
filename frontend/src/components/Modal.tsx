"use client";

import React from "react";
import * as Dialog from "@radix-ui/react-dialog";
import { cx, dialogCls, overlayCls } from "@/components/ui";
import { useReturnFocus } from "@/lib/focus";

export function Modal({
  open,
  title,
  description,
  onClose,
  className,
  children,
}: {
  open: boolean;
  title: string;
  description?: React.ReactNode;
  onClose: () => void;
  className?: string;
  children: React.ReactNode;
}) {
  const returnFocus = useReturnFocus(open);
  return (
    <Dialog.Root open={open} onOpenChange={(next) => !next && onClose()}>
      <Dialog.Portal>
        <Dialog.Overlay className={overlayCls} />
        <Dialog.Content
          onCloseAutoFocus={returnFocus}
          {...(description ? {} : { "aria-describedby": undefined })}
          className={cx(
            "fixed left-1/2 top-1/2 z-50 w-[min(92vw,480px)] -translate-x-1/2 -translate-y-1/2 p-5 focus:outline-none data-[state=closed]:animate-dialog-out data-[state=open]:animate-dialog-in",
            dialogCls,
            className,
          )}
        >
          <Dialog.Title className="text-lg font-semibold text-ink">{title}</Dialog.Title>
          {description && <Dialog.Description className="mt-0.5 text-sm leading-relaxed text-secondary">{description}</Dialog.Description>}
          {children}
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}

export function ModalActions({ children }: { children: React.ReactNode }) {
  return <div className="mt-5 flex flex-wrap items-center justify-end gap-2">{children}</div>;
}
