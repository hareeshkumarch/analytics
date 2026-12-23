import React from "react";
import { Cross } from "@/components/Rule";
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
    <header className="relative flex flex-wrap items-end justify-between gap-x-8 gap-y-4 border-b border-border pb-6 sm:pb-7">
      <div className="min-w-0 max-w-2xl">
        <h1 className={pageTitleCls}>{title}</h1>
        <p className="mt-2.5 max-w-prose text-base leading-relaxed text-body">{description}</p>
      </div>
      {action}
      <Cross className="-bottom-[6px] -left-[5px] max-md:hidden" />
      <Cross className="-bottom-[6px] -right-[5px] max-md:hidden" />
    </header>
  );
}
