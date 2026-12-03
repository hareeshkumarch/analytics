import React from "react";
import { pageTitleCls } from "@/components/styles";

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
    <header className="flex flex-wrap items-end justify-between gap-4">
      <div className="max-w-2xl">
        <h1 className={pageTitleCls}>{title}</h1>
        <p className="mt-1.5 max-w-prose text-base leading-relaxed text-secondary">{description}</p>
      </div>
      {action}
    </header>
  );
}
