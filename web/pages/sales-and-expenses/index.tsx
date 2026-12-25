import { InlineAction, Action, Picker, SplitAction } from "../../ui";
import { partyFor } from "../../movement";
import { documentActions } from "../../shared/workspace";
import workspace from "../../../twenty/workspace.json";
import { BillViews } from "../bills";
import { InvoiceStatus } from "../invoices";
import { EmployeesAndTime } from "../employees-and-time";
import { Controls, PagedRows } from "./view";
import { DocumentList } from "./documents";
import { OpeningInventory } from "../opening-inventory";
import { FormList } from "./estimates";
import {
  IconChevronRight as ChevronRight,
  IconPencil as PenLine,
} from "twenty-ui/icon";
import { DocumentTotals } from "./totals";
import { params, embedded } from "../../host";
import { usd, labels, R, status, dt } from "../../format";

const destinations = new Map(Object.entries(workspace.importedViews).map(([slug, page]) => [slug, page.title]));
export const importedView =
  location.pathname === "/twenty/transactions"
    ? destinations.get(params.get("view"))
    : undefined;

export function DocumentActions({
  documentKind,
  entry,
  label,
}: {
  documentKind: string;
  entry: (kind: string) => void;
  label: string;
}) {
  const options = documentActions(documentKind);
  return (
    <SplitAction
      label={label}
      menuLabel="More transaction types"
      onClick={() => entry(documentKind)}
      options={options.map(kind => ({ label: labels[kind], onClick: () => entry(kind) }))}
    />
  );
}

export function TransactionList({
  page,
  tab,
  totals,
  view,
  accounts,
  imported,
  flowFilter,
  choose,
  filterFlow,
  limit,
  datePicker,
  documentKind,
  scoped,
  today,
  query,
  setPeriod,
  setPartyFilter,
  partyFilter,
  current,
  search,
  entry,
  primary,
  tabs,
  forms,
  b,
  inPeriod,
  find,
  pageSize,
  showForm,
  saveAux,
  busy,
  visibleDrafts,
  open,
  draftParty,
  rows,
  id,
  period,
  q,
  recordPayment,
  table,
}: any) {
  const reset = () => {
    view.reset();
    query("");
    setPeriod("All dates");
    choose("All");
    filterFlow("All");
  };
  const standalone = !embedded || window.top === window;
  return (
    <>
      {page === "Transactions" &&
        tab !== "Drafts" &&
        ![
          "Estimates & orders",
          "Employees & time",
          "Opening inventory",
        ].includes(tab) && (
          <div className="cash-controls">
            <div className="document-summary">
              {totals
                .filter((t) => view.visible(t.label))
                .map((t) => (
                  <InlineAction
                    key={t.label}
                    className={t.tone}
                    aria-pressed={flowFilter === t.label}
                    onClick={() => {
                      filterFlow(flowFilter === t.label ? "All" : t.label);
                      limit(50);
                    }}
                  >
                    <span>
                      {t.label} · {t.count}
                    </span>
                    <b>{usd(t.amount)}</b>
                  </InlineAction>
                ))}
            </div>
            {standalone ? (
              <Controls
                view={{
                  ...view,
                  toggle: (name: string) => {
                    if (flowFilter === name) filterFlow("All");
                    view.toggle(name);
                  },
                  defaults: () => {
                    filterFlow("All");
                    view.defaults();
                  },
                }}
                items={current}
                accounts={accounts}
                today={today}
                reset={reset}
                filtered={
                  !!q ||
                  period !== "All dates" ||
                  flowFilter !== "All" ||
                  tab !== "All"
                }
                dates={datePicker}
                customDates={() => setPeriod("All dates")}
              />
            ) : (
              datePicker
            )}
          </div>
        )}
      {documentKind && (
        <>
          <DocumentTotals
            items={scoped}
            today={today}
            usd={usd}
            active={tab}
            select={(key) => {
              choose(key);
              query("");
              limit(50);
            }}
          />
          <div className="documents-toolbar">
            {documentKind === "Invoice" && (
              <InvoiceStatus
                {...{ tab, choose, limit, setPeriod, setPartyFilter }}
              />
            )}
            {datePicker}
            <label className="books-filter">
              {partyFor(documentKind)}
              <Picker
                aria-label="Filter by name"
                value={partyFilter}
                onChange={(e) => {
                  setPartyFilter(e.target.value);
                  limit(50);
                  if (tab === "Drafts") choose("All");
                }}
              >
                <option value="">
                  All {partyFor(documentKind)?.toLowerCase()}s
                </option>
                {Array.from(
                  new Set<string>(current.map((a) => a.party).filter(Boolean)),
                )
                  .sort()
                  .map((p) => (
                    <option key={p} value={p}>
                      {p}
                    </option>
                  ))}
              </Picker>
            </label>
            <label className="books-filter">Search{search}</label>
            {embedded && (
              <DocumentActions
                documentKind={documentKind}
                entry={entry}
                label={String(primary[0])}
              />
            )}
          </div>
        </>
      )}
      <section className="panel">
        {page === "Transactions" && (
          <div className="between tools">
            {!imported &&
              tabs([
                "All",
                "Sales",
                "Expenses",
                "Unpaid",
                "Overdue",
                "Drafts",
                ...(standalone && forms.length ? ["Estimates & orders"] : []),
                ...(standalone &&
                (b.sourceEmployees?.length || b.sourceTime?.length)
                  ? ["Employees & time"]
                  : []),
                ...(standalone && b.openingStock?.length
                  ? ["Opening inventory"]
                  : []),
              ])}
            {(tab === "Estimates & orders" ||
              (tab === "Employees & time" && !!b.sourceTime?.length)) &&
              datePicker}
            {search}
          </div>
        )}
        {page === "Bills" && <BillViews tabs={tabs} />}
        {tab === "Employees & time" && page === "Transactions" ? (
          <EmployeesAndTime book={b} find={find} inPeriod={inPeriod} />
        ) : tab === "Opening inventory" && page === "Transactions" ? (
          <OpeningInventory book={b} find={find} {...{ saveAux, busy, open }} />
        ) : tab === "Estimates & orders" && page === "Transactions" ? (
          <FormList
            rows={forms.filter(
              (f: R) =>
                inPeriod(f.day) &&
                find([
                  f.title,
                  f.party,
                  f.status,
                  f.sourceId,
                  f.amount,
                  ...f.categories.map((c: R) => c.name),
                ]),
            )}
            limit={pageSize}
            more={() => limit(pageSize + 100)}
            select={showForm}
          />
        ) : tab === "Drafts" ? (
          <>
            {visibleDrafts.map((x) => (
              <InlineAction
                className="row"
                key={x.id}
                onClick={() => open("entry", { ...x.payload, draft: x.id })}
              >
                <PenLine />
                {labels[x.payload.kind]} · {draftParty(x) || x.payload.day}
                {x.payload.invoice?.number && " · " + x.payload.invoice.number}
                {x.payload.invoice?.reference &&
                  " · " + x.payload.invoice.reference}
                {x.payload.ref && " · " + x.payload.ref}
                {x.payload.description && " · " + x.payload.description}
                <ChevronRight />
              </InlineAction>
            ))}
            {!visibleDrafts.length && (
              <p className="empty">No matching drafts.</p>
            )}
          </>
        ) : rows.length && documentKind ? (
          <DocumentList
            key={JSON.stringify([id, page, tab, period, partyFilter, q])}
            items={rows}
            definitions={b.customFields}
            kind={documentKind}
            limit={pageSize}
            more={() => limit(pageSize + 100)}
            openDetail={(a) => open("detail", { a })}
            pay={recordPayment}
            {...{ today, status, usd, dt }}
          />
        ) : !documentKind ? (
          <PagedRows
            key={JSON.stringify([id, tab, q, period, flowFilter, view.filters])}
            view={view}
            rows={rows}
            render={table}
          />
        ) : (
          <p className="empty">
            No matching {documentKind ? page.toLowerCase() : "transactions"}.
          </p>
        )}
      </section>
    </>
  );
}
