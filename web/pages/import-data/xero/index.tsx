import { Checkbox, Action } from "../../../ui";
import { useEffect, useState } from "react";
import type { Row } from "../format";

export function XeroGuide({ combined }: { combined: boolean }) {
  return (
    <div className="import-guide">
      {combined ? (
        <p>
          Add a Trial Balance for the same organisation and closing date. We’ll
          compare each account with the existing journal. Other files stay in
          the archive.
        </p>
      ) : (
        <>
          <dl
            className="report-guide"
            aria-label="Recommended reports for Xero"
          >
            <div>
              <dt>Chart of Accounts</dt>
              <dd>Account codes, names and types</dd>
            </div>
            <div>
              <dt>Journal</dt>
              <dd>All entries from the first transaction onward</dd>
            </div>
            <div>
              <dt>Trial Balance</dt>
              <dd>Closing balances in USD for the same period</dd>
            </div>
            <div>
              <dt>Invoices and bills</dt>
              <dd>Include summaries for sales and purchases on credit</dd>
            </div>
          </dl>
          <details className="backup-summary">
            <summary>How to export from Xero</summary>
            <ol>
              <li>
                Export the Chart of Accounts as CSV with Code, Name and Type.
              </li>
              <li>
                In Reports, export the Journal from the first entry onward.
                Include Journal ID, Date, Source, Account Code, Debit and Credit
                on every line. For invoices, bills and payments, include Contact
                and the original document number.
              </li>
              <li>
                Export the Trial Balance in USD for the same closing date.
                Include a single pair of debit and credit columns and account
                codes.
              </li>
              <li>
                Export up to 500 transactions per batch. Upload all invoice and bill batches separately. Keep each
                document in one file. Include ContactName, InvoiceNumber,
                InvoiceDate, DueDate, Total and AmountDue. For multiple lines,
                include LineAmount on each row and TaxAmount when needed. Repeat
                the same document totals, or supply them once.
              </li>
            </ol>
            <p>
              For split payments, put the invoice or bill number on each
              receivable or payable line. Alternatively, add a CSV with Journal ID,
              Applied To and Amount Applied, one row per allocation. Include Date
              for credits applied later.
            </p>
            <p>
              Keep credit notes, prepayments and overpayments with their contact
              and reference. Include Type, Total and AmountDue. For monthly checks,
              add Profit and Loss or Balance Sheet with account names and month headings.
            </p>
          </details>
        </>
      )}
    </div>
  );
}

export function XeroConnection({
  api,
  save,
  busy,
}: {
  api: (path: string) => Promise<Row>;
  save: (payload: Row) => Promise<void>;
  busy: boolean;
}) {
  const [link, setLink] = useState<Row | null>(null);
  const [error, fail] = useState("");
  const [confirmed, confirm] = useState(false);
  useEffect(() => {
    let active = true;
    api("/imports/xero-connection")
      .then((value) => {
        if (active) setLink(value);
      })
      .catch(() => {
        if (active)
          fail(
            "Couldn’t check the Xero connection. You can still upload files.",
          );
      });
    return () => {
      active = false;
    };
  }, [api]);
  return (
    <>
      {link?.ready && (
        <div className="import-next">
          <strong>Read from your connected Xero organisation</strong>
          <label className="confirm-files">
            <Checkbox
              checked={confirmed}
              disabled={busy}
              onCheckedChange={(checked) => confirm(checked)}
            />
            I want to back up the organisation with ID {link.tenantId}.
          </label>
          <Action
            className="primary"
            disabled={busy || !confirmed}
            onClick={async () => {
              fail("");
              try {
                await save({ tenantId: link.tenantId, confirmed: true });
              } catch (e: any) {
                fail(e.message);
              }
            }}
          >
            Save Xero backup
          </Action>
        </div>
      )}
      {link && !link.ready && (
        <p className="import-hint">
          No Xero organisation connected. File imports are available offline.
        </p>
      )}
      {error && <p role="alert">{error}</p>}
    </>
  );
}
