import { Checkbox, Dialog, InputGroup, Chip, InlineAction, Action, Picker, TextField, Tabs } from "./ui";
import { customFieldKind, documentActions, documentKindFor, documentPages, initializeWorkspace, initialPage, launch, pages, preferredBook, rememberBook, prepareWorkspace, openBoundWorkspace, refreshWorkspaceDirectory, watchWorkspaceDirectory, notifyWorkspaceChange, notifyBookUpdate, watchBookUpdates, widget } from "./shared/workspace";
import { canApply, canCopy, canCorrect, canEdit, canPay, canVoid, paymentFor, applicationTarget, hasImportedQuantity, isCredit } from "./shared/transactions";
import { Products } from "./pages/products-and-services";
import { InventoryCounts } from "./pages/opening-inventory/inventory-counts";
import {
  ActivityHeader,
  activityPage,
} from "./pages/sales-and-expenses/activity";
import { openSupport } from "./shared/support";
import { AllocationHelp } from "./pages/sales-and-expenses/reconciliation";
import { Connections } from "./pages/sales-and-expenses/connections";
import { useListScope } from "./pages/list-tools/scope";
import { ListTools } from "./pages/list-tools";
import { DocumentTools } from "./pages/invoices/workspace";
import { Overview } from "./pages/overview";
import { useReportPeriod } from "./pages/reports/period";
import { Reports } from "./pages/reports";
import {
  useTransactionView,
  summaries,
  inSummary,
} from "./pages/sales-and-expenses/view/model";
import { TransactionList, importedView } from "./pages/sales-and-expenses";
import { Contacts } from "./pages/contacts";
import { Reconcile } from "./pages/reconcile";
import { Recurring } from "./pages/recurring";
import {
  entriesFor,
  FieldInputs,
  FieldManager,
  FieldValues,
  rawFields,
  resetContactFields,
  searchFields,
} from "./settings/custom-fields/values";
import { DeliveryPanel } from "./pages/invoices/delivery";
import { InvoiceEditor } from "./pages/invoices/editor";
import { fileUrl } from "./pages/invoices/preview";
import { IconSettings } from "twenty-ui/icon";
import { PrintDocument } from "./pages/sales-and-expenses/documents";
import { allocationNumber, numberOf } from "./format";
import { FormDetail } from "./pages/sales-and-expenses/estimates";
import { ImportData } from "./pages/import-data";
import { parties } from "./directory";
import { Register } from "./pages/bank-transactions";
import { Planning } from "./pages/planning";
import { Portfolio } from "./pages/portfolio";
import { frequencies } from "./workflow-format";
import { ExtraForm } from "./workflows";
import {
  IconBook2 as NotebookTabs,
  IconCalendarWeek as CalendarRange,
  IconChartLine as ChartNoAxesCombined,
} from "twenty-ui/icon";
import React, { useState, useEffect, useRef } from "react";
import { createRoot } from "react-dom/client";
import {
  IconLayoutDashboard as LayoutDashboard,
  IconFileText as ReceiptText,
  IconFileCheck as ScrollText,
  IconSwitchHorizontal as ArrowRightLeft,
  IconUsers as Users,
  IconCoins as Landmark,
  IconBook as BookOpen,
  IconRefresh as RefreshCcw,
  IconChartBar as ChartColumn,
  IconPlus as Plus,
  IconChevronDown as ChevronsUpDown,
  IconChevronRight as ChevronRight,
  IconArrowUpRight as ArrowUpRight,
  IconArrowDown as ArrowDownLeft,
  IconDatabase as HardDrive,
  IconBuildingSkyscraper as Building2,
  IconX as X,
  IconCheck as Check,
  IconPrinter as Printer,
  IconSearch as Search,
  IconLayoutSidebar as Menu,
} from "twenty-ui/icon";
import { Lookup, RecordLink } from "./twenty";
import "./style.css";
import "twenty-ui/style.css";
import { Chart } from "./pages/chart-of-accounts";
import { OverviewSettings, useOverview, customize } from "./settings/dashboard";
import { motion, matchesFlow, partyFor } from "./movement";
import "../brand/colors.css";
import "../brand/twenty-theme.css";
import "./accounting.css";
import "./books.css";
import { BookSettings } from "./settings";
import "./settings/style.css";
import { bookClient } from "./shared/api";
import { params, host, embedded, workspaceHandoff, surface, targetRecord, intent, finish, settings as openSettings, sendHost, listenHost, localService } from "./host";
import {
  SignedMoney,
  displayType,
  labels,
  usd,
  dt,
  dec,
  plus,
  pretty,
  sum,
  filter,
  icon,
  status,
  historyStatus,
} from "./format";
type R = Record<string, any>;
const icons = {
  overview: LayoutDashboard,
  invoices: ReceiptText,
  bills: ScrollText,
  transactions: ArrowRightLeft,
  contacts: Users,
  accounts: BookOpen,
  register: NotebookTabs,
  reconciliation: Landmark,
  recurring: RefreshCcw,
  reports: ChartColumn,
  planning: CalendarRange,
  portfolio: ChartNoAxesCombined,
  migration: HardDrive,
  settings: IconSettings,
};
initializeWorkspace();
const api = bookClient();
const hasWorkspaceBindings = (directory: R) =>
  embedded && !!directory.books?.some((book) => book.origin);
function App() {
  const startImport = initialPage === "Import data" && surface === "summary";
  const [expanded, expand] = useState(startImport);
  const [opened, markOpened] = useState(startImport);
  const inline =
    surface === "summary" &&
    (!["Transactions", "Invoices", "Bills"].includes(initialPage) ||
      !!importedView);
  const [list, setList] = useState<R>({}),
    [baseBook, set] = useState<R>(null),
    [id, select] = useState(""),
    [page, go] = useState(initialPage),
    [m, modal] = useState<R>(
      widget === "workspaces" ? { type: "books" } : null,
    ),
    [error, err] = useState(""),
    [busy, wait] = useState(false),
    [workspaceProgress, setWorkspaceProgress] = useState(""),
    [msg, toast] = useState(""),
    [q, query] = useState(""),
    [tab, choose] = useState(importedView || "All"),
    [menu, show] = useState(false);
  const [re, rec] = useState<R>({ selected: [] }),
    [range, dates] = useState<R>({}),
    [report, rpt] = useState("Profit & loss");
  const [manageKind, manage] = useState("");
  const [pageSize, limit] = useState(50);
  const reportsTab = useReportPeriod(baseBook, page === "Reports", !!surface);
  const b = reportsTab.book;
  const prefs = useOverview(id);
  const view = useTransactionView(id, b?.customFields);
  const imported = page === "Transactions" && !!importedView;
  const [flowFilter, filterFlow] = useState("All");
  const [period, setPeriod] = useState("All dates");
  const [partyFilter, setPartyFilter] = useState("");
  const summaryBook = useListScope(b, surface === "summary", importedView || page);
  const loadRequest = useRef(0);
  const api = React.useMemo(() => bookClient(id), [id]);
  async function checkBook() {
    if (busy) return;
    wait(true);
    err("");
    try {
      const result = await api("/" + id + "/check");
      if (embedded) sendHost({type:"ledger:setup", step:"verify"});
      toast(
        "Verified " +
          result.entries +
          " transactions across " +
          result.accounts +
          " accounts",
      );
    } catch (e) {
      err(e.message);
    } finally {
      wait(false);
    }
  }
  async function load(key?: string, switching = false) {
    const request = ++loadRequest.current;
    const l = await api();
    const bound = hasWorkspaceBindings(l);
    if (bound) {
      const assigned = l.books.find((x) => x.origin === host);
      if (!assigned || (key && assigned.id !== key))
        throw Error("No book is connected to this workspace.");
      key = assigned.id;
    }
    key = key || preferredBook();
    if (!l.books.some((x) => x.id === key)) {
      if (switching)
        throw Error("This book is no longer available. Reopen the book list.");
      key = l.books[0].id;
    }
    const data = await api("/" + key + (surface ? "?native=true" : ""));
    if (request !== loadRequest.current) return;
    if (bound) {
      const company = l.books.find((x) => x.id === key)?.name;
      sendHost({ type: "ledger:company", company });
    }
    if (embedded && !widget && !surface) {
      const step = initialPage === "Settings" && params.get("page") === "invoicing/branding"
        ? "branding"
        : ({Invoices:"invoices", Reports:"reports"} as Record<string,string>)[initialPage];
      if (step) sendHost({type:"ledger:setup", step});
    }
    setList(l);
    select(key);
    reportsTab.reset();
    set(data);
    if (!bound) rememberBook(key, switching, l.books);
    dates({ start: data.reports.start, end: data.today });
    rec({ selected: [] });
    return data;
  }
  useEffect(() => {
    load().catch((e) => err(e.message));
  }, []);
  const pinned = hasWorkspaceBindings(list);
  useEffect(() => {
    const liveView = (surface && surface !== "form") ||
      (widget && !["customize", "workspaces"].includes(widget));
    if (!id || !liveView) return;
    return watchBookUpdates(id, pinned, () => {
      load().catch((e) => err(e.message));
    });
  }, [id, pinned]);
  useEffect(() => {
    if (!id || m?.type !== "books" || busy) return;
    let latest = 0;
    const refresh = () => {
      const request = ++latest;
      const bookRequest = loadRequest.current;
      void refreshWorkspaceDirectory(
        id, api, () => request === latest && bookRequest === loadRequest.current, setList, err,
      );
    };
    const unsubscribe = watchWorkspaceDirectory(refresh);
    refresh();
    return () => {
      ++latest;
      unsubscribe();
    };
  }, [id, m?.type, api, busy]);
  useEffect(() => {
    if (msg) {
      const t = setTimeout(() => toast(""), 3500);
      return () => clearTimeout(t);
    }
  }, [msg]);
  function route(name: string) {
    if (widget) return launch(name);
    if (page === "Reports" && name !== page) {
      reportsTab.reset();
      dates({ start: baseBook.reports.start, end: baseBook.reports.end });
    }
    go(name);
    filterFlow("All");
    setPartyFilter("");
    setPeriod("All dates");
    query("");
    choose(name === "Transactions" ? importedView || "All" : "All");
    view.reset();
    view.show("");
    show(false);
    limit(50);
    err("");
    window.scrollTo(0, 0);
  }
  function open(type: string, p: R = {}) {
    if (widget && widget !== "workspaces" && type === "books")
      return sendHost("ledger:workspaces");
    if (widget && widget !== "workspaces")
      return launch(
        type === "new" ? "Create" : "Transactions",
        p.a?.id,
      );
    modal({ ...p, type });
    err("");
  }
  useEffect(() => {
    if (widget !== "workspaces" || !m) return;
    const unsubscribe = listenHost(event => {
      if (event.data === "ledger:workspace-dismiss") close();
    });
    const onKey = (event: KeyboardEvent) => {
      if (event.key !== "Escape" || event.defaultPrevented || event.isComposing) return;
      event.preventDefault();
      close();
    };
    window.addEventListener("keydown", onKey);
    sendHost("ledger:workspace-ready");
    return () => {
      unsubscribe();
      window.removeEventListener("keydown", onKey);
    };
  }, [busy, m?.type]);
  function close() {
    if (!busy) {
      if (surface === "form") return finish();
      if (widget === "workspaces") {
        if (m?.type !== "books") {
          err("");
          modal({ type: "books" });
          return;
        }
        sendHost("ledger:close");
        return;
      }
      modal(null);
      err("");
    }
  }
  const [pending, setPending] = useState("");
  useEffect(() => {
    if (surface || !id || m || busy || !(b?.directory || b?.directoryWarning))
      return;
    let current = true;
    const refresh = async () => {
      try {
        if (page === "Reports") {
          const { start, end } = b.reports;
          await reportsTab.run(api, id, { start, end }, err, true);
          return;
        }
        const fresh = await api("/" + id);
        if (current) set(fresh);
      } catch (e) {
        if (current) err(e.message);
      }
    };
    window.addEventListener("focus", refresh);
    return () => {
      current = false;
      window.removeEventListener("focus", refresh);
    };
  }, [id, b, m, busy, page]);
  async function saveAux(p: R) {
    if (busy) return;
    wait(true);
    err("");
    try {
      const result = await api("/" + id, {
        ...p,
        request: crypto.randomUUID(),
        version: b.company.version,
      });
      const book = await load(id);
      notifyBookUpdate(id);
      return { ...result, book };
    } catch (e) {
      err(e.message);
    } finally {
      wait(false);
    }
  }
  async function action(p: R, success = "Saved") {
    if (busy) return;
    wait(true);
    err("");
    try {
      if (p.op === "switch" || p.op === "create") {
        const destination = p.op === "switch"
          ? list.books.find((book) => book.id === p.id)?.origin
          : undefined;
        const handoff = await workspaceHandoff(destination);
        const created = await prepareWorkspace({...p, ...handoff}, api, setWorkspaceProgress);
        const key = created.id;
        if (embedded && p.op === "create" && p.source && key)
          sendHost({type:"ledger:setup",step:"bringData"});
        if (pinned) {
          if (key === id) {
            if (widget === "workspaces")
              sendHost("ledger:close");
            else modal(null);
            return;
          }
          try {
            await openBoundWorkspace(key, handoff, api, setWorkspaceProgress);
          } catch (error) {
            if (p.op !== "create") throw error;
            // The book already exists. Reopen the live list so a retry switches
            // to its ID instead of resubmitting the creation or import form.
            modal({ type: "books" });
            err(`“${p.name.trim()}” was created. Select it to try opening it again. ${error.message}`);
          }
          return;
        }
        setPending(created.warning || "");
        await load(key, true);
        route(
          initialPage === "Import data" && !inline && p.op === "create"
            ? "Transactions"
            : initialPage,
        );
      } else {
        const result = await api("/" + id, {
          ...p,
          request: crypto.randomUUID(),
          version: p.op === "company" ? p.version : b.company.version,
        });
        setPending(result.warning || "");
        if (p.op === "company") notifyWorkspaceChange();
        if (surface === "form" || inline) {
          notifyBookUpdate(id);
          finish(true, result.warning);
          return;
        }
        await load(id);
        notifyBookUpdate(id);
      }
      if (page === "Invoices" || page === "Bills") {
        if (p.op === "draft" && belongsToPage(p.kind)) {
          choose("Drafts");
          setPeriod("All dates");
          setPartyFilter("");
          query("");
        } else if (
          (p.op === "post" || p.op === "editDocument") &&
          belongsToPage(p.kind) &&
          (tab === "Drafts" || p.kind === documentKind)
        ) {
          choose("All");
          setPeriod("All dates");
          setPartyFilter("");
          query("");
        }
      }
      if (widget === "workspaces") {
        sendHost("ledger:close");
      } else modal(null);
      toast(success);
    } catch (e) {
      err(e.message);
    } finally {
      setWorkspaceProgress("");
      wait(false);
    }
  }
  useEffect(() => {
    if (!embedded || !id || (widget && widget !== "summary")) return;

    const create = (e: MessageEvent) => {
      if (
        page === "Reports" && surface === "summary" &&
        e.data?.type === "ledger:report"
      ) {
        const target = b?.reportRows?.find((row: R) => row.recordId === e.data.record);
        if (target?.title) {
          rpt(target.title);
          markOpened(true);
          expand(true);
        }
        return;
      }
      if (
        e.data?.type === "ledger:related" &&
        !busy &&
        !m
      ) {
        const { kind, uid } = e.data;
        if (
          !["companies", "people", "opportunities"].includes(kind) ||
          !/^[a-f0-9-]{36}$/.test(uid)
        )
          return;
        if (kind === "opportunities") {
          open("related", { loading: true });
          api("/crm/opportunities/" + uid)
            .then((record) =>
              modal((old) =>
                old?.type === "related" ? { type: "related", record } : old,
              ),
            )
            .catch((e) =>
              modal((old) =>
                old?.type === "related"
                  ? { type: "related", failure: e.message }
                  : old,
              ),
            );
        } else
          open("related", {
            record: b?.directory?.find(
              (r) => r.source === kind && r.uid === uid,
            ),
          });
        return;
      }
      if (
        e.data === "ledger:create" &&
        !busy &&
        !m
      )
        open("new");
    };
    const unsubscribe = listenHost(create);
    sendHost("ledger:ready");
    return unsubscribe;
  }, [id, busy, m, b, page]);
  useEffect(() => {
    if (!b || !id || surface !== "form") return;
    const a = current.find((row) => row.recordId === targetRecord);
    if (intent === "related") return;
    if (intent === "source") {
      const source = b.sourceForms?.find((f: R) => f.recordId === targetRecord);
      if (source) showForm(source);
      else err("This source document is unavailable in this book.");
      return;
    }
    if (
      activityPage &&
      intent === activityPage.kind &&
      !activityPage.source
    ) {
      entry(intent);
      return;
    }
    if (intent === "bank-detail" || intent === "bank-void") {
      const row = current.find((a) => Object.hasOwn(a.bankRows || {}, targetRecord));
      if (!row) err("No matching bank transaction in this book.");
      else if (intent === "bank-detail") open("detail",{a:row});
      else if (canVoid(row)) open("correct",{id:row.id,a:row,mode:"Void",day:today});
      else err("This transaction is protected.");
      return;
    }
    if (intent === "entry") {
      const row = current.find((a) => String(a.id) === targetRecord);
      if (row) open("detail", { a: row });
      else err("No matching transaction in this book.");
      return;
    }
    if (intent === "create") open("new");
    else if (intent === "statement")
      open("import", { bank: bankId, format: "ISO" });
    else if (intent === "account") {
      const account = A.find((a) => a.recordId === targetRecord);
      if (!targetRecord) open("account", { role: "BANK" });
      else if (account)
        open("account", { ...account, custom: rawFields(account.custom) });
      else err("Account unavailable in this book.");
    } else if (intent === "new" && documentKind) entry(documentKind);
    else if (documentActions(documentKind).includes(intent)) entry(intent);
    else if (intent === "drafts") open("drafts");
    else if (a && intent === "detail") open("detail", { a });
    else if (a && intent === "pay" && canPay(a)) recordPayment(a);
    else if (a && intent === "edit" && canEdit(a)) editDocument(a);
    else if (a && intent === "copy" && canCopy(a)) duplicateDocument(a);
    else
      err(
        "This action is no longer available. Refresh the list and try again.",
      );
  }, [id]);
  useEffect(() => {
    if (embedded && (b || error) && surface !== "form" && surface !== "panel")
      sendHost("ownbook:painted");
  }, [Boolean(b || error)]);
  if (!b)
    return (
      <main>
        {error || <span role="status" aria-label="Opening local books" />}
        {error && surface === "form" && <Action onClick={close}>Close</Action>}
      </main>
    );
  const {
    accounts,
    contacts,
    acts,
    statements,
    schedules,
    drafts,
    company,
    today,
    reports,
  } = b;
  if (page === "Settings")
    return (
      <BookSettings
        key={id}
        {...{
          b,
          id,
          api,
          saveAux,
          checkBook,
          action,
          busy,
          error,
          err,
          toast,
          msg,
        }}
        reload={() => load(id)}
      />
    );
  if (widget === "customize")
    return <OverviewSettings key={id} id={id} name={company.name} />;
  const flow = motion(accounts, today);
  const bank = accounts.filter((a) => a.role === "BANK");
  const acc = (i: number) => accounts.find((a) => a.id == i)?.name;
  const bankId = Number(re.bank || bank[0].id),
    endDay = re.day && re.day < today ? re.day : today;
  const last = statements.find((s) => s.account === bankId),
    opening = last?.closing || 0;
  const net = (a: R) =>
    sum(
      a.lines.filter((l) => l.account === bankId),
      (l) => l.value,
    );
  const available = acts.filter(
    (a) =>
      net(a) && !a.voided && !a.cleared.includes(bankId) && a.day <= endDay,
  );
  const diff =
    Math.round(Number(re.closing || 0) * 100) -
    opening -
    sum(
      available.filter((a) => re.selected.includes(a.id)),
      net,
    );
  const invoices = filter(acts, "Invoice"),
    bills = filter(acts, "Bill");
  const unpaid = [...invoices, ...bills]
    .filter(canPay)
    .sort((a, z) => (a.due || "9999").localeCompare(z.due || "9999"));
  const find = (a: any) => String(a).toLowerCase().includes(q.toLowerCase());
  const match = (a: R) =>
    find([
      a.num,
      ...searchFields(a),
      a.detail.sourceRef,
      a.detail.deposit?.parts.map((part: R) => [
        part.description,
        part.sourceId,
      ]),
      a.depositLinks?.map((link: R) => link.reference),
      a.detail.invoice?.number,
      a.detail.invoice?.reference,
      displayType(a),
      a.party,
      a.detail.description,
      a.kind,
      a.ref,
      ...a.lines.map((x) => acc(x.account)),
    ]);
  const A = reports.trial,
    pl = reports.pl,
    bs = reports.bs,
    cash = reports.cash;
  const profit = (pl.Income || 0) - (pl.Expenses || 0);
  const documentKind = documentKindFor(page);
  const belongsToPage = (kind: string) =>
    !documentKind ||
    kind === documentKind ||
    kind === paymentFor(documentKind);
  const draftParty = (x: R) =>
    contacts.find((c) => c.id == x.payload.contact)?.name;
  const visibleDrafts = drafts.filter(
    (x) =>
      belongsToPage(x.payload.kind) &&
      find([
        ...Object.values(x.payload.custom || {}),
        x.payload.ref,
        x.payload.invoice?.number,
        x.payload.invoice?.reference,
        x.payload.kind,
        x.payload.description,
        draftParty(x),
      ]),
  );
  const current =
    documentKind ? filter(acts, documentKind) : acts;
  const inPeriod = (date: string) =>
    period === "All dates" ||
    (!!date &&
      date <= today &&
      (period === "This month"
        ? date.slice(0, 7) === today.slice(0, 7)
        : period === "This year"
          ? date.slice(0, 4) === today.slice(0, 4)
          : date >= plus(today, -29)));
  const scoped = documentKind
    ? current.filter(
        (a) =>
          !a.replacedBy &&
          inPeriod(a.day) &&
          (!partyFilter || a.party === partyFilter),
      )
    : current;
  const inTab = (a: R) =>
    tab === "All" ||
    (["Sales", "Expenses"].includes(tab) && matchesFlow(a, tab, flow)) ||
    (tab === "Unpaid" && canPay(a)) ||
    (tab === "Not due yet" && canPay(a) && (!a.due || a.due >= today)) ||
    (tab === "Partial payments" && canPay(a) && a.links.length > 0) ||
    tab === status(a, today) ||
    tab === a.kind;
  const activity =
    page === "Transactions" && !imported && tab !== "Drafts"
      ? acts.filter(
          (a) =>
            inPeriod(a.day) &&
            inTab(a) &&
            (!q || match(a)) &&
            view.matches(a, today, Math.abs(flow(a).delta) || a.total),
        )
      : [];
  const summaryItems = summaryBook.filtered && !inline
    ? summaryBook.acts.filter((row: R) => !documentKind || row.kind === documentKind)
    : current;
  const totals = summaries.map(([label, tone]) => {
    const subset = (summaryBook.filtered ? summaryItems : activity).filter((a) =>
      inSummary(a, label, flow(a).label, today),
    );
    return {
      label,
      tone,
      amount: sum(subset, (a) => Math.abs(flow(a).delta) || a.balance),
      count: subset.length,
    };
  });
  const rows = documentKind
    ? scoped.filter((a) => match(a) && inTab(a))
    : flowFilter === "All"
      ? activity
      : activity.filter((a) => inSummary(a, flowFilter, flow(a).label, today));
  function entry(kind: string, a?: R, defaults: R = {}) {
    const person = partyFor(kind);
    const account = accounts.find(
      (x) =>
        x.role ===
        (person === "Customer" ? "OPERATING_REVENUE" : "OPERATING_EXPENSE"),
    ).id;
    open("entry", {
      kind,
      day: today,
      due: plus(today, 30),
      contact: a?.contact || "",
      bank: bank[0].id,
      items: kind === "Journal" || applicationTarget(kind) ? [] : [{ account, amount: "" }],
      lines: [{ account: bank[0].id }, { account }],
      amount: a ? dec(a.balance) : "",
      autoApply: a ? { id: a.id, balance: a.balance } : null,
      allocations: a ? [{ id: a.id, amount: dec(a.balance) }] : [],
      ...defaults,
    });
  }
  function recordPayment(a: R) {
    if (!canPay(a)) return;
    if (a.detail.foreignTotal) {
      open("settle", {
        kind: paymentFor(a.kind),
        id: a.id,
        units: dec(a.foreignRemaining),
        currency: a.detail.currency,
        rate: a.detail.rate,
        day: today,
        bank: bank[0].id,
      });
    } else entry(paymentFor(a.kind), a);
  }
  function duplicateDocument(a: R) {
    open("entry", {
      kind: a.kind,
      custom: rawFields(a.detail.custom),
      day: today,
      due: plus(today, 30),
      contact: a.contact || "",
      bank:
        a.lines.find((l) => bank.some((x) => x.id === l.account))?.account ||
        bank[0].id,
      items: a.detail.items.map((r) => ({
        ...r,
        amount: r.foreignAmount || r.amount,
      })),
      ...(a.detail.invoice
        ? {
            invoice: {
              ...a.detail.invoice,
              number: "",
              files: [],
              reference: "",
              branding: undefined,
              pricing: undefined,
            },
          }
        : {}),
      description: a.detail.description,
      job: a.detail.job || "",
      currency: a.detail.currency || "",
      rate: a.detail.rate || "",
      taxRate: a.detail.taxRate || "",
    });
  }
  function editDocument(a: R) {
    entry(a.kind, undefined, {
      id: a.id,
      editing: a.num,
      contact: a.contact,
      day: a.day,
      due: a.due,
      opportunityId: a.opportunityId,
      dealLinks: a.dealLinks,
      ref: a.detail.invoice ? a.ref : a.ref || a.num,
      invoice: a.detail.invoice,
      custom: rawFields(a.detail.custom),
      description: a.detail.description,
      job: a.detail.job || "",
      items: a.detail.items.map((r: R) => ({
        ...r,
        account: r.account,
        description: r.description,
        amount: r.foreignAmount || r.amount,
      })),
      currency: a.detail.currency || "",
      rate: a.detail.rate || "",
      taxRate: a.detail.taxRate || "",
    });
  }
  function change(p: R) {
    modal({ ...m, ...p });
  }
  function field(name: string, key: string, type = "text", req = true) {
    return (
      <label>
        {name}
        <TextField
          type={type}
          required={req}
          value={m[key] ?? ""}
          onChange={(e) => {
            const v = e.target.value;
            if (key === "amount" && m.autoApply) {
              change({
                amount: v,
                allocations:
                  +v > 0
                    ? [
                        {
                          id: m.autoApply.id,
                          amount: dec(
                            Math.min(Math.round(+v * 100), m.autoApply.balance),
                          ),
                        },
                      ]
                    : [],
              });
            } else change({ [key]: v });
          }}
          {...(type === "number" ? { min: 0.01, step: 0.01 } : {})}
        />
      </label>
    );
  }
  function options(items: any[]) {
    return items.map((a) => (
      <option key={a.id} value={a.id}>
        {a.name}
      </option>
    ));
  }
  function table(items: R[], short = false) {
    const shown = (name: string) => short || view.visible(name);
    const extras = ["Reference", "Memo", "Accounts"].filter(
      (x) => !short && shown(x),
    );
    const fields = short
      ? []
      : view.fields.filter((f) => shown("field:" + f.id));
    return (
      <div className="scroll">
        <table>
          <thead>
            <tr>
              <th>Type / No.</th>
              {shown("Date") && <th>Date</th>}
              {shown("Name") && <th>Name</th>}
              {shown("Status") && <th>Status</th>}
              {shown("Amount") && <th className="right">Amount</th>}
              {!short && shown("Due date") && <th>Due date</th>}
              {!short && shown("Open balance") && (
                <th className="right">
                  {page === "Transactions" ? "Open balance" : "Balance due"}
                </th>
              )}
              {extras.map((k) => (
                <th key={k}>{k}</th>
              ))}
              {fields.map((f) => (
                <th key={f.id}>{f.label}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {(short ? items.slice(0, prefs.count) : items).map((a) => {
              const movement = flow(a);
              const outstanding = ["collect", "pay"].includes(movement.tone);
              return (
                <tr key={a.id} onClick={() => open("detail", { a })}>
                  <td>
                    <InlineAction className="tid">
                      <i className={movement.tone}>
                        {movement.delta > 0 ? (
                          <ArrowDownLeft />
                        ) : movement.delta < 0 ? (
                          <ArrowUpRight />
                        ) : a.kind === "Invoice" ? (
                          <ReceiptText />
                        ) : a.kind === "Bill" ? (
                          <ScrollText />
                        ) : (
                          <BookOpen />
                        )}
                      </i>
                      <span>
                        {displayType(a)} <small>{numberOf(a)}</small>
                      </span>
                    </InlineAction>
                  </td>
                  {shown("Date") && <td>{dt(a.day)}</td>}
                  {shown("Name") && <td>{a.party || a.detail.description}</td>}
                  {shown("Status") && (
                    <td>
                      <Chip variant="soft" truncate={false}>
                        {status(a, today)}
                      </Chip>
                    </td>
                  )}
                  {shown("Amount") && (
                    <td
                      className={
                        "right strong movement " +
                        (!short && outstanding ? "" : movement.tone)
                      }
                    >
                      {movement.label && (short || !outstanding) && (
                        <small>{movement.label}</small>
                      )}
                      <SignedMoney
                        value={short && outstanding ? a.balance : movement.delta || (a.displayTotal ?? a.total)}
                        kind={movement.delta ? undefined : a.kind}
                      />
                    </td>
                  )}
                  {!short && shown("Due date") && (
                    <td>{a.due ? dt(a.due) : "—"}</td>
                  )}
                  {!short && shown("Open balance") && (
                    <td
                      className={
                        "right movement " + (outstanding ? movement.tone : "")
                      }
                    >
                      {outstanding && <small>{movement.label}</small>}
                      {a.balance ? <SignedMoney value={a.balance} kind={a.kind} /> : "—"}
                    </td>
                  )}
                  {extras.map((k) => (
                    <td key={k} className="cf-cell">
                      {(k === "Reference"
                        ? a.detail.invoice?.reference ||
                          a.ref ||
                          a.detail.sourceRef
                        : k === "Memo"
                          ? a.detail.description
                          : Array.from(
                              new Set(a.lines.map((l: R) => acc(l.account))),
                            ).join(", ")) || "—"}
                    </td>
                  ))}
                  {fields.map((f) => (
                    <td className="cf-cell" key={f.id}>
                      {entriesFor(a)[f.id]?.value ?? "—"}
                    </td>
                  ))}
                </tr>
              );
            })}
          </tbody>
        </table>
        {!items.length && <p className="empty">No transactions to show.</p>}
      </div>
    );
  }
  const metrics = {
    "Bank accounts": [cash.closing, "Account register"],
    "Unpaid invoices": [sum(invoices), "Invoices"],
    "Unpaid bills": [sum(bills), "Bills"],
    "Net income · YTD": [profit, "Reports"],
    "Income · YTD": [pl.Income || 0, "Reports"],
    "Expenses · YTD": [pl.Expenses || 0, "Reports"],
    "Overdue invoices": [
      sum(invoices.filter((a) => status(a, today) === "Overdue")),
      "Invoices",
    ],
    "Overdue bills": [
      sum(bills.filter((a) => status(a, today) === "Overdue")),
      "Bills",
    ],
  };
  const upcoming = unpaid.filter(
    (a) =>
      prefs.due === "All" ||
      prefs.due === a.kind + "s" ||
      (prefs.due === "Overdue" && status(a, today) === "Overdue"),
  );
  const overview = page === "Overview" && (
    <Overview
      {...{
        widget,
        prefs,
        metrics,
        route,
        b,
        reports,
        today,
        upcoming,
        open,
        table,
        acts,
        flow,
      }}
    />
  );
  const search = (
    <InputGroup
      size={documentKind ? "md" : "sm"}
      className="record-search"
      startElement={<Search size={14} />}
    >
      <TextField
        variant="plain"
        aria-label="Search"
        placeholder="Search records"
        value={q}
        onChange={(e) => query(e.target.value)}
      />
    </InputGroup>
  );
  const tabs = (arr: string[]) => (
    <Tabs
      items={arr}
      tab={flowFilter === "All" ? tab : ""}
      set={(value) => {
        choose(value);
        filterFlow("All");
        limit(50);
        if (value === "Drafts") {
          view.reset();
          view.show("");
          setPeriod("All dates");
          setPartyFilter("");
        }
      }}
    />
  );
  const footer = (label: string, draft = false, disabled = false) => (
    <footer>
      <Action type="button" onClick={close}>
        Cancel
      </Action>
      {draft && (
        <Action
          type="button"
          className="outline"
          onClick={() => action({ ...m, op: "draft" }, "Draft saved")}
        >
          Save draft
        </Action>
      )}
      <Action className="primary" disabled={busy || disabled}>
        {label}
      </Action>
    </footer>
  );
  async function preview(p: R) {
    if (busy) return;
    wait(true);
    err("");
    try {
      change({ preview: await api("/" + id + "/preview", p) });
    } catch (e) {
      err(e.message);
    } finally {
      wait(false);
    }
  }
  function fromCRM(r: R, draft?: R) {
    if (draft) return open("entry", { ...draft.payload, draft: draft.id });
    const customers = parties(b, "Customer");
    const customer =
      customers.find(
        (c) => c.crm_source === "companies" && c.crm_id === r.company,
      ) ||
      customers.find((c) => c.crm_source === "people" && c.crm_id === r.person);
    const revenue = accounts.find((c) => c.role === "OPERATING_REVENUE");
    entry("Invoice", undefined, {
      opportunityId: r.uid,
      dealLinks: { personId: r.person, companyId: r.company },
      description: r.name,
      contact: customer?.id || "",
      crmParty: r.party,
      items: [{ account: revenue.id, description: r.name, amount: r.amount }],
    });
  }
  const forms = b.sourceForms || [];
  function showForm(row: R) {
    open("sourceForm", { row });
  }
  function form() {
    if (m.type === "drafts")
      return (
        <div>
          {visibleDrafts.map((d) => (
            <Action
              className="row"
              key={d.id}
              onClick={() => open("entry", { ...d.payload, draft: d.id })}
            >
              {labels[d.payload.kind]} · {draftParty(d) || d.payload.day}{" "}
              {d.payload.invoice?.number || d.payload.ref}{" "}
              {d.payload.description}
            </Action>
          ))}
          {!visibleDrafts.length && <p>No drafts</p>}
        </div>
      );
    if (m.type === "sourceForm") {
      const row = forms.find((f: R) => f.id === m.row.id);
      if (!row) return <p>Reopen the form in its original book.</p>;
      return (
        <FormDetail
          key={row.id}
          row={row}
          book={id}
          acts={acts}
          busy={busy}
          detail={(a) => open("detail", { a })}
          draft={async (quantities?: string[]) => {
            const saved = row.draft
              ? { id: row.draft, book: b }
              : await saveAux({
                  op: "draft",
                  fromSourceForm: row.id,
                  quantities,
                });
            const draft = saved?.book?.drafts.find((d: R) => d.id === saved.id);
            if (draft) open("entry", { ...draft.payload, draft: draft.id });
          }}
        />
      );
    }
    if (m.type === "related") {
      const r = m.record;
      if (!r)
        return (
          <p role="status">
            {m.loading
              ? "Loading opportunity…"
              : m.failure ||
                "This record is unavailable in the current workspace."}
          </p>
        );
      const deal = r.source === "opportunities";
      const key = r.source === "people" ? "personId" : "companyId";
      const ids = contacts
        .filter((c) => c.crm_source === r.source && c.crm_id === r.uid)
        .map((c) => c.id);
      const matches = (x: R) =>
        deal
          ? x.opportunityId === r.uid ||
            (x.kind === "Invoice" && !x.imported && x.ref === "Twenty-" + r.uid)
          : ids.includes(x.contact) || x.dealLinks?.[key] === r.uid;
      const linked = acts.filter(matches);
      const pending = drafts.filter((d) => matches(d.payload));
      const invoice = linked.find((a) => a.kind === "Invoice" && !a.correction);
      const create = (kind: string) => {
        const role = kind === "Invoice" ? "Customer" : "Vendor";
        const party = parties(b, role).find(
          (c) => c.crm_source === r.source && c.crm_id === r.uid,
        );
        if (party) entry(kind, undefined, { contact: party.id });
      };
      return (
        <div className="crm-lookup related-record">
          <div>
            <h3>{r.name}</h3>
            <small>
              {deal
                ? [
                    r.party,
                    pretty(r.stage || ""),
                    r.amount && usd(Math.round(Number(r.amount) * 100)),
                  ]
                    .filter(Boolean)
                    .join(" · ")
                : r.email || r.address}
            </small>
          </div>
          <div className="related-actions">
            {deal ? (
              invoice ? (
                <Action
                  className="primary"
                  onClick={() => open("detail", { a: invoice })}
                >
                  View invoice
                </Action>
              ) : pending.length ? (
                <Action
                  className="primary"
                  onClick={() => fromCRM(r, pending[0])}
                >
                  Review draft
                </Action>
              ) : r.amount && (r.company || r.person) ? (
                <Action className="primary" onClick={() => fromCRM(r)}>
                  Create invoice
                </Action>
              ) : (
                <p>
                  Add a company or point of contact and a positive USD amount to
                  this opportunity.
                </p>
              )
            ) : (
              <>
                <Action className="primary" onClick={() => create("Invoice")}>
                  New invoice
                </Action>
                <Action onClick={() => create("Bill")}>New bill</Action>
                <Action onClick={() => create("Expense")}>New expense</Action>
              </>
            )}
            <RecordLink kind={r.source} uid={r.uid} />
          </div>
          <h3>Transactions</h3>
          {!pending.length && !linked.length && <p>No transactions yet.</p>}
          {pending.map((d) => (
            <InlineAction
              key={d.id}
              className="row"
              onClick={() => open("entry", { ...d.payload, draft: d.id })}
            >
              {icon(d.payload.kind)}
              <span>
                {labels[d.payload.kind]} · Draft
                <small>{d.payload.description}</small>
              </span>
              <b>Review</b>
            </InlineAction>
          ))}
          {linked.map((a) => (
            <InlineAction
              className="row"
              key={a.id}
              onClick={() => open("detail", { a })}
            >
              {icon(a.kind)}
              <span>
                {labels[a.kind] || a.kind} · {numberOf(a)}
                <small>
                  {dt(a.day)} · {status(a, today)}
                </small>
              </span>
              <b><SignedMoney value={a.displayTotal ?? a.total} kind={a.kind} /></b>
            </InlineAction>
          ))}
        </div>
      );
    }
    if (m.type === "lookup")
      return (
        <Lookup
          {...{
            api,
            acts,
            drafts,
            select: fromCRM,
          }}
        />
      );
    if (
      [
        "settle",
        "correct",
        "reopen",
        "job",
        "loan",
        "terms",
        "import",
        "schedule",
        "quote",
        "trade",
        "check",
      ].includes(m.type)
    )
      return <ExtraForm {...{ b, m, action, change, close, busy, preview }} />;
    const { type, a } = m,
      kind = a?.kind || m.kind;
    const startingSource =
      type === "create" && list.sources.find((s) => s.id === m.source);
    const existing = startingSource?.workspaces?.[0];
    const credit = isCredit(kind);
    const target = applicationTarget(kind);
    const pay = !!target,
      doc = !!paymentFor(kind),
      journal = kind === "Journal";
    const person = partyFor(kind);
    const patch = (k: string, i: number, p: R) =>
      change({ [k]: m[k].map((r, j) => (j === i ? { ...r, ...p } : r)) });
    function allocations() {
      const outstanding = filter(acts, target).filter(
        (a) =>
          a.contact == m.contact &&
          canPay(a) &&
          !a.detail.foreignTotal &&
          a.day <= (m.day || today),
      );
      return (
        <>
          <h3>Apply to {target.toLowerCase()}s</h3>
          {credit && (
            <p>
              {usd(Math.round(Number(m.amount) * 100))} available. Applying
              credit does not move cash.
            </p>
          )}
          {!outstanding.length && (
            <p>No open {target.toLowerCase()}s for this contact.</p>
          )}
          <AllocationHelp rows={outstanding} form={m} change={change} />
          {outstanding.map((a) => (
            <label className="allocate" key={a.id}>
              <span>
                {numberOf(a)} · {dt(a.day)}
                <small>{usd(a.balance)} open</small>
              </span>
              <TextField
                aria-label={"Apply " + numberOf(a)}
                type="number"
                min="0"
                max={dec(a.balance)}
                placeholder="0.00"
                step=".01"
                value={m.allocations.find((x) => x.id === a.id)?.amount ?? ""}
                onChange={(e) =>
                  change({
                    autoApply: null,
                    allocations: [
                      ...m.allocations.filter((x) => x.id !== a.id),
                      ...(+e.target.value
                        ? [{ id: a.id, amount: e.target.value }]
                        : []),
                    ],
                  })
                }
              />
            </label>
          ))}
          <p>
            Unapplied after posting{" "}
            <b>
              {usd(
                Math.round(100 * Number(m.amount || 0)) -
                  sum(m.allocations, (x) => Math.round(100 * Number(x.amount))),
              )}
            </b>
          </p>
        </>
      );
    }
    if (type === "new") {
      const descriptions = {
        Invoice: "Bill a customer who will pay later",
        Receipt: "Apply a payment to an invoice",
        Sale: "Record a sale paid on the spot",
        Expense: "Record a purchase already paid",
        Bill: "Enter a vendor bill to pay later",
        Payment: "Record payment of an existing bill",
        Journal: "Post debits and credits directly",
      };
      return (
        <div className="create-groups">
          {[...documentPages.map(({ kind, actions }) => ({
            group: partyFor(kind) === "Customer" ? "Customers · Money in" : "Vendors · Money out",
            items: [kind, ...actions],
          })), { group: "Accounting", items: ["Journal"] }].map(({ group, items }) => (
            <section key={group}>
              <h3>{group}</h3>
              {items.map((k) => (
                <InlineAction
                  key={k}
                  className="create-choice"
                  onClick={() => entry(k)}
                >
                  {icon(k)}
                  <span>
                    {labels[k]}
                    <small>{descriptions[k]}</small>
                  </span>
                </InlineAction>
              ))}
              {group.startsWith("Customers") && b.directory && (
                <InlineAction
                  className="create-choice"
                  onClick={() => open("lookup")}
                >
                  <Users />
                  <span>
                    Invoice from opportunity
                    <small>Use an existing CRM deal</small>
                  </span>
                </InlineAction>
              )}
            </section>
          ))}
        </div>
      );
    }
    const unmatched = b.directory ? contacts.filter((c) => !c.crm_id) : [];
    if (type === "linkParty") {
      const local = unmatched.find((c) => c.id == m.id);
      const available = parties(b, local?.kind).filter((c) =>
        String(c.id).startsWith("crm:"),
      );
      return (
        <form
          onSubmit={(e) => {
            e.preventDefault();
            action(
              { op: "linkParty", id: local.id, contact: m.contact },
              "Record linked",
            );
          }}
        >
          <label>
            Book record
            <Picker
              value={m.id}
              onChange={(e) => change({ id: e.target.value, contact: "" })}
            >
              {options(
                unmatched.map((c) => ({ ...c, name: c.name + " · " + c.kind })),
              )}
            </Picker>
          </label>
          <label>
            Person or company
            <Picker
              required
              value={m.contact}
              onChange={(e) => change({ contact: e.target.value })}
            >
              <option value="">Choose a CRM record</option>
              {options(available)}
            </Picker>
          </label>
          <p>
            All entries for this book record will link to the selected person or
            company. Amounts and original documents stay unchanged.
          </p>
          {footer("Link record")}
        </form>
      );
    }
    if (type === "books")
      return (
        <>
          <p className="book-help">
            Each workspace has its own book, accounts and contacts.
          </p>
          {list.books.map((x) => (
            <InlineAction
              key={x.id}
              aria-current={x.id === id ? "true" : undefined}
              className="row"
              disabled={busy}
              onClick={() =>
                action({ op: "switch", id: x.id }, "Workspace opened")
              }
            >
              <Building2 />
              {x.name} {x.sample ? " · Sample" : ""}
              {x.id === id && <Check />}
            </InlineAction>
          ))}
          <InlineAction
            className="row import-workspace"
            type="button"
            disabled={busy}
            onClick={() => {
              if (embedded) {
                openSettings("import-data");
              } else {
                close();
                route("Import data");
              }
            }}
          >
            <HardDrive /> Import data
          </InlineAction>
          <footer>
            {unmatched.length > 0 && (
              <Action
                onClick={() =>
                  open("linkParty", { id: unmatched[0].id, contact: "" })
                }
              >
                Link book records ({unmatched.length})
              </Action>
            )}
            <Action onClick={() => {
              // Freeze the name and revision from the same picker row. The
              // full book may predate a directory refresh from another tab.
              const current = list.books.find((row) => row.id === id);
              if (current)
                open("company", { name: current.name, version: current.version });
            }}>
              Rename current
            </Action>
            <Action className="primary" onClick={() => open("create")}>
              <Plus />
              New workspace
            </Action>
          </footer>
        </>
      );
    if (type === "detail") {
      const party = contacts.find((x) => x.id === a.contact);
      const editable = canEdit(a);
      const history = historyStatus(a, today);
      return (
        <div className="document">
          <div className="between">
            <h2>{company.name}</h2>
            <b>
              {displayType(a)} · {numberOf(a)}
            </b>
          </div>
          <p>
            {dt(a.day)} {a.due && " · Due " + dt(a.due)}{" "}
            {a.imported ? " · Imported" : ""}
          </p>
          {(doc || history) && (
            <Chip variant="soft" truncate={false}>
              {status(a, today)}
            </Chip>
          )}
          <h3>{a.party}</h3>
          {party?.crm_id && (
            <RecordLink kind={party.crm_source} uid={party.crm_id} />
          )}
          <p>
            {party?.address} {party?.email}
          </p>
          <p>{a.detail.description}</p>
          {a.detail.deposit && (
            <>
              <h3>Deposit to {acc(a.detail.deposit.destination)}</h3>
              {a.detail.deposit.parts.map((part: R, index: number) => {
                const source = a.depositLinks?.find(
                  (link: R) => link.index === index,
                );
                const linked = source && acts.find((x) => x.id === source.id);
                const account = acc(part.account);
                return (
                  <div className="line" key={index}>
                    <div>
                      {linked ? (
                        <Action
                          className="link"
                          onClick={() => open("detail", { a: linked })}
                        >
                          {displayType(linked)} · {numberOf(linked)}
                        </Action>
                      ) : (
                        part.description || account
                      )}
                      {(linked || part.description) && (
                        <small> · {linked?.party || account}</small>
                      )}
                    </div>
                    <b>{usd(Math.round(100 * Number(part.amount)))}</b>
                  </div>
                );
              })}
            </>
          )}
          {!a.detail.deposit &&
            a.depositLinks?.map((link: R) => {
              const deposit = acts.find((x) => x.id === link.id);
              return (
                <div className="line" key={link.id}>
                  <Action
                    className="link"
                    onClick={() => open("detail", { a: deposit })}
                  >
                    Deposit · {numberOf(deposit)} · {dt(deposit.day)}
                  </Action>
                  <b>{usd(link.amount)}</b>
                </div>
              );
            })}
          {a.detail.inventorySale && (
            <p className="cf-private">
              Inventory cost{" "}
              {["CreditMemo", "RefundReceipt"].includes(a.detail.sourceEntity)
                ? "reversed"
                : "recorded"}{" "}
              separately ·{" "}
              {usd(Math.round(100 * Number(a.detail.inventorySale.cost)))}
            </p>
          )}
          {a.detail.inventoryMovement && (
            <p>
              Inventory value changed by{" "}
              {Number(a.detail.inventoryMovement.change).toLocaleString(
                "en-US",
                { style: "currency", currency: "USD" },
              )}
              .{" "}
              {a.detail.inventoryMovement.reportOnly
                ? "Based on matching QuickBooks reports."
                : "Original adjustment saved in the backup."}
            </p>
          )}
          <FieldValues fields={a.detail.custom} definitions={b.customFields} />
          {!!a.detail.sourceLineFields?.length && (
            <section className="cf-private" aria-label="Imported line fields">
              <h3>{a.detail.sourceProvider || "QuickBooks"} line fields</h3>
              <FieldValues fields={a.detail.sourceLineFields} />
            </section>
          )}
          {a.detail.reportRows?.map((row: R) => (
            <section className="cf-private" key={row.rowId}>
              <h3>{row.file} · Row {row.row}</h3>
              <FieldValues fields={row.fields} definitions={b.customFields} />
            </section>
          ))}
          {!!a.detail.journalFields?.length && (
            <section className="cf-private" aria-label="Journal fields">
              <h3>Journal fields</h3>
              <FieldValues fields={a.detail.journalFields} />
            </section>
          )}
          {a.detail.partyFields && (
            <div className="cf-private">
              <h3>Imported contact fields</h3>
              <FieldValues fields={a.detail.partyFields} definitions={b.customFields} />
            </div>
          )}
          {a.detail.invoice && (
            <>
              {a.detail.invoice.reference && (
                <p>Reference · {a.detail.invoice.reference}</p>
              )}
              {a.detail.invoice.files.map((f: R) => (
                <p key={f.id + f.name}>
                  <a
                    className="record-link"
                    target="_blank"
                    rel="noreferrer"
                    href={fileUrl(id, f)}
                  >
                    {f.name} <ArrowUpRight />
                  </a>
                </p>
              ))}
            </>
          )}
          {a.opportunityId && (
            <RecordLink kind="opportunities" uid={a.opportunityId} />
          )}
          {a.dealLinks?.personId && a.dealLinks.personId !== party?.crm_id && (
            <RecordLink kind="people" uid={a.dealLinks.personId} />
          )}
          {a.dealLinks?.companyId &&
            a.dealLinks.companyId !== party?.crm_id && (
              <RecordLink kind="companies" uid={a.dealLinks.companyId} />
            )}
          {a.detail.currency && (
            <p>
              {a.detail.currency}{" "}
              {dec(a.detail.foreignTotal || a.detail.foreignPaid)} · USD{" "}
              {a.detail.rate} per unit{" "}
              {a.detail.foreignTotal
                ? " · " + dec(a.foreignRemaining) + " outstanding"
                : " · Exchange gain / loss " + usd(a.detail.fxGain)}
            </p>
          )}
          <Connections record={a} {...{ acts, forms, showForm, open }} />
          {a.detail.sourceLinks?.map((link: R, index: number) => (
            <p key={index}>
              QuickBooks · {link.TxnType} · ID {link.TxnId}
            </p>
          ))}
          {!!a.detail.sourceCategories?.length && (
            <details className="backup-summary">
              <summary>QuickBooks categories</summary>
              {a.detail.sourceCategories.map((category: R, index: number) => (
                <p key={index}>
                  {category.line && "Line " + category.line + " · "}
                  {category.group} · {category.name} · ID {category.id}
                  {!category.resolved && " · Reference only"}
                </p>
              ))}
            </details>
          )}
          {a.detail.sourceFiles?.map((file: R) => (
            <p key={file.id + file.name}>
              <a
                className="record-link"
                href={fileUrl(id, file)}
                download={file.name}
              >
                {file.rendered ? "Download QuickBooks PDF" : file.name}
              </a>
            </p>
          ))}
          {a.detail.postingSummary && (
            <p>
              Showing ledger amounts. Original lines are in the source archive.
            </p>
          )}
          {a.detail.items.map((r, i) => (
            <div className="line" key={i}>
              {r.description || r.product || acc(r.account)}{" "}
              {hasImportedQuantity(a, r) && (
                <small>
                  {r.qty} × {usd(Math.round(100 * r.rate))}
                </small>
              )}
              {r.foreignAmount && a.detail.currency + " " + r.foreignAmount}
              <b>{usd(Math.round(100 * r.amount))}</b>
            </div>
          ))}
          {!!a.detail.invoice?.pricing.discount && (
            <p>Line amounts include the invoice discount.</p>
          )}
          {!!a.detail.tax && (
            <div className="line">
              Tax · {a.detail.taxRate}%<b>{usd(a.detail.tax)}</b>
            </div>
          )}
          {!!a.detail.job && (
            <p>Job · {b.jobs.find((x) => x.id == a.detail.job)?.name}</p>
          )}
          {doc && (a.replacedBy || a.detail.replaces) && (
            <div className="postings">
              {a.detail.replaces && (
                <Action
                  className="link"
                  onClick={() =>
                    open("detail", {
                      a: acts.find((x) => x.id === a.detail.replaces),
                    })
                  }
                >
                  Previous version
                </Action>
              )}
              {a.replacedBy && (
                <Action
                  className="link"
                  onClick={() =>
                    open("detail", {
                      a: acts.find((x) => x.id === a.replacedBy),
                    })
                  }
                >
                  Updated version
                </Action>
              )}
            </div>
          )}
          {(a.correction || a.original) && (
            <Action
              className="line"
              onClick={() =>
                open("detail", {
                  a: acts.find((x) => x.id === (a.original || a.offset)),
                })
              }
            >
              {a.correction || "Offset"} · {a.reason}
              <ChevronRight />
            </Action>
          )}
          <div className="line total">
            {history ? (
              <>
                {a.original ? "Offset amount" : "Original amount"}
                <b>{usd(a.displayTotal ?? a.total)}</b>
              </>
            ) : (
              <>
                {a.detail.deposit ? "Net deposit" : "Total"}
                <b><SignedMoney value={a.displayTotal ?? a.total} kind={a.kind} /></b>
              </>
            )}
          </div>
          {!!a.links.length && <h3>{a.detail.reportSettlement ? "Settlement history" : "Payment allocations"}</h3>}
          {a.links.map((l, i) =>
            l.members ? (
              <details key={i} className="backup-summary">
                <summary>
                  {l.reportOnly
                    ? (l.num === "OpenInvoices" ? "Open Invoices" : "Unpaid Bills") + " · Settled by"
                    : l.label + " · ID " + l.num + " ·"} {dt(l.day)} · {usd(l.amount)}
                </summary>
                <p>{l.reportOnly
                  ? l.members.length
                    ? "Related records determined from this contact’s closing balances. The export omitted application dates."
                    : "This contact’s totals balance. The export doesn’t identify which payments covered which documents."
                  : "Other records in this QuickBooks application"}</p>
                {l.members.map((member: R) => {
                  const linked = acts.find((z) => z.id === member.id);
                  return (
                    <Action
                      className="line"
                      key={member.id}
                      onClick={() => open("detail", { a: linked })}
                    >
                      {displayType(linked)} · {numberOf(linked)}
                      <span>{usd(member.amount)}</span>
                    </Action>
                  );
                })}
              </details>
            ) : (
              <Action
                className="line"
                key={i}
                onClick={() =>
                  open("detail", { a: acts.find((z) => z.id === l.id) })
                }
              >
                <span className="payment-reference">
                  {l.label || "Applied"} · {allocationNumber(l, acts)} · {dt(l.day)}
                </span>
                <span>{usd(l.amount)}</span>
              </Action>
            ),
          )}
          {(doc || pay) && (
            <div className="line">
              {credit ? "Available credit" : pay ? "Unapplied" : "Balance due"}
              <b><SignedMoney value={a.balance} kind={a.kind} /></b>
            </div>
          )}
          {credit && a.detail.creditBalanceSource === "calculated" && (
            <p>
              QuickBooks did not supply a remaining balance. The starting credit
              was calculated from the original amount and linked applications.
            </p>
          )}
          {a.kind === "Invoice" && a.detail.invoice && !a.imported && (
            <DeliveryPanel
              key={a.id}
              api={api}
              bookId={id}
              b={b}
              a={acts.find((x) => x.id === a.id) || a}
              reload={() => load(id)}
              settings={() => open("invoiceSettings")}
            />
          )}
          <div className="postings">
            {canCopy(a) && (
                <Action className="link" onClick={() => duplicateDocument(a)}>
                  Use as new {a.kind.toLowerCase()}
                </Action>
              )}
            <h3>Journal lines · {numberOf(a)}</h3>
            {a.lines.map((r, i) => (
              <div className="line" key={i}>
                {acc(r.account)}
                <span>
                  {r.value > 0 ? "Debit" : "Credit"} {usd(Math.abs(r.value))}
                </span>
              </div>
            ))}
          </div>
          <footer>
            <Action
              onClick={() =>
                doc
                  ? window.open(
                      "/?book=" + id + "&print=" + a.id,
                      "_blank",
                      "noopener",
                    )
                  : window.print()
              }
            >
              <Printer />
              {doc ? "Print preview" : "Print"}
            </Action>
            {editable && (
              <Action onClick={() => editDocument(a)}>
                Edit {kind.toLowerCase()}
              </Action>
            )}
            {a.party &&
              ["Payment", "Expense"].includes(a.kind) &&
              !a.correction && (
                <Action onClick={() => open("check", { a })}>
                  Print check
                </Action>
              )}
            {canCorrect(a) && (
              <Action
                onClick={() =>
                  open("correct", {
                    id: a.id,
                    a,
                    mode: "Reverse",
                    day: today,
                  })
                }
              >
                Correct entry
              </Action>
            )}
            {canPay(a) && (
              <Action className="primary" onClick={() => recordPayment(a)}>
                {a.detail.foreignTotal
                  ? "Settle " + a.detail.currency
                  : kind === "Invoice"
                    ? "Receive payment"
                    : "Pay bill"}
              </Action>
            )}
            {canApply(a) && (
              <Action
                className="primary"
                onClick={() =>
                  open("apply", {
                    kind,
                    id: a.id,
                    amount: dec(a.balance),
                    contact: a.contact,
                    allocations: [],
                  })
                }
              >
                {credit ? "Apply credit" : "Apply balance"}
              </Action>
            )}
          </footer>
        </div>
      );
    }
    if (type === "apply")
      return (
        <form
          onSubmit={(e) => {
            e.preventDefault();
            action({ ...m, op: type });
          }}
        >
          {allocations()}
          {footer(credit ? "Apply credit" : "Apply balance")}
        </form>
      );
    if (type !== "entry")
      return (
        <form
          onSubmit={(e) => {
            e.preventDefault();
            action({ ...m, op: type });
          }}
        >
          {field(
            type === "contact"
              ? "Display name"
              : type === "account"
                ? "Account name"
                : type === "create"
                  ? "Workspace name"
                  : "Book name",
            "name",
          )}
          {type === "create" && (
            <label>
              Starting data
              <Picker
                value={m.source || ""}
                onChange={(e) =>
                  change({ source: e.target.value, copyOf: undefined })
                }
              >
                <option value="">Start empty · USD</option>
                {list.sources.map((x) => (
                  <option key={x.id} value={x.id}>
                    {x.demo ? "Sample · " : ""}
                    {x.kind === "QBO" ? "QuickBooks" : x.kind} · {x.name} ·{" "}
                    {x.through} · {x.snapshot.slice(0, 6)}
                    {x.workspaces?.[0]?.exact
                      ? " · Imported"
                      : x.workspaces?.length
                        ? " · Existing company"
                        : ""}
                  </option>
                ))}
              </Picker>
            </label>
          )}
          {existing && (
            <div className="copy-check">
              <p>
                <strong>{existing.name}</strong> already has{" "}
                {existing.exact ? "this backup" : "a book for this company"}.
              </p>
              {existing.id !== id && (
                <Action
                  className="link"
                  onClick={() =>
                    action(
                      { op: "switch", id: existing.id },
                      "Workspace opened",
                    )
                  }
                >
                  Open existing workspace
                </Action>
              )}
              <label>
                <Checkbox
                  required
                  checked={m.copyOf === existing.id}
                  onCheckedChange={(checked) =>
                    change({
                      copyOf: checked ? existing.id : undefined,
                    })
                  }
                />
                Create a separate copy. Keep the existing book unchanged.
              </label>
            </div>
          )}
          {type === "contact" && (
            <>
              <label>
                Type
                <Picker
                  disabled={!!m.id}
                  value={kind}
                  onChange={(e) => change({ kind: e.target.value })}
                >
                  <option>Customer</option>
                  <option>Vendor</option>
                </Picker>
              </label>
              {m.crm_id && <RecordLink kind={m.crm_source} uid={m.crm_id} />}
              {field("Email", "email", "email", false)}
              {field("Address", "address", "text", false)}
            </>
          )}
          {type === "account" && (
            <label>
              Account type
              <Picker
                disabled={!!m.id}
                value={m.role}
                onChange={(e) => change({ role: e.target.value })}
              >
                {Object.keys(b.roles)
                  .filter((r) => m.id || !["RECEIVABLE", "PAYABLE"].includes(r))
                  .map((r) => (
                    <option key={r} value={r}>
                      {pretty(r)}
                    </option>
                  ))}
              </Picker>
            </label>
          )}
          {type === "account" && (
            <FieldInputs
              b={b}
              doc={{ ...m, kind: "Account" }}
              change={change}
              manage={() => manage("Account")}
            />
          )}
          {type === "create" && !existing && !busy && (
            <p className="book-help">Creates one separate book for this business.</p>
          )}
          {type === "create"
            ? footer(
                existing ? "Create separate copy" : "Create workspace",
                false,
                !!existing && m.copyOf !== existing.id,
              )
            : footer("Save")}
        </form>
      );
    const key = journal ? "lines" : "items",
      items = m[key];
    const choices = parties(b, person);
    const selectedParty = choices.find((c) => c.id == m.contact);
    const allowed = accounts
      .filter(
        (a) =>
          !b.holdings.some((h) => h.account === a.id) &&
          !b.loans.some((l) => l.account === a.id),
      )
      .filter((a) =>
        journal
          ? !["PAYABLE", "RECEIVABLE"].includes(a.role)
          : person === "Customer"
            ? a.role === "OPERATING_REVENUE"
            : b.purchasable.includes(a.role),
      );
    return (
      <form
        className="transaction-sheet"
        onSubmit={(e) => {
          e.preventDefault();
          action(
            { ...m, op: m.editing ? "editDocument" : "post" },
            m.editing
              ? kind + " updated"
              : pay
                ? "Payment recorded"
                : "Transaction posted",
          );
        }}
      >
        <div className="pair">
          {field("Date", "day", "date")}
          {doc
            ? field("Due date", "due", "date")
            : field("Reference", "ref", "text", false)}
        </div>
        <div className="pair">
          {!journal && (
            <label>
              {person}
              <Picker
                aria-label={person}
                value={m.contact}
                required={doc || pay}
                onChange={(e) =>
                  change({
                    contact: e.target.value,
                    custom: resetContactFields(b, m),
                    job: "",
                    allocations: [],
                    autoApply: null,
                  })
                }
              >
                <option value="">
                  {doc || pay ? "Select " + person.toLowerCase() : "Optional"}
                </option>
                {options(choices)}
              </Picker>
            </label>
          )}
          {doc
            ? field("Reference", "ref", "text", false)
            : !journal && (
                <label>
                  Bank account
                  <Picker
                    value={m.bank}
                    onChange={(e) => change({ bank: e.target.value })}
                  >
                    {options(bank)}
                  </Picker>
                </label>
              )}
        </div>
        {!journal && selectedParty?.crm_id && (
          <RecordLink
            kind={selectedParty.crm_source}
            uid={selectedParty.crm_id}
          />
        )}
        {!journal && !choices.length && (
          <p>
            {b.directory
              ? "Add a person or company in your workspace first."
              : "Add a customer or vendor in Contacts first."}
          </p>
        )}
        {m.ref?.startsWith("Twenty-") && (
          <div className="between">
            <p>
              {m.crmParty}
              {!m.contact && " · Select a customer or save a draft."}
            </p>
            <RecordLink kind="opportunities" uid={m.ref.slice(7)} />
          </div>
        )}
        {field("Memo", "description", "text", false)}
        {doc && (
          <div className="pair">
            <label>
              Document currency
              <TextField
                maxLength={3}
                minLength={3}
                pattern="[A-Za-z]{3}"
                placeholder="USD"
                value={m.currency || ""}
                onChange={(e) =>
                  change({ currency: e.target.value.toUpperCase() })
                }
              />
            </label>
            {m.currency && m.currency !== "USD" && (
              <label>
                USD per {m.currency}
                <TextField
                  type="number"
                  min="0.000001"
                  step="0.000001"
                  required
                  value={m.rate || ""}
                  onChange={(e) => change({ rate: e.target.value })}
                />
              </label>
            )}
          </div>
        )}
        {!journal && !pay && (
          <div className="pair">
            <label>
              Job
              <Picker
                value={m.job || ""}
                onChange={(e) => change({ job: e.target.value })}
              >
                <option value="">No job</option>
                {options(b.jobs.filter((j) => j.contact == m.contact))}
              </Picker>
            </label>
            <label>
              {person === "Customer" ? "Sales tax %" : "Recoverable tax %"}
              <TextField
                type="number"
                min="0"
                max="100"
                step="0.0001"
                placeholder="0"
                value={m.taxRate || ""}
                onChange={(e) => change({ taxRate: e.target.value })}
              />
            </label>
          </div>
        )}
        {pay ? (
          <>
            <p>Records a payment in this book. No money will be transferred.</p>
            {field("Payment amount", "amount", "number")}
            {allocations()}
          </>
        ) : (
          <>
            <h3>
              {journal ? "Journal lines" : "Line items"} {doc && m.currency}
            </h3>
            {doc && m.currency && m.currency !== "USD" && (
              <p>
                Enter amounts in {m.currency}. Use a two-decimal currency, with
                no added tax or recurrence.
              </p>
            )}
            {items.map((v, i) => (
              <div className="item" key={i}>
                <Picker
                  required
                  aria-label={"Account " + (i + 1)}
                  value={v.account}
                  onChange={(e) => patch(key, i, { account: e.target.value })}
                >
                  {options(allowed)}
                </Picker>
                {(journal
                  ? ["debit", "credit"]
                  : ["description", "amount"]
                ).map((k) => (
                  <TextField
                    key={k}
                    type={k === "description" ? "text" : "number"}
                    aria-label={pretty(k) + " " + (i + 1)}
                    min="0"
                    step=".01"
                    required={k === "amount"}
                    placeholder={pretty(k)}
                    value={v[k] || ""}
                    onChange={(e) => patch(key, i, { [k]: e.target.value })}
                  />
                ))}
                <Action
                  type="button"
                  aria-label="Remove line"
                  disabled={items.length <= (journal ? 2 : 1)}
                  onClick={() =>
                    change({ [key]: items.filter((_, j) => j !== i) })
                  }
                >
                  <X />
                </Action>
              </div>
            ))}
            <div className="between">
              <Action
                className="link"
                type="button"
                onClick={() =>
                  change({ [key]: [...items, { account: allowed[0].id }] })
                }
              >
                <Plus />
                Add line
              </Action>
              <b>
                {doc && m.currency && m.currency !== "USD"
                  ? "USD equivalent "
                  : journal
                    ? "Difference "
                    : +m.taxRate
                      ? "Subtotal "
                      : "Total "}
                {usd(
                  sum(items, (v) =>
                    Math.round(
                      100 *
                        (journal
                          ? Number(v.debit || 0) - Number(v.credit || 0)
                          : Number(v.amount || 0) *
                            (doc && m.currency && m.currency !== "USD"
                              ? Number(m.rate || 0)
                              : 1)) +
                        1e-7,
                    ),
                  ),
                )}
              </b>
            </div>
            {!journal && +m.taxRate > 0 && (
              <div className="line">
                Total including tax
                <b>
                  {usd(
                    Math.round(
                      sum(items, (v) =>
                        Math.round(100 * Number(v.amount || 0)),
                      ) *
                        (1 + Number(m.taxRate) / 100) +
                        1e-7,
                    ),
                  )}
                </b>
              </div>
            )}
            {!m.editing && (
              <label>
                Repeat
                <Picker
                  value={m.frequency || ""}
                  onChange={(e) => change({ frequency: e.target.value })}
                >
                  <option value="">One time</option>
                  {frequencies.map((k) => (
                    <option key={k}>{k}</option>
                  ))}
                </Picker>
              </label>
            )}
          </>
        )}
        <FieldInputs
          b={b}
          doc={m}
          change={change}
          manage={() => manage(kind)}
          bookId={id}
          api={api}
        />
        {m.editing && (
          <p>
            Saving creates a corrected {kind.toLowerCase()} and keeps the
            previous version in the ledger.
          </p>
        )}
        {footer(
          m.editing
            ? "Save changes"
            : pay
              ? "Record payment"
              : "Save and close",
          !m.editing,
        )}
      </form>
    );
  }
  const titles = {
    drafts: "Drafts",
    sourceForm: m?.row?.title,
    related: "Accounting",
    lookup: "Invoice from opportunity",
    settle: "Settle foreign document",
    correct: "Correct transaction",
    reopen: "Reopen statement",
    job: "New job",
    loan: "Loan calculator",
    terms: m?.loan?.name,
    import: "Import bank statement",
    schedule: "Change recurrence",
    quote: "Manual quote",
    trade: "Record trade",
    check: "Print check",
    entry: m?.editing
      ? "Edit " + m.kind.toLowerCase() + " · " + m.editing
      : labels[m?.kind],
    new: "Create",
    books: "Workspaces",
    linkParty: "Link a book record to CRM",
    create: "New workspace",
    company: "Rename book",
    detail: paymentFor(m?.a?.kind)
      ? m.a.kind + " details"
      : "Transaction details",
    contact: (m?.id ? "Edit " : "New ") + "contact",
    account: (m?.id ? "Rename " : "New ") + "account",
    apply: isCredit(m?.kind)
      ? "Apply credit"
      : "Apply payment",
  };
  const row = (label: string, value: number, strong = false) => (
    <div key={label} className={"line " + (strong ? "total" : "")}>
      {label}
      <SignedMoney value={value} />
    </div>
  );
  function group(g: string) {
    return (
      <div key={g}>
        <h3>{g}</h3>
        {A.filter((a) => a.group === g).map((a) =>
          row(
            a.name,
            (g === "Income" || g === "Liabilities" || g === "Equity" ? -1 : 1) *
              (["Income", "Expenses"].includes(g) ? a.change : a.net),
          ),
        )}
        {row("Total " + g.toLowerCase(), pl[g] || bs[g] || 0, true)}
      </div>
    );
  }
  const datePicker = (
    <label className="books-filter">
      Date
      <Picker
        value={period}
        aria-label="Transaction dates"
        onChange={(e) => {
          setPeriod(e.target.value);
          view.change({ from: "", to: "" });
          limit(50);
          if (tab === "Drafts") choose("All");
          filterFlow("All");
        }}
      >
        {["All dates", "This month", "Last 30 days", "This year"].map((k) => (
          <option value={k} key={k}>
            {k}
          </option>
        ))}
      </Picker>
    </label>
  );
  const reportsPage = page === "Reports" && (
    <Reports
      {...{
        id,
        range,
        runReport: () => reportsTab.run(api, id, range, err),
        report,
        rpt,
        dates,
        busy,
        checkBook,
        company,
        reports,
        b,
        open,
        group,
        row,
        profit,
        bs,
        cash,
        A,
        acts,
      }}
    />
  );
  const primary =
    page === "Contacts"
      ? ["New contact", () => open("contact", { kind: "Customer" })]
      : page === "Chart of accounts"
        ? ["New account", () => open("account", { role: "BANK" })]
        : page === "Invoices"
          ? ["New invoice", () => entry("Invoice")]
          : page === "Bills"
            ? ["New bill", () => entry("Bill")]
            : ["Create", () => open("new")];
  const subtitle = {
    "Account register": "Running balances and bank statement imports",
    Planning: "Budgets, customer and vendor jobs, and loan schedules",
    Portfolio: "Holdings and exchange rates in a USD ledger",
    Overview: dt(today, true),
    Invoices: "Track customer invoices and receive payments.",
    Bills: "Track supplier bills and record payments.",
    Transactions: "View posted entries or continue a draft.",
    Contacts: "Customers and vendors",
    "Chart of accounts":
      "Balances through " +
      dt(reports.end) +
      " · Debits positive, credits negative",
    Reconciliation: "Match your bank statement to posted entries.",
    Recurring: "Review each occurrence before it posts.",
    Reports: "Financial statements and ledger detail",
  };
  if (surface === "summary" && activityPage) return <ActivityHeader book={b} summary={summaryBook} />;
  const worksheet =
    embedded && !surface && page === "Transactions" && params.get("view");
  const workspaceForm = () => (
    <fieldset className="workspace-fields" disabled={busy}>{form()}</fieldset>
  );
  if (widget === "workspaces" && m)
    return (
      <main className="custom-overview workspaces">
        <div className="between">
          <h2>{titles[m.type]}</h2>
          <Action disabled={busy} onClick={close}>
            {m.type === "books" ? "Close" : "Back"}
          </Action>
        </div>
        {error && <p role="alert">{error}</p>}
        {workspaceProgress && <p role="status">{workspaceProgress}</p>}
        {workspaceForm()}
      </main>
    );
  if (
    (surface === "summary" || surface === "panel") &&
    !inline &&
    page !== "Chart of accounts"
  )
    return (
      <DocumentTools
        book={b}
        bookId={id}
        kind={documentKind}
        items={current}
        summaryItems={summaryItems}
        summaryBook={summaryBook}
        totals={totals}
        drafts={visibleDrafts}
      />
    );
  return (
    <div className={"layout " + (menu ? "menu" : "")} data-section={page}>
      {(inline || surface === "panel") && (
        <ListTools
          page={importedView || page}
          summary={summaryBook}
          book={b}
          expanded={expanded}
          busy={busy}
          editing={!!m}
          toggle={() => {
            markOpened(true);
            expand(!expanded);
          }}
        />
      )}
      {surface === "form" || surface === "panel" || (inline && !opened) ? (
        !m &&
        error && (
          <main role="alert">
            {error}
            <Action onClick={close}>Close</Action>
          </main>
        )
      ) : (
        <>
          {!embedded && (
            <aside>
              <div className="brand">
                <svg width="30" height="30" viewBox="0 0 32 32" fill="none">
                  <path d="M3 8 16 2l13 6-13 6Z" fill="#85edd0" />
                  <path d="m3 12 13 6 13-6v5l-13 6-13-6Z" fill="#40c8ae" />
                  <path d="m3 21 13 6 13-6v4l-13 6-13-6Z" fill="#fff" />
                </svg>
                OwnBook
              </div>
              <InlineAction className="company" onClick={() => open("books")}>
                <Building2 />
                <span>
                  {company.name}
                  <small>{company.sample ? "Sample book" : "Local book"}</small>
                </span>
                <ChevronsUpDown />
              </InlineAction>
              <nav>
                {pages.map(({ label: n, frame, section }) =>
                  n === "Contacts" &&
                  (b.directory || b.directoryWarning) ? null : (
                    <React.Fragment key={n}>
                      {section && <h4>{section}</h4>}
                      <InlineAction
                        className={page === n ? "current" : ""}
                        onClick={() => route(n)}
                      >
                        {React.createElement(icons[frame])}
                        {n}
                        {n === "Recurring" &&
                          schedules.some(
                            (x) => x.active && x.next_day <= today,
                          ) && (
                            <small className="dueCount">
                              {
                                schedules.filter(
                                  (x) => x.active && x.next_day <= today,
                                ).length
                              }{" "}
                              due
                            </small>
                          )}
                      </InlineAction>
                    </React.Fragment>
                  ),
                )}
                <h4>Help</h4>
                <InlineAction onClick={() => openSupport("docs")}>
                  <BookOpen /> OwnBook docs
                </InlineAction>
                <InlineAction onClick={() => openSupport("report")}>
                  <ArrowUpRight /> Report a problem
                </InlineAction>
              </nav>
              <div className="local">
                <HardDrive />
                <span>
                  Local books<small>On this device · USD</small>
                </span>
              </div>
            </aside>
          )}
          <main id="accounting-workflow" hidden={inline && !expanded}>
            {!inline &&
              !["products-and-services", "inventory-counts"].includes(
                String(worksheet),
              ) &&
              (!widget || widget === "summary") && (
                <header>
                  {embedded ? (
                    <>
                      {!widget && (
                        <h1
                          className="books-title"
                          hidden={page === initialPage}
                        >
                          {{
                            Transactions: "Sales & expenses",
                            "Account register": "Bank transactions",
                            Reconciliation: "Reconcile",
                            Recurring: "Recurring transactions",
                            Overview: "Business overview",
                          }[page] || page}
                        </h1>
                      )}
                      <Action
                        className="book-selector"
                        title={company.name}
                        onClick={() => open("books")}
                      >
                        <Building2 />
                        <span>{company.name}</span>
                        <ChevronsUpDown />
                      </Action>
                      {page !== initialPage ? (
                        <InlineAction
                          className="return"
                          onClick={() => route(initialPage)}
                        >
                          ← {initialPage} / {page}
                        </InlineAction>
                      ) : (
                        <div className="book-badge">
                          <Chip variant="soft" truncate={false}>
                            {company.sample ? "Sample book" : "Local book"}
                          </Chip>
                        </div>
                      )}
                      <div style={{ flex: 1 }} />
                      {!embedded &&
                        (documentKind ||
                          (page === "Transactions" && !imported)) &&
                        localService && (
                          <a
                            className="record-link saved-view"
                            target="_blank"
                            rel="noreferrer"
                            title="Open this workspace’s saved view"
                            href={
                              !documentKind
                                ? host + "/accounting/transactions"
                                : host +
                                  "/accounting/" +
                                  (documentKind === "Invoice"
                                    ? "invoices"
                                    : "bills") +
                                  "/saved-view"
                            }
                          >
                            Saved view <ArrowUpRight />
                          </a>
                        )}
                      {widget === "summary" && (
                        <Action onClick={customize} aria-label="Customize" title="Customize">
                          <IconSettings />
                          <span className="customize-label">Customize</span>
                        </Action>
                      )}
                      {!embedded && page === "Chart of accounts" && (
                        <a
                          className="record-link saved-view"
                          href={
                            host + "/accounting/chart-of-accounts/saved-view"
                          }
                          target="_blank"
                          rel="noreferrer"
                        >
                          Saved view <ArrowUpRight />
                        </a>
                      )}
                      {page === "Transactions" &&
                        !imported &&
                        (!embedded || window.top === window) && (
                          <Action onClick={() => route("Recurring")}>
                            <RefreshCcw />
                            Recurring transactions
                          </Action>
                        )}
                      {page === "Reports" && (
                        <>
                          <Action onClick={() => route("Planning")}>
                            Planning
                          </Action>
                          <Action onClick={() => route("Portfolio")}>
                            Portfolio
                          </Action>
                        </>
                      )}
                    </>
                  ) : (
                    <>
                      <InlineAction
                        aria-label="Toggle navigation"
                        className="mobile"
                        onClick={() => show(!menu)}
                      >
                        <Menu />
                      </InlineAction>
                      <div>
                        <h1>{page}</h1>
                        <p>{subtitle[page]}</p>
                      </div>
                    </>
                  )}
                  {!imported &&
                    customFieldKind(page) && (
                      <Action
                        onClick={() => {
                          const kind = customFieldKind(page);
                          if (embedded && window.top !== window)
                            openSettings("custom-fields", kind);
                          else manage(kind);
                        }}
                      >
                        Custom fields
                      </Action>
                    )}
                  {page === "Invoices" && (
                    <Action
                      aria-label="Invoice settings"
                      onClick={() =>
                        embedded && window.top !== window
                          ? openSettings("invoicing/branding")
                          : open("invoiceSettings")
                      }
                    >
                      <IconSettings /> Settings
                    </Action>
                  )}
                  {!imported &&
                    page !== "Import data" &&
                    (!documentKind || !embedded) && (
                      <Action
                        className="primary create-primary"
                        onClick={() =>
                          typeof primary[1] === "function" && primary[1]()
                        }
                      >
                        <Plus />
                        {String(primary[0])}
                      </Action>
                    )}
                </header>
              )}
            {pending && (
              <div role="alert">
                {pending}{" "}
                <Action
                  className="link"
                  disabled={busy}
                  onClick={() => action({ op: "syncViews" }, "Views refreshed")}
                >
                  Refresh views
                </Action>
              </div>
            )}
            {b.directoryWarning && <div role="alert">{b.directoryWarning}</div>}
            {error && !m && <div role="alert">{error}</div>}
            {worksheet === "products-and-services" ? (
              <Products
                key={id}
                book={b}
                bookId={id}
                {...{ api, busy, saveAux, error, err }}
              />
            ) : worksheet === "inventory-counts" ? (
              <InventoryCounts key={id} book={b} {...{ saveAux, busy, open }} />
            ) : page === "Import data" ? (
              <ImportData
                key={id}
                reload={() => load(id)}
                book={b}
                {...{ api, open, list, company, busy, saveAux }}
                workspaceProgress={!m && workspaceProgress}
                bookId={id}
                switchBook={(key: string) =>
                  action({ op: "switch", id: key }, "Workspace opened")
                }
              />
            ) : page === "Account register" ? (
              <Register key={id} {...{ b, open, action, busy }} />
            ) : page === "Planning" ? (
              <Planning key={id} {...{ b, open, action, busy }} />
            ) : page === "Portfolio" ? (
              <Portfolio key={id} {...{ b, open }} />
            ) : page === "Overview" ? (
              overview
            ) : ["Invoices", "Bills", "Transactions"].includes(page) ? (
              <TransactionList
                {...{
                  page,
                  tab,
                  totals,
                  view,
                  imported,
                  accounts,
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
                }}
              />
            ) : page === "Contacts" ? (
              <Contacts
                {...{ tabs, search, contacts, tab, find, open, acts }}
              />
            ) : page === "Chart of accounts" ? (
              <Chart
                key={id}
                accounts={A}
                fields={b.customFields.filter((f) =>
                  f.kinds.includes("Account"),
                )}
                edit={(a) =>
                  open("account", { ...a, custom: rawFields(a.custom) })
                }
                {...{ id, search, find, usd, pretty, reports }}
              />
            ) : page === "Reconciliation" ? (
              <Reconcile
                {...{
                  action,
                  re,
                  bankId,
                  endDay,
                  rec,
                  options,
                  bank,
                  today,
                  open,
                  available,
                  last,
                  opening,
                  net,
                  diff,
                  busy,
                  statements,
                  row,
                }}
              />
            ) : page === "Recurring" ? (
              <Recurring {...{ schedules, open, action, today, busy }} />
            ) : (
              reportsPage
            )}
          </main>
        </>
      )}
      {manageKind && (
        <FieldManager
          {...{ b, saveAux, api, busy, error, err }}
          kind={manageKind}
          close={() => {
            manage("");
            err("");
          }}
        />
      )}
      {m &&
      (m.type === "invoiceSettings" ||
        (m.type === "entry" && m.kind === "Invoice")) ? (
        <InvoiceEditor
          key={id}
          bookId={id}
          manage={() => manage("Invoice")}
          reload={() => load(id)}
          {...{ b, m, api, saveAux, action, close, busy, error, err }}
        />
      ) : (
        m && (
          <Dialog
            key={m.type}
            title={titles[m.type]}
            close={close}
            error={error}
            busy={busy}
            status={workspaceProgress}
          >
            {m.type === "create" || m.type === "books" ? workspaceForm() : form()}
          </Dialog>
        )
      )}
      {msg && (
        <div className="toast">
          <Check />
          {msg}
        </div>
      )}
    </div>
  );
}
if (location.pathname === "/backups")
  document.title = "Backups · OwnBook";
createRoot(document.getElementById("root")).render(
  location.pathname === "/backups" ? (
    <main className="backup-library">
      <h1>Backups</h1>
      <p>Save and browse company data without changing your books.</p>
      <ImportData api={api} archiveOnly list={{ sources: [] }} company={{}} />
    </main>
  ) : !embedded && params.has("print") ? (
    <PrintDocument {...{ api, params, dt, usd, status }} />
  ) : (
    <App />
  ),
);
