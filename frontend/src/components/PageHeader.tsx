import React from "react";
import { cx, leadCls, pageTitleCls } from "@/components/styles";

export function PageHeader({
  title,
  description,
  action,
}: {
  title: string;
  description: string;
  action?: React.ReactNode;
}) {
  return (
    <header className="flex flex-wrap items-end justify-between gap-4 border-b border-border pb-4">
      <div>
        <h1 className={pageTitleCls}>{title}</h1>
        <p className={cx(leadCls, "mt-2")}>{description}</p>
      </div>
      {action}
    </header>
  );
}
