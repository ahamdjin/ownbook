import {
  IconBook as BookOpen,
  IconArrowUpRight as ArrowUpRight,
  IconArrowDown as ArrowDownLeft,
} from "twenty-ui/icon";

import workspace from "../twenty/workspace.json";

export type R = Record<string, any>;
export const countLabel = (count: number, singular: string, plural = singular + "s") =>
  count + " " + (count === 1 ? singular : plural);
export const displayType = (a: R) =>
  ({
    Sale: "Sales receipt",
    Expense: "Expense",
    Receipt: "Payment",
    Payment: "Bill payment",
    CreditMemo: "Credit memo",
    VendorCredit: "Vendor credit",
    Journal: "Journal entry",
  })[a.kind] ||
  a.detail?.sourceEntity?.replace(/([a-z])([A-Z])/g, "$1 $2") ||
  a.kind;
export const labels = {
  Invoice: "Invoice",
  Bill: "Bill",
  Receipt: "Receive payment",
  Payment: "Pay bills",
  Sale: "Sales receipt",
  Expense: "Expense",
  Journal: "Journal entry",
};
// Match workflows.decimal and ROUND_HALF_UP for the bank leg of a trade
// or foreign settlement. Both inputs support at most six decimal places.
export function bankAmountCents(units: string | number, rate: string | number) {
  const micros = (input: string | number) => {
    const match = /^(\d{0,10})(?:\.(\d{0,6}))?$/.exec(String(input));
    if (!match || !(match[1] || match[2])) return null;
    return BigInt(match[1] + (match[2] || "").padEnd(6, "0"));
  };
  const quantity = micros(units);
  const price = micros(rate);
  if (quantity === null || price === null) return null;
  const cents = (quantity * price + 5_000_000_000n) / 10_000_000_000n;
  return cents <= BigInt(Number.MAX_SAFE_INTEGER) ? Number(cents) : null;
}

export const money = (v: number, currency = "USD") => {
  if (v == null) return "—";
  const code = currency || "USD";
  // Reversing a credit's sign can produce -0 on an inactive account.
  const amount = v === 0 ? 0 : v / 100;
  return new Intl.NumberFormat("en-US", {
    style: "currency",
    currency: /^[A-Z]{3}$/.test(code) ? code : "USD",
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  }).format(amount);
};
export const usd = (n = 0) => money(n);
export const tones = {
  received: "var(--green)",
  spent: "var(--out)",
  collect: "var(--due-in)",
  pay: "var(--due-out)",
} as const;
export const gainTone = (value: number) =>
  value < 0 ? tones.spent : value > 0 ? tones.received : undefined;
export const signedUsd = (value: number) =>
  (value < 0 ? "−" : value > 0 ? "+" : "") + usd(Math.abs(value));
// Use the stored sign for movements and balances. Only document face
// amounts need a direction inferred from the kind. Never negate a refund twice.
const payableKinds = new Set(workspace.negativeDocumentKinds);
export function SignedMoney({ value, kind }: { value: number; kind?: string }) {
  const amount = kind && payableKinds.has(kind) ? -Math.abs(value) : value;
  return (
    <span
      style={{ color: gainTone(amount), fontVariantNumeric: "tabular-nums" }}
    >
      {signedUsd(amount)}
    </span>
  );
}
export const dec = (n: number) => (n / 100).toFixed(2);
export const dt = (d: string, full = false) =>
  d
    ? new Date(d + "T12:00:00").toLocaleDateString(
        "en-US",
        full
          ? { dateStyle: "long" }
          : { month: "short", day: "numeric", year: "numeric" },
      )
    : "—";
export const plus = (d: string, n: number) =>
  new Date(Date.parse(d) + 86400000 * n).toISOString().slice(0, 10);
export const pretty = (s: string) =>
  s
    .toLowerCase()
    .replaceAll("_", " ")
    .replace(/^./, (c) => c.toUpperCase());
export const sum = (list: any[], fn = (a: any) => a.balance) =>
  list.reduce((n, a) => n + (fn(a) || 0), 0);
export const filter = (list: R[], k: string) =>
  list.filter((a) => a.kind === k);
export const icon = (kind: string) =>
  payableKinds.has(kind) ? (
    <ArrowUpRight />
  ) : kind === "Journal" || kind === "Imported" ? (
    <BookOpen />
  ) : (
    <ArrowDownLeft />
  );
// Older book services omit the projected fields until they restart.
export const numberOf = (a: R): string =>
  a.documentNumber || a.detail.invoice?.number || a.detail.sourceRef ||
  (a.ref?.startsWith("Twenty-") ? "" : a.ref) || a.num || ("Entry " + a.id);
export function allocationNumber(link: R, entries: R[]): string {
  const target = entries.find((entry) => entry.id === link.id);
  return target ? numberOf(target) : link.num;
}
export const status = (a: R, d: string) =>
  a.paymentState || legacyStatus(a, d);
// A correction keeps its original amount for audit. It is not a new payment.
export function historyStatus(row: R, today: string): string {
  const state = status(row, today);
  return ["Voided", "Reversed", "Offset"].includes(state) ? state : "";
}

const legacyStatus = (a: R, d: string) =>
  a.correction
    ? a.correction === "Void"
      ? "Voided"
      : "Reversed"
    : a.original
      ? "Offset"
      : ["Invoice", "Bill"].includes(a.kind)
        ? !a.balance
          ? "Paid"
          : a.due && a.due < d
            ? "Overdue"
            : a.links.length
              ? "Partial"
              : "Open"
        : a.day > d
          ? "Scheduled"
          : a.balance
            ? "Unapplied"
            : a.cleared.length
              ? "Cleared"
              : "Posted";
