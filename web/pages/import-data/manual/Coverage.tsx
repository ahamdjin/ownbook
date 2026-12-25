import { Action } from "../../../ui";
import { checkSummary } from "../format";
import { useRef, useState } from "react";
import { Reconcile } from "./Corrections";
import { ReportFields } from "./ReportFields";
import { assessCoverage } from "./assessCoverage";
import { Row } from "../format";

export function Coverage({
  busy,
  save,
  api,
  review,
  current,
  receipt,
  verified,
}: {
  busy: boolean;
  save: (p: Row) => Promise<void>;
  api: (path: string) => Promise<Row>;
  review: Row;
  current: Row;
  receipt: Row;
  verified: boolean;
}) {
  const originals: Row[] = review.originals || [];
  const fields: Row[] = review.customFields || [];
  const storage = !!review.storageOnly;
  const state = storage
    ? "Originals only"
    : review.blocked
      ? "Needs review"
      : verified
        ? checkSummary(review)
        : "Awaiting verification";
  const coverage = assessCoverage(review, current.provider);
  const missing = coverage.required
    .filter((r) => r.status !== "present")
    .map((r) => r.label);
  const optional = coverage.optional
    .filter((r) => r.status !== "present")
    .map((r) => r.label);
  const found = coverage.required.length - missing.length;
  const categoryIssues: Row[] = (receipt.coverage || []).filter(
    (row: Row) => row.state !== "saved" || row.warnings?.length,
  );
  function downloadReport() {
    const report = {
      company: current.name,
      provider: current.provider,
      capture: receipt.capture,
      period: receipt.period,
      state,
      accounting:
        verified && !storage && !review.blocked
          ? {
              currency: "USD",
              transactions: current.count,
              postingLines: current.lines,
              trialBalanceVerified: current.trialVerified,
              outstandingCents: current.outstandingCents,
            }
          : null,
      missingReports: storage ? [] : missing,
      additionalExportsToCheck: optional,
      fileReview: review,
      coverage: {
        ...coverage,
        categoryIssues,
        documentErrors: receipt.documentErrors || [],
      },
      limitation: coverage.limitation,
    };
    const url = URL.createObjectURL(
      new Blob([JSON.stringify(report, null, 2)], { type: "application/json" }),
    );
    const link = document.createElement("a");
    link.href = url;
    link.download =
      "OwnBook-coverage-" + receipt.capture.slice(0, 12) + ".json";
    link.click();
    setTimeout(() => URL.revokeObjectURL(url), 30000);
  }
  const [matchRequest, requestMatch] = useState(0);
  const fieldsPanel = useRef<HTMLDetailsElement>(null);
  const filesPanel = useRef<HTMLDetailsElement>(null);
  function openPanel(panel: HTMLDetailsElement | null) {
    if (!panel) return;
    panel.open = true;
    panel.querySelector("summary")?.focus({ preventScroll: true });
    panel.scrollIntoView({ block: "start" });
  }
  const links: Row[] = review.reportLinks || [];
  const unresolved = (attachment: boolean) =>
    links.reduce(
      (n, link) =>
        n +
        (!!review.reports[link.report]?.attachment === attachment
          ? link.unmatched
          : 0),
      0,
    );
  const rows = unresolved(false);
  const attachments = unresolved(true);
  return (
    <>
      <div className="between coverage-heading">
        <h3>Import summary</h3>
        <Action className="outline" onClick={downloadReport}>
          Download coverage report
        </Action>
      </div>
      <div className="file-coverage" aria-label="File coverage" role="region">
        {storage ? (
          <strong>
            {originals.length} originals saved {review.currency}
          </strong>
        ) : (
          <dl className="review-counts">
            <div>
              <dt>Original files</dt>
              <dd>{originals.length}</dd>
            </div>
            <div>
              <dt>Required reports</dt>
              <dd>
                {found} of {coverage.required.length}
              </dd>
            </div>
            <div>
              <dt>Unmatched rows</dt>
              <dd>
                {review.blocked || !review.reconciliation
                  ? "—"
                  : rows.toLocaleString()}
              </dd>
            </div>
            <div>
              <dt>Unlinked attachments</dt>
              <dd>
                {review.blocked || !review.reconciliation
                  ? "—"
                  : attachments.toLocaleString()}
              </dd>
            </div>
          </dl>
        )}
        {!storage &&
          !review.blocked &&
          review.reconciliation &&
          (rows > 0 || attachments > 0) && (
            <div className="resolve-links">
              {rows > 0 && (
                <Action
                  className="outline"
                  onClick={() => {
                    requestMatch((n) => n + 1);
                    openPanel(fieldsPanel.current);
                  }}
                >
                  Review unmatched rows
                </Action>
              )}
              {attachments > 0 && (
                <Action
                  className="outline"
                  onClick={() => openPanel(filesPanel.current)}
                >
                  Match attachments
                </Action>
              )}
            </div>
          )}
        {categoryIssues.length > 0 && (
          <details className="backup-summary">
            <summary>Categories to review ({categoryIssues.length})</summary>
            <ul>
              {categoryIssues.map((row, i) => (
                <li key={i}>
                  {row.label || row.name} ·{" "}
                  {row.state === "saved" ? "Saved with warnings" : row.state}
                </li>
              ))}
            </ul>
            <p>
              Check these categories in your source. Keep separate exports of
              any records you need.
            </p>
          </details>
        )}
        {verified && !storage && review.dateChecks === "Totals" && (
          <p className="coverage-notice">
            Matching balances alone cannot confirm every transaction date.{" "}
            {current.provider === "Xero"
              ? review.periodChecks?.some((c: Row) => c.checked > 0)
                ? "The statement comparisons below cover the listed periods."
                : "Add a monthly profit and loss report to compare income and expenses."
              : "Add the General Ledger to check individual postings by date."}
          </p>
        )}
        {review.periodChecks?.map((check: Row, i: number) => (
          <details key={i} className="backup-summary">
            <summary>
              {check.file} · {check.warning ? "Needs review" :
                `${check.checked} account values matched`}
            </summary>
            <p>{check.warning || check.periods.join(" · ")}</p>
            {!!check.unrecognized.length && (
              <p>Outside this check · {check.unrecognized.join(", ")}</p>
            )}
          </details>
        ))}
        {!!review.batchWarnings?.length && (
          <p className="coverage-notice">
            {review.batchWarnings.join(", ")} reached Xero’s 500-transaction export limit.
            Check for another batch before continuing.
          </p>
        )}
        {(review.allocations?.splitPayments > 0 || review.allocations?.credits > 0) && (
          <p>Split payments · {review.allocations.splitPayments} · Credits ·{" "}
            {review.allocations.credits} · Credit applications · {review.allocations.creditApplications}</p>
        )}
        {!!review.documentCounts?.length && (
          <p aria-label="Document totals">
            {review.documentCounts
              .map(
                (group: Row) =>
                  `${group.report} · ${group.documents} ${group.documents === 1 ? "document" : "documents"} from ${group.rows} ${group.rows === 1 ? "row" : "rows"}`,
              )
              .join(" · ")}
          </p>
        )}
        {coverage.actions.length > 0 && (
          <ul>
            {coverage.actions.map((action) => (
              <li key={action}>{action}</li>
            ))}
          </ul>
        )}
        <p>{coverage.limitation}</p>
      </div>
      {!storage && (
        <details
          className="backup-summary"
          open={missing.length > 0 || coverage.empty.length > 0}
        >
          <summary>
            Report checklist · {coverage.empty.length} empty ·{" "}
            {coverage.archived.length} archive only
          </summary>
          {(
            [
              ["Required for accounting", coverage.required],
              ["Additional exports", coverage.optional],
            ] as const
          ).map(([title, rows]) => (
            <div key={title}>
              <strong>{title}</strong>
              <ul>
                {rows.map((r) => (
                  <li key={r.label}>
                    {r.label} ·{" "}
                    {r.status === "present"
                      ? "Rows found"
                      : r.status === "empty"
                        ? "No rows"
                        : "Not detected"}
                  </li>
                ))}
              </ul>
            </div>
          ))}
          {!!coverage.empty.length && (
            <>
              <strong>Empty reports</strong>
              <ul>
                {coverage.empty.map((file, i) => (
                  <li key={i}>{file}</li>
                ))}
              </ul>
            </>
          )}
          {!!coverage.archived.length && (
            <>
              <strong>Archive only</strong>
              <ul>
                {coverage.archived.map((file: string, i: number) => (
                  <li key={i}>{file}</li>
                ))}
              </ul>
            </>
          )}
        </details>
      )}
      {!storage && (
        <Reconcile
          panel={filesPanel}
          token={current.id}
          review={review}
          busy={busy}
          save={save}
        />
      )}
      {!storage && (
        <ReportFields
          panel={fieldsPanel}
          matchRequest={matchRequest}
          revision={{ review, busy, save }}
          token={current.id}
          api={api}
          reports={review.reports || []}
          links={review.reportLinks || []}
        />
      )}
      {!!fields.length && (
        <details className="backup-summary">
          <summary>Custom fields detected ({fields.length})</summary>
          <ul>
            {fields.map((f, i) => (
              <li key={i}>
                {f.name} · {f.report} · {f.values} populated cells
              </li>
            ))}
          </ul>
          <p>
            Review the values after import. Imported fields are hidden from
            printed documents by default.
          </p>
        </details>
      )}
    </>
  );
}
