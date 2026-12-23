"use client";

import { useState } from "react";
import { errorMessage } from "@/lib/api/client";

export function useAction() {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  async function run(action: () => Promise<void>, failure: string) {
    setBusy(true);
    setError(null);
    try {
      await action();
    } catch (err) {
      setError(errorMessage(err, failure));
      setBusy(false);
    }
  }
  return { busy, error, run };
}
