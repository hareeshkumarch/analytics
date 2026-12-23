export const moneyLocale = (currency: string | null | undefined): string | undefined => (currency === "INR" ? "en-IN" : undefined);

export function readAmount(text: string): number | null {
  const compact = text.trim().split(",").join("").split(" ").join("");
  if (compact === "") return null;
  const value = Number(compact);
  return Number.isFinite(value) ? value : null;
}
