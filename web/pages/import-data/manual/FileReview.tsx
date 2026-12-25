import { OriginalFiles } from "./OriginalFiles";
import { Coverage } from "./Coverage";
import { PaymentMatches } from "./PaymentMatches";
import type { FileImportProps } from "./index";
import type { Row } from "../format";

const reportLabels: Record<string, string> = {
  BankReconciliation: "Bank reconciliation",
  Accounts: "Chart of accounts",
  Allocations: "Payment and credit allocations",
  OpenInvoices: "Open Invoices",
  UnpaidBills: "Unpaid Bills",
  Account: "Account List",
  GeneralLedger: "General Ledger",
  TrialBalance: "Trial Balance",
  Item: "Products and services",
  Items: "Products and services",
  Applications: "Payment matches",
  Vendor: "Vendors",
  Customer: "Customers",
};

export function FileReview({
  current,
  receipt,
  busy,
  save,
  verified,
  api,
}: FileImportProps & { verified: boolean; api: (path: string) => Promise<Row> }) {
  const review = receipt?.fileReview;
  const xero = current?.provider === "Xero";
  const present = new Set(
    review?.reports?.filter((r: Row) => r.rows > 0).map((r: Row) => r.kind),
  );
  const checks = [
    "GeneralLedger",
    "TrialBalance",
    "Journal",
    "Account",
    "OpenInvoices",
    "UnpaidBills",
  ]
    .filter((key) =>
      review?.manual
        ? ["GeneralLedger", "TrialBalance"].includes(key) && present.has(key)
        : review?.checks?.includes(key),
    )
    .map((key) => reportLabels[key] || key);
  const archiveOnly =
    review?.reports.filter(
      (r: Row) =>
        r.kind === "Archive only" ||
        (!review.manual && !review.checks?.includes(r.kind)),
    ) || [];
  return (
    <>
      {review && (
        <section
          className="file-review-section"
          aria-label={xero ? "Xero file review" : "QuickBooks file review"}
        >
          {review.manual && (
            <Coverage
              busy={busy}
              save={(p) => save({ ...p, revisionOf: receipt!.capture })}
              api={api}
              review={review}
              current={current!}
              receipt={receipt!}
              verified={verified}
            />
          )}
          {verified && checks.length > 0 && (
            <p aria-label="Matched reports">
              <strong>
                {review.manual
                  ? "Journal checked against"
                  : "Matched with connected records"}
              </strong>
              {" · "}
              {checks.join(" · ")}
            </p>
          )}
          {!xero &&
            review.manual &&
            !review.blocked &&
            review.closingBalances > 0 && (
              <p role="status" className="coverage-notice">
                <strong>Balances from closing reports</strong> ·{" "}
                {review.closingBalances} records reconciled by customer or
                vendor. Open a record to see the supporting balances. Where
                several payments could match, no individual links were assumed.
              </p>
            )}
          {!xero && review.manual && !review.blocked && (
            <p>
              {["OpenInvoices", "UnpaidBills"].map((key) => {
                const check = review.openChecks?.[key];
                const name =
                  key === "OpenInvoices" ? "Open invoices" : "Unpaid bills";
                return (
                  <span key={key}>
                    {name} ·{" "}
                    {check
                      ? check.count + " matched"
                      : "No separate report checked"}
                    .{" "}
                  </span>
                );
              })}
            </p>
          )}
          {!!review.nonpostingLines && !review.blocked && (
            <p>
              {review.nonpostingLines} zero-value lines matched the General
              Ledger. They remain in the original files and add no money to the
              book.
            </p>
          )}
          {!review.manual && !!archiveOnly.length && (
            <p className="coverage-notice">
              {archiveOnly.length === 1
                ? "One file or sheet was saved only as an original"
                : archiveOnly.length +
                  " files or sheets were saved only as originals"}
              . Check the uploaded reports below before relying on this book.
            </p>
          )}
          {review.pending?.length > 0 && (
            <PaymentMatches
              pending={review.pending}
              company={current.name}
              capture={receipt.capture}
              busy={busy}
              save={save}
            />
          )}
          {!review.storageOnly && (
            <details className="backup-summary">
              <summary>
                Review {review.reports.length} uploaded reports and files
              </summary>
              {review?.dateOrder && (
                <p>
                  Dates read as{" "}
                  {review.dateOrder === "DMY"
                    ? "day / month / year"
                    : "month / day / year"}
                  . ISO dates stay unchanged.
                </p>
              )}
              <ul>
                {review.reports.map((r: Row, i: number) => (
                  <li key={i}>
                    {r.file} ·{" "}
                    {!review.manual && !review.checks?.includes(r.kind)
                      ? "Archive only"
                      : r.table?.inferred
                        ? "Source table"
                        : reportLabels[r.kind] || r.kind}{" "}
                    {r.rows > 0 && " · " + r.rows + " rows"}
                  </li>
                ))}
              </ul>
              {!review.manual && (
                <p>
                  Keep the backup ZIP and capture ID. Files marked Archive
                  only are preserved without creating entries.
                </p>
              )}
            </details>
          )}
          <OriginalFiles capture={current.id} originals={review.originals ?? []} />
        </section>
      )}
    </>
  );
}
