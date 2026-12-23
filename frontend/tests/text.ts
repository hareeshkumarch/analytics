const isWordChar = (ch: string): boolean => ch.toLowerCase() !== ch.toUpperCase() || (ch >= "0" && ch <= "9") || ch === "_";

export function wordsOf(text: string): string[] {
  return [...text]
    .map((ch) => (isWordChar(ch) ? ch : " "))
    .join("")
    .split(" ")
    .filter(Boolean);
}

export function idAfter(path: string, prefix: string): string | null {
  if (!path.includes(prefix)) return null;
  const id = path.slice(path.lastIndexOf(prefix) + prefix.length);
  return id.startsWith("ev_") && id.length > 3 && [...id].every(isWordChar) ? id : null;
}

export function afterWorkspace(pathname: string): string {
  const marker = "/workspaces/";
  const at = pathname.indexOf(marker);
  if (at < 0) return pathname;
  const rest = pathname.slice(at + marker.length);
  const slash = rest.indexOf("/");
  return slash < 0 ? "" : rest.slice(slash);
}
