import type { Row } from "../format";

type Requirement = [string, ...string[]];
const quickbooks: Requirement[] = [
  ["Account List", "Account"],
  ["Journal", "Journal"],
  ["General Ledger or Trial Balance", "GeneralLedger", "TrialBalance"],
];
const xero: Requirement[] = [
  ["Chart of Accounts", "Accounts"],
  ["Journal", "Journal"],
  ["Trial Balance", "TrialBalance"],
];
const extras: Requirement[] = [
  ["Open Invoices", "OpenInvoices"],
  ["Unpaid Bills", "UnpaidBills"],
  ["Customers", "Customer"],
  ["Vendors", "Vendor"],
  ["Products and services", "Item"],
];
const xeroExtras: Requirement[] = [
  ["Invoices", "Invoices"],
  ["Bills", "Bills"],
  ["Contacts", "Contacts"],
  ["Products and services", "Items"],
];

export function assessCoverage(review: Row, provider: string) {
  const storage = !!review.storageOnly;
  const reports: Row[] = storage ? [] : review.reports || [];
  const isXero = provider === "Xero";
  const required = storage ? [] : isXero ? xero : quickbooks;
  const optional = storage ? [] : isXero ? xeroExtras : extras;
  function check([label, ...kinds]: Requirement) {
    const matches = reports.filter((r) => kinds.includes(r.kind));
    const status = !matches.length
      ? "missing"
      : matches.some((r) => r.rows > 0)
        ? "present"
        : "empty";
    return { label, status, files: matches.map((r) => r.file) };
  }
  const core = required.map(check);
  const additional = optional.map(check);
  const missing = core
    .filter((c) => c.status === "missing")
    .map((c) => c.label);
  const absent = additional
    .filter((c) => c.status === "missing")
    .map((c) => c.label);
  // A nonempty alternative can satisfy the balance check while its companion is empty.
  const empty = reports
    .filter(
      (r) =>
        r.kind !== "Archive only" &&
        r.rows === 0 &&
        r.table?.duplicateOf == null,
    )
    .map((r) => r.file);
  const reportOnly = reports
    .filter((r) => r.table?.inferred)
    .map((r) => r.file);
  const archived = storage
    ? (review.originals || []).map((f: Row) => f.name)
    : reports
        .filter((r) => r.kind === "Archive only" && !r.table)
        .map((r) => r.file);
  const actions: string[] = [];
  if (storage) {
    actions.push(
      "Start a new import with accounting reports to create a working book. These originals were saved without reading their contents.",
    );
  } else {
    if (missing.length)
      actions.push(
        "Add the required exports for the same company and period — " +
          missing.join(", ") +
          ".",
      );
    if (empty.length)
      actions.push(
        "Check the date range and filters on each empty report. Replace the original upload if you expected rows.",
      );
    if (review.pending?.length)
      actions.push(
        "Review " +
          review.pending.length +
          (review.pending.length === 1
            ? " unmatched payment"
            : " unmatched payments") +
          " before verifying balances.",
      );
    else if (review.blocked && !missing.length) actions.push(review.blocked);
    if (absent.length)
      actions.push(
        "If you use these records, add their exports — " +
          absent.join(", ") +
          ".",
      );
    const unmatched = (review.reportLinks || [])
      .filter((link: Row) => reports[link.report]?.table)
      .reduce((count: number, link: Row) => count + link.unmatched, 0);
    if (unmatched)
      actions.push(
        `${unmatched} report ${unmatched === 1 ? "row needs" : "rows need"} a match. Choose a record or keep the original separately.`,
      );
    if (reportOnly.length && !unmatched)
      actions.push(
        "Review extra fields in " +
          reportOnly.join(", ") +
          ". These tables do not create transactions.",
      );
    if (
      reports.some(
        (r) => r.kind === "Archive only" && !r.table && !r.attachment,
      )
    )
      actions.push(
        "Check files saved as originals only. They did not create entries.",
      );
  }
  return {
    required: core,
    optional: additional,
    missing,
    absent,
    empty,
    archived,
    reportOnly,
    actions,
    limitation: storage
      ? "Only the uploaded originals were saved. Accounting checks were skipped."
      : "Compare the saved originals with your source, including attachments and PDFs. Balance checks cannot detect files you never supplied.",
  };
}
