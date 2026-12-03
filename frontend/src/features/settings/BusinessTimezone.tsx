"use client";

import React, { useId, useMemo, useState } from "react";
import { errorMessage } from "@/lib/api/client";
import { Badge, Notice, cardCls, cx, sectionTitleCls } from "@/components/ui";
import { RichSelect } from "@/components/RichSelect";
import { toast } from "@/lib/toast";
import { deviceTimeZone, timeZoneOptions, useWorkspaceSettings, zoneName } from "@/lib/workspaceSettings";

function zoneOptions(current: string | undefined) {
  const device = deviceTimeZone();
  return timeZoneOptions(current).map((zone) => ({
    value: zone,
    ...zoneName(zone),
    badge: zone === device && zone !== "UTC" ? "Your time zone" : undefined,
  }));
}

export function BusinessTimezone({ workspaceId }: { workspaceId: string }) {
  const settings = useWorkspaceSettings(workspaceId);
  const [error, setError] = useState<string | null>(null);
  const id = useId();
  const current = settings.data?.business_timezone;
  const options = useMemo(() => (settings.data ? zoneOptions(current) : []), [settings.data, current]);
  return (
    <section aria-labelledby={`${id}-title`} className={cx(cardCls, "space-y-4 p-5 sm:p-6")}>
      <div className="flex items-start justify-between gap-3">
        <div>
          <h2 id={`${id}-title`} className={sectionTitleCls}>
            Time zone
          </h2>
          <p className="mt-1 max-w-prose text-sm text-secondary">
            Used for dates in questions, such as &ldquo;October&rdquo; or &ldquo;last week&rdquo;. Applies as soon as you choose.
          </p>
        </div>
        {settings.saving && <Badge>Saving…</Badge>}
      </div>
      <div className="sm:w-[calc(50%-0.625rem)]">
      <RichSelect
        label="Time zone"
        searchable
        value={current ?? ""}
        placeholder={settings.isLoading ? "Loading…" : "Unavailable"}
        disabled={!settings.data || settings.saving}
        options={options}
        onChange={(zone) => {
          setError(null);
          settings.save(
            { business_timezone: zone },
            {
              onSuccess: () => toast(`Time zone set to ${zoneName(zone).label}.`),
              onError: (err) => setError(errorMessage(err, "Couldn't save the time zone.")),
            },
          );
        }}
      />
      </div>
      {error && <Notice tone="err" title={error} />}
      {settings.error && <Notice tone="err" title="Couldn't load the time zone">{errorMessage(settings.error)}</Notice>}
    </section>
  );
}
