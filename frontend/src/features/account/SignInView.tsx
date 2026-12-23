"use client";

import { useEffect, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { PageHeader } from "@/components/PageHeader";
import { Notice } from "@/components/ui";
import { btn, inputCls } from "@/components/styles";
import { errorMessage } from "@/lib/api/client";
import type { SignInStatusOut } from "@/lib/api/types";
import { signIn, signInStatus } from "@/features/account/signIn";
import { safeNext } from "@/lib/signInPath";

export function SignInView() {
  const router = useRouter();
  const next = safeNext(useSearchParams().get("next"));
  const [status, setStatus] = useState<SignInStatusOut | null>(null);
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    signInStatus()
      .then((found) => {
        if (found.user || !found.sign_in_required) router.replace(next);
        else setStatus(found);
      })
      .catch((failure) => setError(errorMessage(failure)));
  }, [next, router]);

  const first = Boolean(status?.needs_first_account);

  async function submit(event: React.FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await signIn(email.trim(), password, first);
      router.replace(next);
    } catch (failure) {
      setError(errorMessage(failure));
      setBusy(false);
    }
  }

  return (
    <div className="mx-auto max-w-sm space-y-6">
      <PageHeader
        title={first ? "Create the first account" : "Sign in"}
        description={first ? "This account owns the workspace. Use a passphrase of 12 characters or more." : "Sign in to open your workspace."}
      />
      {error && <Notice tone="err" title={first ? "Couldn't create the account" : "Couldn't sign in"}>{error}</Notice>}
      {status && (
        <form className="space-y-4" onSubmit={(event) => void submit(event)}>
          <label className="block space-y-1.5 text-sm">
            <span className="font-medium text-ink">Email</span>
            <input className={`${inputCls} w-full`} type="email" autoComplete="email" required value={email} onChange={(e) => setEmail(e.target.value)} />
          </label>
          <label className="block space-y-1.5 text-sm">
            <span className="font-medium text-ink">Password</span>
            <input
              className={`${inputCls} w-full`}
              type="password"
              autoComplete={first ? "new-password" : "current-password"}
              required
              minLength={first ? 12 : 1}
              value={password}
              onChange={(e) => setPassword(e.target.value)}
            />
          </label>
          <button type="submit" className={`${btn.primary} w-full`} disabled={busy || !email.trim() || !password}>
            {first ? "Create account" : "Sign in"}
          </button>
        </form>
      )}
    </div>
  );
}
