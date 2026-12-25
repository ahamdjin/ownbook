import assert from "node:assert/strict";
import test from "node:test";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { build } from "esbuild";

// Exercise the production modules with a fake browser. No live books or network.
async function load(path, instance = "") {
  const { outputFiles } = await build({
    entryPoints: [fileURLToPath(new URL(path, import.meta.url))],
    bundle: true,
    write: false,
    platform: "node",
    format: "esm",
  });
  return import("data:text/javascript;base64," + Buffer.from(outputFiles[0].contents).toString("base64") + "#" + instance);
}

const api = await load("./api.ts");

test("a shared CRM identity keeps both job contacts and role-specific choices", async () => {
  const { parties } = await load("../directory.ts");
  const person = { source: "people", uid: "same", name: "Taylor" };
  const link = { crm_source: "people", crm_id: "same" };
  const customer = { ...link, id: 41, kind: "Customer" };
  const vendor = { ...link, id: 92, kind: "Vendor" };
  for (const contacts of [[customer, vendor], [vendor, customer]]) {
    const book = { contacts, directory: [person, { ...person, source: "companies", name: "Press" }] };
    const all = parties(book);
    assert.equal(all.length, 3);
    assert.equal(all.find(c => c.id === 41).name, "Taylor · Person · Customer");
    assert.equal(all.find(c => c.id === 92).name, "Taylor · Person · Vendor");
    assert.equal(all[2].id, "crm:companies:same");
    assert.deepEqual(parties(book, "Vendor").map(c => c.id), [92, "crm:companies:same"]);
    assert.deepEqual(parties(book, "Customer").map(c => c.id), [41, "crm:companies:same"]);
  }
});

test("bank previews round the full decimal product once, half up", async () => {
  const { bankAmountCents } = await load("../format.tsx");
  assert.equal(bankAmountCents("1", "1.005"), 101);
  assert.equal(bankAmountCents("1.00", "1.004999"), 100);
  assert.equal(bankAmountCents("0.25", "4.02"), 101);
  assert.equal(bankAmountCents("0.000001", "5000.000000"), 1);
  assert.equal(bankAmountCents("99", "1.11"), 10989);
  assert.equal(bankAmountCents("40", 1.25), 5000);
  assert.equal(bankAmountCents("", "1"), null);
  assert.equal(bankAmountCents("1", "0.0000001"), null);
});

test("zero balances have no debit or credit sign, including negated income", async () => {
  const { money, usd, signedUsd } = await load("../format.tsx");
  assert.equal(usd(-0), "$0.00");
  assert.equal(signedUsd(-0), "$0.00");
  assert.equal(money(-0, "CAD"), money(0, "CAD"));
  assert.equal(usd(-1), "-$0.01");
  assert.equal(usd(1), "$0.01");
  assert.equal(money(null), "—");
});

test("detail and print suppress numeric flags but preserve imported zero quantities and prices", async () => {
  const { hasImportedQuantity } = await load("./transactions.ts");
  for (const imported of [0, false, undefined]) {
    assert.equal(hasImportedQuantity({ imported }, { qty: 2, rate: 4 }), false);
  }
  for (const imported of [1, true]) {
    assert.equal(hasImportedQuantity({ imported }, { qty: 0, rate: 4 }), true);
    assert.equal(hasImportedQuantity({ imported }, { qty: 1, rate: 0 }), true);
    assert.equal(hasImportedQuantity({ imported }, { qty: null, rate: 4 }), false);
    assert.equal(hasImportedQuantity({ imported }, { qty: 2 }), false);
  }
});

test("history and review distinguish totals, posting checks and unverified reports", async () => {
  const { importStatus, checkSummary } = await load("../pages/import-data/format.ts");
  for (const [dateChecks, status, summary] of [
    ["Totals", "Totals matched", "Account totals matched"],
    ["GeneralLedger", "Postings matched", "Posting dates and amounts matched"],
    [undefined, "Verified", "Accounting checks passed"],
  ]) {
    const row = { source: "backup", dateChecks };
    assert.equal(importStatus(row), status);
    assert.equal(checkSummary(row), summary);
    assert.equal(importStatus({ dateChecks, canVerify: true }), "Ready to check");
    assert.equal(importStatus({ ...row, workspaces: [{ exact: true }] }), "In workspace");
  }
});

test("manual company IDs keep leading zeros and never merge internal spaces", async () => {
  const { validCompanyId } = await load("../pages/import-data/format.ts");
  for (const xero of [true, false]) {
    assert.ok(validCompanyId("00012", xero));
    assert.equal(validCompanyId("00 012", xero), false);
    assert.equal(validCompanyId("", xero), false);
    const limit = xero ? 100 : 32;
    assert.ok(validCompanyId("1".repeat(limit), xero));
    assert.equal(validCompanyId("1".repeat(limit + 1), xero), false);
  }
  assert.ok(validCompanyId("Société_1-2", true));
  assert.equal(validCompanyId("Société_1-2", false), false);
});

test("register and summary share posted, scheduled, cancelled and reconciled movements", async () => {
  const { motion, bankState } = await load("../movement.ts");
  const today = "2026-12-16";
  const move = motion([{ id: 1, role: "BANK" }], today);
  const sale = { day: today, cashDelta: 500, cleared: [], lines: [{account: 1, value: 500}] };
  assert.equal(move(sale).label, "Money in");
  assert.equal(move({ ...sale, cashDelta: -500 }).label, "Money out");
  assert.equal(move({ ...sale, cashDelta: 0 }).delta, 0);
  assert.equal(move({ ...sale, voided: true }).delta, 0);
  const future = { ...sale, day: "2026-12-17", cashDelta: 0 };
  assert.equal(move(future).label, "Scheduled");
  assert.equal(bankState(future, 1, today), "Scheduled");
  assert.equal(bankState({ ...sale, voided: true }, 1, today), "Voided");
  assert.equal(bankState({ ...sale, marked: [1] }, 1, today), "Cleared");
  assert.equal(bankState({ ...sale, cleared: [1] }, 1, today), "Reconciled");
  assert.equal(bankState(sale, 1, today), "Open");
  const transfer = { ...sale, bankStates: { "1": "Reconciled", "2": "Cleared" } };
  assert.equal(bankState(transfer, 1, today), "Reconciled");
  assert.equal(bankState(transfer, 2, today), "Cleared");
});

test("late CRM callbacks stay bound to the originating book", async t => {
  const requests = [];
  t.mock.method(globalThis, "fetch", async (url, options) => {
    requests.push({ url, options });
    return Response.json({ ok: true });
  });
  const first = api.bookClient("book/a");
  const second = api.bookClient("book-b");
  await second("/crm/people");
  await first("/crm/people", { name: "A" });
  await assert.rejects(api.bookClient()("/crm/people"), /Choose a book/);
  await assert.rejects(first("https://example.org"), /Invalid book/);
  assert.deepEqual(requests.map(r => r.url), [
    "/api/books/book-b/crm/people", "/api/books/book%2Fa/crm/people",
  ]);
  assert.equal(requests[0].options, undefined);
  assert.deepEqual(requests[1].options, {
    method: "POST",
    headers: { "Content-Type": "application/json", "X-Ledger": "local" },
    body: JSON.stringify({ name: "A" }),
  });
});

test("imports and attachments preserve file identifiers and binary uploads", async t => {
  const zip = new Blob(["example"]);
  t.mock.method(globalThis, "fetch", async (url, options) => {
    assert.equal(url, "/api/books/imports/restore/a%2Fb");
    assert.equal(options.body, zip);
    assert.equal(options.method, "POST");
    assert.equal(options.headers["X-Ledger"], "local");
    assert.equal(options.headers["Content-Type"], "application/zip");
    return Response.json({ restored: true });
  });
  assert.deepEqual(await api.restoreBackup("a/b", zip), { restored: true });
  assert.equal(api.importFile("documents", "batch", 0), "/api/books/imports/documents/batch/0");
  assert.equal(api.importFile("originals", "a/b", "0001"), "/api/books/imports/originals/a%2Fb/0001");
  assert.equal(api.bookFile("a", "x?y"), "/api/books/a/files/x%3Fy");
});

test("service errors and non-PDF responses cannot pass as downloads", async t => {
  const results = [
    Response.json({ error: "Needs review" }, { status: 409 }),
    new Response("<html>"),
    new Response("error"),
    new Response("pdf", { headers: { "Content-Type": "application/pdf" } }),
  ];
  t.mock.method(globalThis, "fetch", async () => results.shift());
  await assert.rejects(api.bookClient()(), /Needs review/);
  await assert.rejects(api.bookClient()(), /unreadable/);
  await assert.rejects(api.invoicePdf("a", 1), /PDF unavailable/);
  assert.equal(await (await api.invoicePdf("b", 2)).text(), "pdf");
});

test("only the referring parent can control a frame and unsubscribe detaches it", async t => {
  const sent = [];
  const origin = "http://127.0.0.1:18326";
  globalThis.window = new EventTarget();
  window.parent = { postMessage: (...args) => sent.push(args) };
  globalThis.location = new URL("http://127.0.0.1:8317/twenty/bills?surface=panel");
  globalThis.document = { referrer: origin + "/accounting/bills" };
  const host = await load("../host.ts");
  assert.equal(host.surface, "panel");
  const { workspaceUrl, initialPage, documentActions, customFieldKind, documentKindFor, prepareWorkspace, refreshWorkspaceDirectory } = await load("./workspace.ts");
  await t.test("the picker refreshes across tabs without switching books or applying stale results", async () => {
    const directory = { books: [{ id: "current" }, { id: "other", name: "Imported" }] };
    const results = [];
    const errors = [];
    const start = (get, current = () => true) =>
      refreshWorkspaceDirectory("current", get, current, value => results.push(value), message => errors.push(message));
    await start(async (...args) => {
      assert.deepEqual(args, []);
      return directory;
    });
    let active = true;
    const late = start(async () => ({ books: [{ id: "current" }] }), () => active);
    const failed = start(async () => { throw Error("late error"); }, () => active);
    active = false;
    await Promise.all([late, failed]);
    assert.deepEqual(errors, []);
    await start(async () => ({ books: [{ id: "unrelated" }] }));
    await start(async () => { throw Error("offline"); });
    assert.deepEqual(results, [directory]);
    assert.match(errors[0], /workspace/i);
    assert.equal(errors[1], "offline");
  });
  await t.test("creation reports opening only after success and switching never creates a copy", async () => {
    const steps = [];
    const show = message => steps.push(message);
    const create = { op: "create", source: "uploaded" };
    const created = await prepareWorkspace(create, async (path, payload) => {
      assert.equal(path, "");
      assert.equal(payload, create);
      assert.equal(steps.length, 1);
      assert.match(steps[0], /Creating your workspace/);
      return { id: "new" };
    }, show);
    assert.equal(created.id, "new");
    assert.equal(steps[1], "Opening workspace…");
    steps.length = 0;
    const existing = { op: "switch", id: "existing" };
    assert.equal(await prepareWorkspace(existing, assert.fail, show), existing);
    assert.deepEqual(steps, ["Opening workspace…"]);
    steps.length = 0;
    await assert.rejects(prepareWorkspace(create, async () => { throw Error("offline"); }, show), /offline/);
    assert.equal(steps.length, 1);
    assert.match(steps[0], /Creating/);
  });
  assert.equal(documentKindFor("Transactions"), undefined);
  assert.equal(documentKindFor("Bills"), "Bill");
  assert.equal(customFieldKind("Invoices"), "Invoice");
  assert.equal(customFieldKind("Chart of accounts"), "Account");
  assert.equal(customFieldKind("Transactions"), "Expense");
  assert.equal(customFieldKind("Overview"), undefined);
  assert.deepEqual(documentActions("Invoice"), ["Receipt", "Sale"]);
  assert.deepEqual(documentActions("Bill"), ["Payment", "Expense"]);
  assert.deepEqual(documentActions(""), []);
  assert.equal(initialPage, "Bills");
  assert.equal(workspaceUrl("Transactions", 42).href, origin + "/accounting/sales-and-expenses?entry=42");
  assert.equal(workspaceUrl("Create").search, "?create=1");
  assert.equal(workspaceUrl("Import data").href, origin + "/settings/import-data");
  assert.equal(workspaceUrl("Invoices").href, origin + "/accounting/invoices");
  const registry = JSON.parse(readFileSync(new URL("../../twenty/workspace.json", import.meta.url)));
  for (const { label, slug } of Object.values(registry.pages).filter(p => p.fallback && p.slug !== "import-data"))
    assert.equal(workspaceUrl(label).pathname, "/accounting/" + slug);
  for (const { title, slug } of registry.workflows)
    assert.equal(workspaceUrl(title).pathname, "/accounting/" + slug);
  for (const [slug, {title}] of Object.entries({...registry.worksheets, ...registry.importedViews}))
    assert.equal(workspaceUrl(title).pathname, "/accounting/" + slug);
  assert.equal(workspaceUrl("Bank transactions").pathname, "/accounting/bank-transactions");
  assert.throws(() => workspaceUrl("Not a tab"), /Unknown accounting destination/);
  const received = [];
  const stop = host.listenHost(event => received.push(event.data));
  const emit = (source, origin, data) =>
    window.dispatchEvent(Object.assign(new Event("message"), { source, origin, data }));
  emit({}, origin, "wrong source");
  emit(window.parent, "http://localhost", "wrong origin");
  emit(window.parent, origin, "accepted");
  stop();
  emit(window.parent, origin, "stale");
  assert.deepEqual(received, ["accepted"]);
  host.launch("Bill", "001");
  assert.deepEqual(sent, [[{ type: "ledger:document", intent: "Bill", record: "001" }, origin]]);
});

test("transaction actions agree across bank, detail, payment and delivery", async () => {
  const { canCorrect, canVoid, canCopy, canEdit, canPay, canApply, paymentFor, applicationTarget } = await load("./transactions.ts");
  const { partyFor, matchesFlow } = await load("../movement.ts");
  assert.equal(partyFor("Journal"), undefined);
  for (const kind of ["Invoice", "Bill"]) {
    assert.equal(applicationTarget(paymentFor(kind)), kind);
    const customer = kind === "Invoice";
    assert.ok(matchesFlow({ kind }, customer ? "Sales" : "Expenses"));
    assert.ok(!matchesFlow({ kind }, customer ? "Expenses" : "Sales"));
    assert.equal(partyFor(kind), partyFor(paymentFor(kind)));
  }
  const row = { detail: { items: [] }, cleared: [], links: [], balance: 100 };
  for (const kind of ["Invoice", "Bill"]) {
    const doc = { ...row, kind };
    assert.ok(canEdit(doc) && canPay(doc) && canCopy(doc));
    assert.ok(!canApply(doc) && !canPay({ ...doc, balance: 0 }));
    for (const flag of ["original", "correction", "voided", "replacedBy"]) {
      const old = { ...doc, [flag]: true };
      assert.ok(!canPay(old) && !canEdit(old) && !canVoid(old), flag);
    }
    for (const guard of [{ imported: true }, { cleared: [1] }, { links: [1] },
                          { detail: { managed: true } }, { correctionBlock: "Protected" }]) {
      const locked = { ...doc, ...guard };
      assert.ok(!canCorrect(locked) && !canVoid(locked) && !canEdit(locked));
    }
    assert.ok(canCorrect({ ...doc, marked: [1] }) && !canVoid({ ...doc, marked: [1] }));
    assert.ok(!canEdit({ ...doc, orderPortion: 1 }));
  }
  for (const kind of ["CreditMemo", "VendorCredit", "Receipt", "Payment"]) {
    const linked = { ...row, kind, links: [1] };
    assert.equal(canCorrect(linked), ["Receipt", "Payment"].includes(kind));
    assert.ok(canApply(linked) && !canPay(linked));
    assert.equal(partyFor(applicationTarget(kind)), partyFor(kind));
    assert.ok(!canApply({ ...linked, correction: "Void" }));
    assert.equal(partyFor(kind), ["Receipt", "CreditMemo"].includes(kind) ? "Customer" : "Vendor");
  }
});

test("native quick actions follow the same routes and intents as document tabs", () => {
  const workspace = JSON.parse(readFileSync(new URL("../../twenty/workspace.json", import.meta.url)));
  const source = readFileSync(new URL("../../twenty/settings/actions.cjs", import.meta.url), "utf8");
  const render = (component, props) => {
    assert.ok(component);
    return props;
  };
  const calls = [];
  const env = {
    window: { ownBookWorkspace: workspace }, n: {jsx: render, jsxs: render},
    Qe: {}, k: {Trigger: {}, Section: {}, ActionItem: {}}, Ke: {}, Be: {}, cn: {}, Yt: {},
    requestAnimationFrame: fn => fn(), document: {dispatchEvent: e => calls.push(e.detail)},
    CustomEvent: class { constructor(type, props) { this.detail = props.detail; } },
    location: {assign: path => calls.push(path)},
  };
  for (const icon of source.match(/LedgerIcon\w+/g)) env[icon] = icon;
  const menu = new Function(...Object.keys(env), source + "\nreturn OwnBookQuickActions();")(...Object.values(env));
  const groups = menu.children[1].children;
  assert.deepEqual(groups.map(g => g.label), ["Sales", "Expenses", "Data"]);
  for (const [i, page] of [workspace.pages.invoices, workspace.pages.bills].entries()) {
    calls.length = 0;
    for (const item of groups[i].children) item.onClick();
    assert.deepEqual(calls.map(c => c.intent).sort(), ["new", ...page.actions].sort());
    assert.ok(calls.every(c => c.slug === page.slug));
  }
  groups[2].children[0].onClick();
  assert.equal(calls.at(-1), "/settings/import-data");
});

test("dashboard entry and report links open in the host so downloads survive navigation", async () => {
  const { runInNewContext } = await import("node:vm");
  const registry = JSON.parse(readFileSync(new URL("../../twenty/workspace.json", import.meta.url)));
  const origin = "http://127.0.0.1:18325";
  const opened = [];
  const handlers = [];
  const activation = { isActive: true };
  const frame = { src: registry.bookOrigin + "/twenty/overview?widget=recent", contentWindow: {} };
  const hostWindow = {
    ownBookWorkspace: registry,
    addEventListener: (type, handler) => { if (type === "message") handlers.push(handler); },
    open: (...args) => opened.push(args),
  };
  runInNewContext(readFileSync(new URL("../../twenty/dashboard-controls.js", import.meta.url), "utf8"), {
    URL, window: hostWindow, location: { origin }, navigator: { userActivation: activation },
    document: {
      head: { append() {} }, createElement: () => ({}), addEventListener() {},
      querySelectorAll: selector => selector === "#root iframe" ? [frame] : [],
    },
    sessionStorage: { getItem: () => null },
    ResizeObserver: class {}, MutationObserver: class { observe() {} },
  });
  const emit = (data, source = frame.contentWindow, from = registry.bookOrigin) =>
    handlers.forEach(fn => fn({ data, source, origin: from }));
  globalThis.window = frame.contentWindow;
  globalThis.location = new URL(frame.src);
  globalThis.document = { referrer: origin + "/accounting/overview" };
  window.parent = { postMessage(data, to) { assert.equal(to, origin); emit(data); } };
  const { launch } = await load("./workspace.ts", "widget");
  launch("Transactions", 5);
  launch("Create");
  launch("Reports");
  const message = { type: "ownbook:open-page", slug: "reports" };
  emit(message, {});
  emit(message, window, origin);
  emit({ ...message, slug: "../other" });
  emit({ ...message, record: 1 });
  emit({ ...message, slug: registry.pages.transactions.slug, record: -1 });
  activation.isActive = false;
  emit(message);
  assert.deepEqual(opened, ["sales-and-expenses?entry=5", "sales-and-expenses?create=1", "reports"]
    .map(path => [origin + "/accounting/" + path, "_blank", "noopener"]));
});

test("job and report row counts agree with their labels", async () => {
  const { countLabel } = await load("../format.tsx");
  assert.equal(countLabel(1, "entry", "entries"), "1 entry");
  assert.equal(countLabel(2, "entry", "entries"), "2 entries");
  assert.equal(countLabel(1, "line"), "1 line");
});

test("restored document, line, journal and report fields share one lookup for filters and CSV", async () => {
  const { entriesFor, exportFields, searchFields } = await load("../settings/custom-fields/entries.ts");
  const field = value => ({ label: "Project", value, print: false });
  const doc = { detail: {
    custom: { invoice: field("000051") },
    sourceLines: [{ OwnBookFields: { sales: field("000004"), track: field("West") } },
                  { OwnBookFields: { track: field("East") } }],
    journalFieldLines: [{ OwnBookFields: { journal: field("001") } }],
    reportRows: [{ row: 4, fields: { report: field("000002") } }],
  } };
  const bill = { detail: { sourceLines: [{ OwnBookFields: { purchase: field("000007") } }] } };
  const original = JSON.stringify(doc);
  const defs = ["invoice", "sales", "track", "purchase", "journal", "report"].map(id => ({id, label:id}));
  const csv = exportFields([doc, bill], defs);
  assert.deepEqual(csv.headers, defs.map(d => d.label));
  assert.deepEqual(csv.values(doc), ["000051", "000004", "Line 1: West | Line 2: East", "", "001", "000002"]);
  assert.deepEqual(csv.values(bill), ["", "", "", "000007", "", ""]);
  assert.equal(entriesFor(doc).track.print, false);
  assert.ok(searchFields(doc).includes("000004"));
  assert.equal(JSON.stringify(doc), original);
});

test("payment labels follow the linked document after an edit or import", async () => {
  const { allocationNumber } = await load("../format.tsx");
  const documents = [
    { id: 9, num: "INV-00009", documentNumber: "INV-00007", detail: {} },
    { id: 13, num: "BILL-00013", ref: "BILL-00011", detail: {} },
    { id: 14, num: "p4", detail: { sourceRef: "R-042" } },
  ];
  const labels = documents.map(({ id, num }) => allocationNumber({ id, num }, documents));
  assert.deepEqual(labels, ["INV-00007", "BILL-00011", "R-042"]);
  assert.equal(allocationNumber({ id: 202, num: "legacy" }, documents), "legacy");
});
