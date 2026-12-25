import { embedded } from "../../../host";
import { useState, useEffect, useMemo } from "react";
import { displayType, status, R } from "../../../format";
import { entriesFor } from "../../../settings/custom-fields/values";

export const documentStatuses = [
  "All", "Unpaid", "Overdue", "Not due yet", "Partial payments", "Paid", "Drafts",
];

export const summaries = [
  ["Money in", "received"],
  ["Money out", "spent"],
  ["To collect", "collect"],
  ["To pay", "pay"],
  ["Overdue invoices", "collect"],
  ["Overdue bills", "pay"],
] as const;
export const summaryNames: string[] = summaries.map(([label]) => label);
export function inSummary(
  row: R,
  label: string,
  movement: string,
  today: string,
) {
  if (label === "Overdue invoices" || label === "Overdue bills") {
    return (
      movement === (label === "Overdue invoices" ? "To collect" : "To pay") &&
      status(row, today) === "Overdue"
    );
  }
  return movement === label;
}
const columns = [
  "Date",
  "Name",
  "Status",
  "Amount",
  "Due date",
  "Open balance",
  "Reference",
  "Memo",
  "Accounts",
];
export const sizes = [10, 25, 50, 100];
const initial = { size: 50, choices: {} as Record<string, boolean> };
const blank = {
  type: "",
  state: "",
  party: "",
  account: "",
  min: "",
  max: "",
  from: "",
  to: "",
  custom: "",
  value: "",
};
function read(key: string) {
  try {
    const saved = JSON.parse(localStorage.getItem(key) || "null");
    if (
      saved &&
      sizes.includes(saved.size) &&
      saved.choices &&
      typeof saved.choices === "object"
    )
      return saved as typeof initial;
  } catch {}
  return initial;
}
export function useTransactionView(book: string, definitions: R[]) {
  const key = "ledger.transactions.v1." + book;
  const standalone = !embedded || window.top === window;
  const [saved, save] = useState(() => ({ key, data: read(key) }));
  const [error, fail] = useState(false);
  const [filters, set] = useState(blank);
  const [panel, show] = useState("");
  useEffect(() => {
    set(blank);
    show("");
    fail(false);
  }, [key]);
  const data = useMemo(
    () => (standalone ? (saved.key === key ? saved.data : read(key)) : initial),
    [saved, key, standalone],
  );
  const fields = useMemo(
    () => (definitions || []).filter((f) => f.active),
    [definitions],
  );
  const options = columns
    .map((name) => ({
      key: name,
      label: name,
      defaultOn: !["Reference", "Memo", "Accounts"].includes(name),
    }))
    .concat(
      fields.map((f) => ({
        key: "field:" + f.id,
        label: f.label,
        defaultOn: !!f.column,
      })),
    );
  function persist(next: typeof initial) {
    save({ key, data: next });
    try {
      localStorage.setItem(key, JSON.stringify(next));
      fail(false);
    } catch {
      fail(true);
    }
  }
  function visible(name: string) {
    const v = data.choices[name];
    return typeof v === "boolean"
      ? v
      : (options.find((o) => o.key === name)?.defaultOn ??
          !name.startsWith("Overdue "));
  }
  function matches(a: R, today: string, amount: number) {
    const f = filters;
    return (
      (!f.type || displayType(a) === f.type) &&
      (!f.state || status(a, today) === f.state) &&
      (!f.party || a.party === f.party) &&
      (!f.account || a.lines.some((l: R) => String(l.account) === f.account)) &&
      (!f.from || a.day >= f.from) &&
      (!f.to || a.day <= f.to) &&
      (!f.min || amount >= Math.round(Number(f.min) * 100)) &&
      (!f.max || amount <= Math.round(Number(f.max) * 100)) &&
      (!f.custom ||
        (String(entriesFor(a)[f.custom]?.value ?? "")
          .toLowerCase()
          .includes(f.value.trim().toLowerCase()) &&
          String(entriesFor(a)[f.custom]?.value ?? "").trim() !== ""))
    );
  }
  return {
    filters,
    visible,
    matches,
    options,
    fields,
    panel,
    show,
    error,
    size: data.size,
    change: (v: Partial<typeof blank>) => set((old) => ({ ...old, ...v })),
    reset: () => set(blank),
    defaults: () => persist(initial),
    toggle: (name: string) =>
      persist({
        ...data,
        choices: { ...data.choices, [name]: !visible(name) },
      }),
    resize: (size: number) => persist({ ...data, size }),
  };
}
export type View = ReturnType<typeof useTransactionView>;
