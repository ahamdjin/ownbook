export function QuickBooksGuide({ combined }: { combined: boolean }) {
  return (
    <div className="import-guide">
      {combined ? (
        <p>
          Optional checks include the Journal, Account List, General
          Ledger and Trial Balance. Customer and vendor lists can fill
          missing contact details.
        </p>
      ) : (
        <>
          <dl
            className="report-guide"
            aria-label="Recommended reports for QuickBooks"
          >
            <div>
              <dt>QuickBooks export ZIP</dt>
              <dd>
                Include Journal, General Ledger and Trial Balance for
                date and balance checks
              </dd>
            </div>
            <div>
              <dt>Account List</dt>
              <dd>Account names, types and detail types</dd>
            </div>
            <div>
              <dt>Open Invoices</dt>
              <dd>Include if customers still owe you money</dd>
            </div>
            <div>
              <dt>Unpaid Bills</dt>
              <dd>Include if you still owe vendors money</dd>
            </div>
          </dl>
        </>
      )}
      <p>
        You can add separate customer, vendor and product lists. Keep each
        record in one list. For monthly checks, include Profit and Loss
        or Balance Sheet with account names and month headings.
      </p>
      <details className="backup-summary">
        <summary>How to export from QuickBooks</summary>
        <ol>
          <li>
            In QuickBooks Online, open <b>Settings → Export data</b>.
            Include all activity from the first entry through your
            closing date. Select Journal, General Ledger, Trial Balance
            and contact lists. Keep the ZIP intact.
          </li>
          <li>
            In <b>Reports</b>, export the Account List with account
            types and detail types. Use USD and accrual basis
            throughout.
          </li>
          <li>
            To restore amounts still due, export <b>Open Invoices</b>{" "}
            and
            <b> Unpaid Bills</b> through the same closing date. Include
            every customer and vendor, the grand total, names, dates,
            numbers, original amounts and balances.
          </li>
          <li>
            Include products, services and supporting documents if
            available. Use the full open balance reports for credits.
            For payments without credits, you can also supply a payment
            allocation CSV.
          </li>
        </ol>
      </details>
    </div>
  );
}
