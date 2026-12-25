import workspace from "../../twenty/workspace.json";

type Row = Record<string, any>;
const documents = [workspace.pages.invoices, workspace.pages.bills];

export const paymentFor = (kind: string) =>
  documents.find(doc => doc.kind === kind)?.payment;
export const applicationTarget = (kind: string) =>
  documents.find(doc => doc.payment === kind || doc.credit === kind)?.kind;
export const isCredit = (kind: string) =>
  documents.some(doc => doc.credit === kind);

// SQLite returns 0/1 flags. A numeric zero in JSX becomes visible line text.
export function hasImportedQuantity(entry: Row, line: Row): boolean {
  return Boolean(entry.imported) && line.qty != null && line.rate != null;
}

export function isActiveDocument(a: Row) {
  return !a.correction && !a.original && !a.replacedBy && !a.voided;
}

export function canPay(a: Row) {
  return !!paymentFor(a.kind) && isActiveDocument(a) && a.balance > 0;
}

export function canApply(a: Row) {
  return (
    !!applicationTarget(a.kind) &&
    isActiveDocument(a) && a.balance > 0
  );
}

export function canCorrect(a: Row) {
  // The book rechecks the rule against the current register when saving.
  if (typeof a.correctionBlock === "string") return a.correctionBlock === "";
  // Older local services do not send a reason.
  return (
    isActiveDocument(a) && !a.imported && !a.detail.managed && !a.cleared.length &&
    (!a.links.length || documents.some(doc => doc.payment === a.kind))
  );
}

export function canVoid(a: Row) {
  // Review a manually cleared transaction in detail before correcting it.
  return canCorrect(a) && !a.marked?.length;
}

export function canEdit(a: Row) {
  return (
    !!paymentFor(a.kind) && canCorrect(a) &&
    !a.orderPortion && Array.isArray(a.detail.items)
  );
}

export function canCopy(a: Row) {
  return (
    ["Invoice", "Bill", "Sale", "Expense"].includes(a.kind) &&
    !a.imported && !a.detail.managed && !a.original && Array.isArray(a.detail.items)
  );
}
