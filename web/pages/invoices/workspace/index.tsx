import { customFieldKind } from "../../../shared/workspace";
import { Action } from "../../../ui";
import { Metrics, Toolbar } from "../../../shared/Toolbar";
import { useSelection } from "../../list-tools/selection";
import { useState } from "react";
import {
  IconPlus,
  IconSettings,
  IconPencil,
  IconDownload,
  IconCopy,
} from "twenty-ui/icon";
import { DocumentActions } from "../../sales-and-expenses";
import { surface, targetRecord, launch, settings } from "../../../host";
import { motion } from "../../../movement";
import { csv } from "../../../workflow-format";
import { numberOf, tones, SignedMoney, usd, status, historyStatus, dt, displayType } from "../../../format";
import { documentTotals } from "../../sales-and-expenses/totals";
import { exportDocuments } from "../../sales-and-expenses/documents";
import { canCopy, canEdit, canPay, paymentFor } from "../../../shared/transactions";
import { invoicePdf } from "../../../shared/api";

type Row = Record<string, any>;
export function DocumentTools({
  book,
  bookId,
  totals,
  kind,
  items,
  summaryItems,
  summaryBook,
  drafts,
}: {
  book: Row;
  bookId: string;
  totals: Row[];
  kind: string;
  items: Row[];
  summaryItems: Row[];
  summaryBook: Row;
  drafts: Row[];
}) {
  const { rows: picked, message } = useSelection(items, (a) => a.recordId);
  const [pending, setPending] = useState(false);
  const [error, fail] = useState("");
  const sale = kind === "Invoice";
  if (surface === "panel") {
    const row = items.find((a) => a.recordId === targetRecord);
    if (!row)
      return (
        <Toolbar role="status">
          No matching {(kind || "transaction").toLowerCase()} in this book.
        </Toolbar>
      );
    const sale = row.kind === "Invoice";
    const payable = !!paymentFor(row.kind);
    const history = historyStatus(row, book.today);
    const movement = motion(book.accounts, book.today)(row);
    async function download() {
      setPending(true);
      fail("");
      try {
        const url = URL.createObjectURL(await invoicePdf(bookId, row.id));
        const a = document.createElement("a");
        a.href = url;
        a.download = "invoice-" + row.id + ".pdf";
        a.click();
        setTimeout(() => URL.revokeObjectURL(url), 30000);
      } catch (e) {
        fail(e.message);
      } finally {
        setPending(false);
      }
    }
    return (
      <Toolbar className="record-tools">
        <div>
          {[displayType(row), numberOf(row), dt(row.day)]
            .filter(Boolean)
            .join(" · ")}
        </div>
        <div className="doc-row">
          {history ? (
            <>
              <span>{history} · {row.original ? "Offset amount" : "Original amount"}</span>
              <strong>{usd(row.displayTotal ?? row.total)}</strong>
            </>
          ) : (
            <>
              <span>{payable ? "Balance due" : movement.label || row.kind}</span>
              <strong>
                <SignedMoney
                  value={payable ? row.balance : movement.delta || row.total}
                  kind={!payable && movement.delta ? undefined : row.kind}
                />
              </strong>
            </>
          )}
        </div>
        <div className="doc-actions">
          {canPay(row) && (
            <Action
              className="primary"
              onClick={() => launch("pay", row.recordId)}
            >
              {sale ? "Receive payment" : "Pay bill"}
            </Action>
          )}
          <Action
            className="outline"
            onClick={() => launch("detail", row.recordId)}
          >
            {sale &&
            row.detail.invoice &&
            !row.imported &&
            canPay(row)
              ? "Details & delivery"
              : "Details"}
          </Action>
          {canEdit(row) && (
            <Action onClick={() => launch("edit", row.recordId)}>
              <IconPencil />
              Edit
            </Action>
          )}
          {canCopy(row) && (
            <Action
              aria-label={"Duplicate " + row.kind.toLowerCase()}
              title="Duplicate"
              onClick={() => launch("copy", row.recordId)}
            >
              <IconCopy />
              Duplicate
            </Action>
          )}
          {sale && !row.imported && !row.original && (
            <Action
              disabled={pending}
              aria-label="Download PDF"
              title="Download PDF"
              onClick={download}
            >
              <IconDownload />
              {pending ? "Preparing…" : "PDF"}
            </Action>
          )}
        </div>
        {error && <div role="alert">{error}</div>}
      </Toolbar>
    );
  }

  if (!kind) {
    const flow = motion(book.accounts, book.today);
    function download() {
      csv("transactions", [
        [
          "Date",
          "Number",
          "Type",
          "Name",
          "Amount",
          "Movement",
          "Bank change",
          "Money in",
          "Money out",
          "Open balance",
          "Status",
        ],
        ...picked.map((a) => {
          const { delta, label } = flow(a);
          return [
            a.day,
            numberOf(a),
            a.kind,
            a.party,
            a.total / 100,
            label,
            delta / 100,
            delta > 0 ? delta / 100 : "",
            delta < 0 ? -delta / 100 : "",
            a.balance / 100,
            status(a, book.today),
          ];
        }),
      ]);
    }
    return (
      <Toolbar>
        <div className="doc-row">
          <div className="doc-actions">
            {message ? (
              <span role="status">{message}</span>
            ) : picked.length ? (
              <Action className="outline" onClick={download}>
                <IconDownload />
                Export {picked.length} selected to CSV
              </Action>
            ) : (
              <span className="view-context">
                {!summaryBook.scopeState && (
                  <>
                    <b>
                      {summaryBook.filtered ? "Filtered" : "All"} transactions
                    </b>{" "}
                    · {summaryItems.length}
                  </>
                )}
              </span>
            )}
          </div>
          <div className="doc-actions">
            {!!drafts.length && (
              <Action onClick={() => launch("drafts")}>
                Drafts ({drafts.length})
              </Action>
            )}
            <Action onClick={() => settings("custom-fields", customFieldKind("Transactions"))}>
              Custom fields
            </Action>
            <Action className="primary" onClick={() => launch("create")}>
              <IconPlus />
              Create
            </Action>
          </div>
        </div>
        <Metrics
          scope={summaryBook}
          rows={totals
            .slice(0, 4)
            .map(({ label, count, amount, tone }) => [
              label + " · " + count,
              usd(amount),
              tones[tone],
            ])}
        />
      </Toolbar>
    );
  }
  const summary = documentTotals(summaryItems, book.today);
  const metrics = [
    ["Overdue", summary.overdue, tones.spent],
    ["Not due yet", summary.open, tones.collect],
    ["Partial payments", summary.partial, tones.pay],
    ["Paid in full", summary.paid, tones.received],
  ] as const;
  return (
    <Toolbar>
      <div className="doc-row">
        <div className="doc-actions">
          {message ? (
            <span role="status">{message}</span>
          ) : picked.length ? (
            <>
              <span>
                {picked.length} selected ·{" "}
                {usd(picked.reduce((n, a) => n + a.balance, 0))} due
              </span>
              <Action
                className="outline"
                onClick={() =>
                  exportDocuments(
                    kind,
                    picked,
                    book.customFields,
                    book.today,
                    status,
                  )
                }
              >
                <IconDownload />
                Export selected to CSV
              </Action>
            </>
          ) : (
            <span className="view-context">
              {!summaryBook.scopeState && (
                <>
                  <b>
                    {summaryBook.filtered ? "Filtered" : "All"}{" "}
                    {sale ? "invoices" : "bills"}
                  </b>{" "}
                  · {usd(summary.overdue + summary.open)} unpaid
                </>
              )}
            </span>
          )}
        </div>
        <div className="doc-actions">
          {drafts.length > 0 && (
            <Action onClick={() => launch("drafts")}>
              Drafts ({drafts.length})
            </Action>
          )}
          <Action onClick={() => settings("custom-fields", kind)}>
            Custom fields
          </Action>
          {sale && (
            <Action
              title="Invoice settings"
              aria-label="Invoice settings"
              onClick={() => settings("invoicing/branding", kind)}
            >
              <IconSettings />
            </Action>
          )}
          <DocumentActions
            documentKind={kind}
            label={"New " + kind.toLowerCase()}
            entry={(choice) => launch(choice === kind ? "new" : choice)}
          />
        </div>
      </div>
      <Metrics
        scope={summaryBook}
        rows={metrics.map(([label, value, color]) => [
          label,
          usd(value),
          color,
        ])}
      />
    </Toolbar>
  );
}
