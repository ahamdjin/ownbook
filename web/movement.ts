// Only a net posting to bank accounts moves cash. A transfer between them
// nets to zero, and an invoice and its later receipt must never count twice.
type Entry = Record<string, any>;
export function motion(accounts: Entry[], today: string) {
  const banks = new Set(
    accounts.filter((a) => a.role === "BANK").map((a) => a.id),
  );
  return (a: Entry) => {
    // A void cancels both sides. Dated reversals still move cash.
    if (a.voided) return { delta: 0, label: "", tone: "" };
    // A future posting has no settled delta. Inspect its lines only to
    // distinguish scheduled cash from a transfer or a non-cash document.
    const delta = a.day <= today && a.cashDelta != null
      ? a.cashDelta
      : a.lines.reduce((n, l) => banks.has(l.account) ? n + l.value : n, 0);
    if (delta && a.day > today)
      return { delta: 0, label: "Scheduled", tone: "" };
    if (delta > 0) return { delta, label: "Money in", tone: "received" };
    if (delta < 0) return { delta, label: "Money out", tone: "spent" };
    if (a.balance && a.kind === "Invoice")
      return { delta: 0, label: "To collect", tone: "collect" };
    if (a.balance && a.kind === "Bill")
      return { delta: 0, label: "To pay", tone: "pay" };
    return { delta: 0, label: "", tone: "" };
  };
}
// Native activity views select the original documents by kind. Their dated
// reversals are separate journals, so resolve only those offsets in the full book.
export function activityDeltas(book: Entry, kind: string, selected: Entry[] = book.acts) {
  const move = motion(book.accounts, book.today);
  const ids = new Set<number>();
  for (const row of selected) {
    if (row.kind !== kind) continue;
    ids.add(row.id);
    if (row.offset != null) ids.add(row.offset);
  }
  return (book.acts as Entry[])
    .filter((row) => ids.has(row.id))
    .map((row) => move(row).delta)
    .filter(Boolean);
}

export function bankState(row: Entry, account: number, today: string) {
  const state = row.bankStates?.[account];
  if (state) return state;
  // Compatibility with books served by an earlier desktop release.
  if (row.voided) return "Voided";
  if (row.day > today) return "Scheduled";
  if (row.cleared.includes(account)) return "Reconciled";
  return row.marked?.includes(account) ? "Cleared" : "Open";
}

// Credit notes stay with the related party even when the monetary sign reverses.
export function partyFor(kind: string) {
  if (["Invoice", "Sale", "Receipt", "CreditMemo"].includes(kind)) return "Customer";
  if (["Bill", "Expense", "Payment", "VendorCredit"].includes(kind)) return "Vendor";
  return undefined;
}

export function matchesFlow(
  a: Entry,
  filter: string,
  flow: ReturnType<typeof motion>,
) {
  if (filter === "All") return true;
  if (filter === "Sales")
    return partyFor(a.kind) === "Customer";
  if (filter === "Expenses")
    return partyFor(a.kind) === "Vendor";
  return flow(a).label === filter;
}
