import { customFieldKind } from "../../shared/workspace";
import { Action } from "../../ui";
import { Metrics, Toolbar } from "../../shared/Toolbar";
import { BankSelection } from "../bank-transactions/selection";
import { listMetrics } from "./metrics";
import { IconChevronDown, IconListDetails, IconPlus } from "twenty-ui/icon";
import { SignedMoney, dt, R } from "../../format";
import { surface, targetRecord, launch, settings } from "../../host";

const labels: Record<string, string> = {
  "Chart of accounts": "Account balances",
  "Account register": "Bank register",
  Reconciliation: "Match statement",
  Recurring: "Schedule actions",
  Reports: "Run report",
  Planning: "Budgets, jobs & loans",
  Portfolio: "Trades & rates",
  "Import data": "Import & review",
  "Estimates & orders": "View documents",
  "Employees & time": "View details",
  "Opening inventory": "View inventory",
};

export function ListTools({
  page,
  summary,
  book,
  expanded,
  toggle,
  busy,
  editing,
}: {
  page: string;
  summary: R;
  book: R;
  expanded: boolean;
  toggle: () => void;
  busy: boolean;
  editing: boolean;
}) {
  const chart = page === "Chart of accounts";
  const bank = page === "Account register" || page === "Reconciliation";
  const account =
    chart && book.reports.trial.find((r: R) => r.recordId === targetRecord);
  if (surface === "panel")
    return (
      <Toolbar className="doc-row" expanded={expanded} editing={editing}>
        {account ? (
          <>
            <span>
              {account.group} · <SignedMoney value={account.net} />
            </span>
            <Action
              className="outline"
              onClick={() => launch("account", targetRecord)}
            >
              Edit account
            </Action>
          </>
        ) : (
          "This account is unavailable."
        )}
      </Toolbar>
    );
  const metrics = listMetrics(summary, page);
  const missing =
    (page === "Employees & time" && !book.workforceSummary) ||
    (page === "Opening inventory" && !book.openingStock?.length) ||
    (page === "Estimates & orders" && !book.sourceForms?.length);
  const period = dt(book.reports.start) + " – " + dt(book.reports.end);
  const info: Record<string, string> = {
    "Chart of accounts":
      book.reports.trial.length + " accounts · " + dt(book.reports.end),
    "Account register": "Bank activity · " + period,
    Reconciliation: "Bank activity · " + period,
    Recurring: "Recurring transactions",
    Reports: period,
    Planning: "Budgets and projects",
    Portfolio: "Investments",
    "Import data": book.company.name,
    "Opening inventory": "Alpha · Opening balances only",
    "Estimates & orders": "Alpha · Imported documents only",
  };
  return (
    <Toolbar expanded={expanded} editing={editing}>
      <div className="doc-row">
        <span className="view-context">
          {!expanded && (summary.filtered || summary.scopeState)
            ? summary.filtered
              ? "Filtered · " + page
              : page
            : missing
              ? page === "Employees & time"
                ? "No employee or time records imported."
                : "Alpha · No " + page.toLowerCase() + " imported."
              : info[page] || page}
        </span>
        <div className="doc-actions">
          {chart && (
            <Action onClick={() => settings("custom-fields", customFieldKind(page))}>
              Custom fields
            </Action>
          )}
          <Action
            className={
              missing || chart || bank || page === "Recurring" || expanded
                ? "outline"
                : "primary"
            }
            aria-expanded={expanded}
            aria-controls="accounting-workflow"
            disabled={busy}
            onClick={toggle}
          >
            {expanded ? <IconListDetails /> : <IconChevronDown />}
            {page === "Import data" && expanded
              ? "View imported records"
              : expanded
                ? "View records"
                : labels[page] || page}
          </Action>
          {chart && (
            <Action className="primary" onClick={() => launch("account")}>
              <IconPlus />
              New account
            </Action>
          )}
          {bank && !expanded && (
            <Action className="primary" onClick={() => launch("statement")}>
              Import statement
            </Action>
          )}
          {page === "Recurring" && (
            <Action className="primary" onClick={() => launch("create")}>
              <IconPlus />
              Create
            </Action>
          )}
          {missing && !expanded && (
            <Action
              className="primary"
              onClick={() => settings("import-data", "")}
            >
              Import data
            </Action>
          )}
        </div>
      </div>
      {!expanded && metrics.length > 0 && (
        <Metrics scope={summary} rows={metrics} />
      )}
      {!expanded && page === "Account register" && (
        <BankSelection book={book} />
      )}
    </Toolbar>
  );
}
