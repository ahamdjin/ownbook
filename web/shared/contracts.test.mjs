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
  const { workspaceUrl, initialPage, documentActions, customFieldKind, documentKindFor, prepareWorkspace, refreshWorkspaceDirectory, watchWorkspaceDirectory } = await load("./workspace.ts");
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
  await t.test("each standalone tab remembers its selection without overwriting the next tab's default", async () => {
    const { preferredBook, rememberBook } = await load("./workspace.ts");
    const storage = () => {
      const items = new Map();
      return { setItem: (key, value) => items.set(key, value), getItem: key => items.get(key) ?? null };
    };
    const previous = ["localStorage", "sessionStorage"].map(key =>
      [key, Object.getOwnPropertyDescriptor(globalThis, key)]);
    const useTab = value => Object.defineProperty(globalThis, "sessionStorage", { configurable: true, value });
    const first = storage();
    const books = [{ id: "a" }, { id: "b" }];
    try {
      Object.defineProperty(globalThis, "localStorage", { configurable: true, value: storage() });
      useTab(first);
      rememberBook("a", false, books);
      useTab(storage());
      assert.equal(preferredBook(), "a");
      rememberBook("b", true, books);
      useTab(first);
      assert.equal(preferredBook(), "a");
      rememberBook("a", false, books);
      useTab(storage());
      assert.equal(preferredBook(), "b");
    } finally {
      for (const [key, descriptor] of previous) {
        if (descriptor) Object.defineProperty(globalThis, key, descriptor);
        else delete globalThis[key];
      }
    }
  });
  await t.test("saving a book refreshes only that book's widgets and preserves other workspaces", async () => {
    const { notifyBookUpdate, watchBookUpdates } = await load("./workspace.ts");
    const previous = Object.getOwnPropertyDescriptor(globalThis, "localStorage");
    const signal = key => window.dispatchEvent(Object.assign(new Event("storage"), { key }));
    const values = new Map();
    Object.defineProperty(globalThis, "localStorage", {
      configurable: true,
      value: { setItem(key, value) {
        if (values.get(key) !== value) signal(key);
        values.set(key, value);
      } },
    });
    const updates = [];
    const stopA = watchBookUpdates("a", true, () => updates.push("a"));
    const stopB = watchBookUpdates("b", true, () => updates.push("b"));
    const stopLocal = watchBookUpdates("a", false, () => updates.push("local"));
    try {
      notifyBookUpdate("b");
      notifyBookUpdate("b");
      signal("company");
      notifyBookUpdate("a");
      assert.deepEqual(updates, ["b", "b", "a", "local"]);
      stopB();
      notifyBookUpdate("b");
      assert.equal(updates.length, 4);
      localStorage.setItem = () => { throw Error("storage disabled"); };
      assert.doesNotThrow(() => notifyBookUpdate("a"));
    } finally {
      stopA();
      stopB();
      stopLocal();
      if (previous) Object.defineProperty(globalThis, "localStorage", previous);
      else delete globalThis.localStorage;
    }
  });
  await t.test("a picker tracks directory changes only while open, without sharing book IDs", async () => {
    const writes = [];
    const previous = Object.getOwnPropertyDescriptor(globalThis, "localStorage");
    Object.defineProperty(globalThis, "localStorage", {
      configurable: true, value: { setItem: (...args) => writes.push(args) },
    });
    let count = 0;
    const stop = watchWorkspaceDirectory(() => ++count);
    try {
      const signal = key => window.dispatchEvent(Object.assign(new Event("storage"), {key}));
      const prepare = (op, api) => prepareWorkspace({ op }, api, () => {});
      await prepare("switch", assert.fail);
      await assert.rejects(prepare("create", async () => { throw Error("busy"); }), /busy/);
      assert.equal(writes.length, 0);
      await prepare("create", async () => ({id: "private-book"}));
      assert.equal(writes.length, 1);
      const [[key, value]] = writes;
      assert.notEqual(key, "company");
      assert.ok(!value.includes("private-book"));
      signal("company");
      signal("ledger-updated");
      assert.equal(count, 0);
      signal(key);
      window.dispatchEvent(new Event("focus"));
      assert.equal(count, 2);
      stop();
      signal(key);
      window.dispatchEvent(new Event("focus"));
      assert.equal(count, 2);
    } finally {
      stop();
      if (previous) Object.defineProperty(globalThis, "localStorage", previous);
      else delete globalThis.localStorage;
    }
  });
  await t.test("retry opening a created book without creating or importing it twice", async () => {
    const { openBoundWorkspace } = await load("./workspace.ts");
    const requests = [];
    const ticket = "a".repeat(64);
    const tab = { workspaceTab: "b".repeat(32) };
    const results = [{id: "new"}, new Error("Busy"), {}, {ticket}];
    const api = async (path, body) => {
      requests.push([path, body]);
      const next = results.shift();
      if (next instanceof Error) throw next;
      return next;
    };
    const create = { op: "create", name: "Haven", source: "verified" };
    const target = await prepareWorkspace(create, api, () => {});
    await assert.rejects(openBoundWorkspace(target.id, tab, api), /Busy/);
    const retry = await prepareWorkspace({ op: "switch", id: target.id }, api, () => {});
    await assert.rejects(openBoundWorkspace(retry.id, tab, api), /open the workspace/);
    const opened = openBoundWorkspace(retry.id, tab, api);
    await Promise.resolve();
    window.dispatchEvent(new Event("pagehide"));
    await opened;
    assert.deepEqual(requests, [["", create], ...Array(3).fill(["/new/open", tab])]);
    assert.deepEqual(sent.pop(), [{type: "ledger:switch", ticket}, origin]);
  });
  await t.test("a ticket keeps the picker busy until navigation, with a retry if navigation stalls", async t => {
    const { openBoundWorkspace } = await load("./workspace.ts");
    t.mock.timers.enable({ apis: ["setTimeout", "setInterval"] });
    let requests = 0;
    const open = () => openBoundWorkspace("book", {}, async () => {
      requests++;
      return {ticket: "a".repeat(64)};
    });
    let done = false;
    const moving = open().then(() => { done = true; });
    await Promise.resolve();
    await Promise.resolve();
    assert.equal(done, false);
    window.dispatchEvent(new Event("pagehide"));
    await moving;
    const stalled = open();
    await Promise.resolve();
    t.mock.timers.tick(60000);
    await assert.rejects(stalled, /did not open/);
    assert.equal(requests, 2);
    assert.deepEqual(sent.splice(0), Array(2).fill([{type:"ledger:switch", ticket:"a".repeat(64)}, origin]));
  });
  await t.test("slow opening reports elapsed time and stops on failure", async (t) => {
    const { openBoundWorkspace } = await load("./workspace.ts");
    t.mock.timers.enable({ apis: ["Date", "setInterval"] });
    const messages = [];
    let fail;
    const pending = openBoundWorkspace("book", {}, () => new Promise((_, reject) => {
      fail = reject;
    }), message => messages.push(message));
    t.mock.timers.tick(10000);
    assert.match(messages[0], /10s elapsed.*Keep this tab open/);
    fail(new Error("Startup failed"));
    await assert.rejects(pending, /Startup failed/);
    t.mock.timers.tick(20000);
    assert.equal(messages.length, 1);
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
  await t.test("returning home or selecting the current book needs no tab release", async () => {
    const registry = JSON.parse(readFileSync(new URL("../../twenty/workspace.json", import.meta.url)));
    const before = sent.length;
    assert.deepEqual(await host.workspaceHandoff(registry.defaultHost), {});
    assert.deepEqual(await host.workspaceHandoff(origin), {});
    assert.equal(sent.length, before);
  });
  await t.test("only the current host can identify the tab leaving a workspace", async () => {
    const handoff = host.workspaceHandoff();
    assert.deepEqual(sent.at(-1), ["ledger:workspace-tab", origin]);
    const message = workspaceTab => ({type: "ledger:workspace-tab", workspaceTab});
    emit({}, origin, message("a".repeat(32)));
    emit(window.parent, "http://localhost", message("b".repeat(32)));
    emit(window.parent, origin, message("incomplete"));
    emit(window.parent, origin, message("c".repeat(32)));
    assert.deepEqual(await handoff, {workspaceTab: "c".repeat(32)});
  });
  await t.test("a picker opened during registration can finish without a second click", async t => {
    t.mock.timers.enable({ apis: ["setInterval", "setTimeout"] });
    const start = sent.length;
    const handoff = host.workspaceHandoff();
    emit(window.parent, origin, {type: "ledger:workspace-tab", workspaceTab: undefined});
    t.mock.timers.tick(1600);
    const requests = sent.slice(start);
    assert.ok(requests.length > 1);
    for (const request of requests)
      assert.deepEqual(request, ["ledger:workspace-tab", origin]);
    const workspaceTab = "d".repeat(32);
    emit(window.parent, origin, {type: "ledger:workspace-tab", workspaceTab});
    assert.deepEqual(await handoff, {workspaceTab});
    t.mock.timers.tick(3000);
    assert.equal(sent.length, start + requests.length);
  });
  await t.test("a disconnected picker times out and stops requesting a tab ID", async t => {
    t.mock.timers.enable({ apis: ["setInterval", "setTimeout"] });
    const failure = assert.rejects(host.workspaceHandoff(), /Workspace connection unavailable/);
    t.mock.timers.tick(2000);
    await failure;
    const end = sent.length;
    t.mock.timers.tick(3000);
    assert.equal(sent.length, end);
  });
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
    window: { ownBookWorkspace: workspace, open: (...args) => calls.push(args) }, n: {jsx: render, jsxs: render},
    Qe: {}, k: {Trigger: {}, Section: {}, ActionItem: {}}, Ke: {}, Be: {}, cn: {}, Yt: {},
    requestAnimationFrame: fn => fn(), document: {dispatchEvent: e => calls.push(e.detail)},
    CustomEvent: class { constructor(type, props) { this.detail = props.detail; } },
    location: {assign: path => calls.push(path)},
  };
  for (const icon of source.match(/LedgerIcon\w+/g)) env[icon] = icon;
  const menu = new Function(...Object.keys(env), source + "\nreturn OwnBookQuickActions();")(...Object.values(env));
  const groups = menu.children[1].children;
  assert.deepEqual(groups.map(g => g.label), ["Sales", "Expenses", "Data", "Help"]);
  for (const [i, page] of [workspace.pages.invoices, workspace.pages.bills].entries()) {
    calls.length = 0;
    for (const item of groups[i].children) item.onClick();
    assert.deepEqual(calls.map(c => c.intent).sort(), ["new", ...page.actions].sort());
    assert.ok(calls.every(c => c.slug === page.slug));
  }
  groups[2].children[0].onClick();
  assert.equal(calls.at(-1), "/settings/import-data");
  calls.length = 0;
  for (const item of groups[3].children) item.onClick();
  assert.deepEqual(calls, [
    ["https://ownbook1.vercel.app/docs", "_blank", "noopener,noreferrer"],
    ["https://ownbook1.vercel.app/#report", "_blank", "noopener,noreferrer"],
  ]);
});

test("import help follows the current task without sending local data", async () => {
  const { importGuide, openSupport } = await load("./support.ts");
  assert.equal(importGuide("files", false, false), "quickbooks");
  assert.equal(importGuide("more", false, true), "xero");
  assert.equal(importGuide("review", false, true), "review");
  assert.equal(importGuide("review", true, false), "troubleshooting");
  const opened = [];
  const previous = globalThis.window;
  try {
    globalThis.window = { open: (...args) => opened.push(args) };
    openSupport("report");
    assert.deepEqual(opened, [["https://ownbook1.vercel.app/#report", "_blank", "noopener,noreferrer"]]);
  } finally {
    if (previous === undefined) delete globalThis.window;
    else globalThis.window = previous;
  }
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

test("imported detail resolves duplicate labels by field ID without changing print snapshots", async () => {
  const { displayFields, exportFields } = await load("../settings/custom-fields/entries.ts");
  const fields = {
    a: { definition: "108", label: "Code", value: "000101", print: false },
    b: { definition: "109", label: "Code", value: "0", print: false },
    c: { definition: "108", label: "Code", value: "false", print: false },
    d: { label: "Tag", value: "000047", print: true },
  };
  const definitions = ["Code", "Code (sales 2)", "Code (Vendor 2)", "Renamed tag"]
    .map((label, i) => ({ label, id: "abcd"[i] }));
  const doc = { detail: { custom: fields } };
  const original = JSON.stringify(fields);
  const csv = exportFields([doc], definitions);
  const detail = displayFields(fields, definitions.toReversed());
  assert.deepEqual(detail.slice(0, 3).map(f => f.label), csv.headers.slice(0, 3));
  assert.deepEqual(detail.map(f => f.value), csv.values(doc));
  assert.equal(detail[3].label, "Tag");
  assert.deepEqual(displayFields(fields, definitions, true), [fields.d]);
  assert.deepEqual(displayFields(fields), Object.values(fields));
  assert.equal(JSON.stringify(fields), original);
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

test("activity totals include only the selected originals and their settled offsets", async () => {
  const { activityDeltas } = await load("../movement.ts");
  const today = "2026-12-25";
  for (const kind of ["Sale", "Expense", "Receipt", "Payment"]) {
    const sign = ["Sale", "Receipt"].includes(kind) ? 1 : -1;
    const sale = { id: 1, kind, day: today, cashDelta: 3500 * sign };
    const reversed = { ...sale, id: 2, cashDelta: 2175 * sign, correction: "Reverse", offset: 3 };
    const offset = { id: 3, original: 2, kind: "Journal", day: today, cashDelta: -2175 * sign };
    const unrelated = { ...offset, original: 4, id: 5 };
    const book = { today, accounts: [], acts: [offset, reversed, unrelated, sale] };
    assert.deepEqual(activityDeltas(book, kind), [-2175 * sign, 2175 * sign, 3500 * sign]);
    assert.deepEqual(activityDeltas(book, kind, [sale]), [3500 * sign]);
    assert.deepEqual(activityDeltas(book, kind, [reversed]), [-2175 * sign, 2175 * sign]);
    assert.deepEqual(activityDeltas(book, kind, []), []);
    offset.day = "2026-12-26";
    offset.lines = [];
    assert.deepEqual(activityDeltas(book, kind, [reversed]), [2175 * sign]);
    offset.day = today;
    reversed.voided = offset.voided = true;
    assert.deepEqual(activityDeltas(book, kind), [3500 * sign]);
  }
});

test("contact groups and filters distinguish duplicate names and preserve linked roles", async () => {
  const { reportContacts } = await load("../directory.ts");
  const link = { crm_source: "companies", crm_id: "shared", name: "Red Elm" };
  const { options, keyFor, labelFor } = reportContacts([
    { id: 1, name: "Maple", kind: "Customer" },
    { id: 2, name: "Maple", kind: "Vendor" },
    { id: 3, ...link, kind: "Customer" },
    { id: 4, ...link, kind: "Vendor" },
    { id: 5, name: "Maple", kind: "Customer" },
  ]);
  assert.equal(options.length, 4);
  assert.equal(new Set(options.map(o => o.name)).size, 4);
  assert.equal(keyFor("3"), "companies:shared");
  assert.equal(keyFor(4), keyFor(3));
  assert.equal(keyFor("companies:shared"), keyFor(4));
  assert.equal(labelFor(4), "Red Elm");
  assert.equal(labelFor(2), "Maple · Vendor");
  assert.notEqual(labelFor(1), labelFor(5));
  assert.equal(labelFor(null), "No contact");
});

test("correction labels preserve face amounts while cash follows posting dates", async () => {
  const { historyStatus } = await load("../format.tsx");
  const { motion } = await load("../movement.ts");
  const today = "2026-12-25";
  const movement = motion([{id: 3, role: "BANK"}], today);
  const original = {day: "2026-12-08", amount: 3000, lines: [{account: 3, value: -3000}]};
  const reverse = {...original, correction: "Reverse"};
  const offset = {day: "2026-12-19", original: 5, lines: [{account: 3, value: 3000}]};
  for (const [row, label, delta] of [
    [{...original, correction: "Void", voided: true}, "Voided", 0],
    [reverse, "Reversed", -3000],
    [offset, "Offset", 3000],
    [{...offset, voided: true}, "Offset", 0],
    [{...offset, day: "2027-01-01"}, "Offset", 0],
    [{...original, paymentState: "Posted"}, "", -3000],
  ]) {
    assert.equal(historyStatus(row, today), label);
    assert.equal(movement(row).delta, delta);
  }
  for (const state of ["Voided", "Reversed", "Offset", "Partial", "Open", "Paid"])
    assert.equal(historyStatus({...reverse, paymentState: state}, today),
      ["Partial", "Open", "Paid"].includes(state) ? "" : state);
  assert.equal(reverse.amount, 3000);
});
