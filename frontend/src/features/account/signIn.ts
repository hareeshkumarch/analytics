import type { SignInStatusOut } from "@/lib/api/types";
import { apiFetch } from "@/lib/api/client";

export function signInStatus(): Promise<SignInStatusOut> {
  return apiFetch<SignInStatusOut>("/auth/status");
}

export function signIn(email: string, password: string, firstAccount: boolean): Promise<SignInStatusOut> {
  return apiFetch<SignInStatusOut>(firstAccount ? "/auth/first-account" : "/auth/sign-in", {
    method: "POST",
    body: JSON.stringify({ email, password }),
  });
}
