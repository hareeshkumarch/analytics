export const SIGN_IN_PAGE = "/signin";
export const AFTER_SIGN_IN = "/ask";

export function safeNext(next: string | null | undefined): string {
  if (!next || !next.startsWith("/") || next.startsWith("//") || next.startsWith("/\\") || next.startsWith(SIGN_IN_PAGE)) return AFTER_SIGN_IN;
  return next;
}

export function signInHref(current: string): string {
  return `${SIGN_IN_PAGE}?next=${encodeURIComponent(safeNext(current))}`;
}
