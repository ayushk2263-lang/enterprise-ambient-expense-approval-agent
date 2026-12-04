/** Display formatting. Money stays a decimal string; no arithmetic happens here. */

export function formatDate(value: string | null | undefined): string {
  if (!value) return "—";
  return new Date(value).toLocaleDateString(undefined, { dateStyle: "medium" });
}

export function formatDateTime(value: string | null | undefined): string {
  if (!value) return "—";
  return new Date(value).toLocaleString(undefined, {
    dateStyle: "medium",
    timeStyle: "short",
  });
}

export function formatMoney(amount: string | null | undefined, currency: string): string {
  if (amount === null || amount === undefined) return "—";
  return `${currency} ${amount}`;
}

export function humanise(value: string): string {
  return value.replaceAll("_", " ").replaceAll("-", " ").replace(/^\w/, (c) => c.toUpperCase());
}
