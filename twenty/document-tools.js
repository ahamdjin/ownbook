// Only the local document tools live in frames. Twenty owns the list, view
// state, row selection and the record side panel, including its CRM tabs.
(() => {
  const origin = window.ownBookWorkspace.bookOrigin;
  const sections = Object.keys(window.ledgerLists || {});
  // Older offline workspaces keep their own schema until upgraded.
  const legacy = window.ledgerLists?.invoices?.[0] === "/objects/ledgerEntries";
  const objectName = legacy ? "ledgerEntry" : "transaction";
  const tableSelector = legacy ? '[id^="record-table-ledgerEntries-"]' : '[id^="record-table-transactions-"]';
  const sales = window.ownBookWorkspace.pages.transactions.slug,
    chart = window.ownBookWorkspace.pages.accounts.slug;
  const { pages: registry, importedViews, workflows } = window.ownBookWorkspace;
  const pages = Object.entries(registry).map(([frame, page]) => ({ ...page, frame }));
  const endpoints = Object.fromEntries(pages.map(page => [page.slug, page.frame]));
  const imported = Object.keys(importedViews);
  const activity = workflows.filter(w => !w.source).map(w => w.slug);
  const orders = workflows.filter(w => w.source).map(w => w.slug);
  const entries = [sales, "invoices", "bills", ...activity];
  const byType = [...activity, ...orders];
  // These are view names. Keep the underlying object and its API unchanged.
  const titles = {
    [sales]: registry.transactions.label,
    ...Object.fromEntries(Object.entries(importedViews).map(([slug, page]) => [slug, page.title])),
    ...Object.fromEntries(workflows.map(page => [page.slug, page.title])),
    ...Object.fromEntries(Object.entries(window.ownBookWorkspace.worksheets).map(([slug, page]) => [slug, page.title])),
    overview: "Business overview",
  };
  const pageTitle = slug => titles[slug] || (slug.charAt(0).toUpperCase() + slug.slice(1)).replaceAll("-", " ");
  window.ownBookPageName = () => {
    const slug = location.pathname.match(/^\/accounting\/([a-z-]+)\/?$/)?.[1];
    return sections.includes(slug) || Object.hasOwn(titles, slug) ? pageTitle(slug) : null;
  };
  const columnLabels = {
    [sales]: { Transaction: "Name", Outstanding: "Open balance" },
    [chart]: { Account: "Account name", Group: "Account type", Type: "Detail type" },
    "bank-transactions": { Name: "From/To", Description: "Bank description" },
    reconcile: { Name: "Payee", Document: "Ref no.", Spent: "Payment", Received: "Deposit" },
    estimates: { Name: "Customer", Document: "Estimate no." },
    "purchase-orders": { Name: "Vendor", Document: "Order no." },
    "employees-and-time": { Seconds: "Time (sec)" },
    recurring: { Schedule: "Template name", "Next date": "Next run" },
    bills: { Transaction: "Vendor", Document: "Bill no.", Date: "Bill date", Outstanding: "Balance due" },
    invoices: { Transaction: "Customer", Document: "Invoice no.", Date: "Invoice date", Outstanding: "Balance due" },
    expenses: { Transaction: "Payee" },
    "bill-payments": { Transaction: "Vendor" },
    "payments-received": { Transaction: "Customer" },
    "sales-receipts": { Transaction: "Customer" },
  };
  window.ownBookField = field => {
    const columns = columnLabels[current()];
    if (!columns || !Object.hasOwn(columns, field.label)) return field;
    return {...field, label:columns[field.label]};
  };
  // Update only label text. Preserve the native header, sort, drag and menu controls.
  const labels = new Map();
  function label(node, value) {
    if (!node || node.nodeType !== Node.TEXT_NODE || node.data === value) return;
    labels.set(node, {before:node.data, after:value});
    node.data = value;
  }
  let lastPage;
  function present(slug, bar) {
    for (const [node, {before, after}] of labels) {
      if (!node.isConnected || slug !== lastPage || node.data !== after) {
        if (node.isConnected && node.data === after) node.data = before;
        labels.delete(node);
      }
    }
    lastPage = slug;
    document.documentElement.toggleAttribute("data-ownbook-list", !!slug);
    if (!slug || !bar) return;
    const header = bar.parentElement.firstElementChild.querySelector(".s9pz9l0");
    label(header?.lastChild, pageTitle(slug));
    // The native placeholder suggests API writes that bypass the accounting workflow.
    const filtered = bar.nextElementSibling?.querySelector('.c1kpeqd8:has(img[src$="/no_match_record.png"]) + .stnv6xh');
    if (filtered && /^No .*found/i.test(filtered.textContent)) {
      label(filtered.firstElementChild?.firstChild, "No matching records");
      label(filtered.lastElementChild?.firstChild, "Try changing the filters for this view.");
    }
    const empty = bar.nextElementSibling?.querySelector('.c1kpeqd8:has(img[src$="/no_record.png"]) + .stnv6xh');
    if (empty && /^Add your first /i.test(empty.textContent)) {
      const emptyTitles = {
        reconcile: "Nothing to reconcile",
        planning: "No plans yet",
        portfolio: "No holdings yet",
        "employees-and-time": "No employee or time records yet",
        "estimates-and-orders": "No estimates or orders yet",
        recurring: "No recurring transactions yet",
      };
      label(empty.firstElementChild?.firstChild, emptyTitles[slug] || "No " + pageTitle(slug).toLowerCase() + " yet");
      const hint = {
        bills: "Choose New bill to record a vendor bill.",
        invoices: "Choose New invoice to bill a customer.",
        "sales-and-expenses": "Choose Create to record your first transaction.",
        "bill-payments": "Record a payment on an open bill.",
        "payments-received": "Record a payment on an open invoice.",
        reconcile: "Add bank transactions before reconciling your account.",
      };
      label(empty.lastElementChild?.firstChild,
        hint[slug] || (imported.includes(slug) || orders.includes(slug)
          ? "Go to Settings → Import data to bring in records from your book."
          : "Records for this book will appear here."));
    }
    const columns = columnLabels[slug];
    if (!columns) return;
    // Existing saved filters and sorts can still carry the schema label.
    for (const remove of bar.querySelectorAll('[data-testid^="remove-icon-"]')) {
      const chip = remove.closest('[role="button"]');
      if (!chip) continue;
      const walker = document.createTreeWalker(chip, NodeFilter.SHOW_TEXT);
      const first = walker.nextNode();
      const key = first?.data.trim();
      if (Object.hasOwn(columns, key)) label(first, columns[key]);
    }
    for (const cell of bar.nextElementSibling?.querySelectorAll(".header-cell") || []) {
      const name = cell.textContent.trim();
      if (!Object.hasOwn(columns, name)) continue;
      const walker = document.createTreeWalker(cell, NodeFilter.SHOW_TEXT);
      while (walker.nextNode()) {
        if (walker.currentNode.data.trim() === name) label(walker.currentNode, columns[name]);
      }
    }
  }
  const style = document.createElement("style");
  style.textContent = `
  ${tableSelector} .table-cell [data-read-only="true"][data-record-table-record-id] {cursor:pointer;}
  /* Keep native links and focus behavior while removing duplicate initials. */
  html[data-ownbook-list] .record-table-cell-display a:is([href^="/object/transaction/"],[href^="/object/ledger"])[data-click-outside-id="link-chip-click-outside-id"] {
    background:transparent; padding-inline:0; color:inherit;
  }
  html[data-ownbook-list] .record-table-cell-display a:is([href^="/object/transaction/"],[href^="/object/ledger"]) > [data-shape="circle"] {display:none}
  html[data-ownbook-list] .record-table-cell-display a:hover [dir="auto"] {text-decoration:underline}
  html[data-ownbook-list] .s9pz9l0 {gap:9px;}
  html[data-ownbook-list] .c1kpeqd8:has(>img[src^="/images/placeholders/"]) {
    display:none!important;
  }
  /* Keep the native table mounted with its filters while a worksheet uses
     the same space. Never display two copies of the records together. */
  iframe[data-document-tools="summary"][data-expanded]{height:100%!important;flex:1 1 auto!important;min-height:0;}
  iframe[data-document-tools="summary"][data-expanded] + div,
  iframe[data-document-tools="summary"][data-expanded] + div + div:has(.record-index-container-gater-for-drag-select){display:none!important;}

  `;
  document.head.append(style);
  // Format only native display cells. Sorting, totals and exports use the stored numbers.
  const bankTable = '[id^="record-table-ledgerBankLines-"]';
  const registers = {
    "bank-transactions": bankTable,
    reconcile: '[id^="record-table-ledgerReconciliationLines-"]',
    [chart]: '[id^="record-table-ledgerAccounts-"]',
  };
  // The shared read model owns direction. Display, sort and filter must
  // agree even if the user hides Type or changes the order of columns.
  let currencies = new Map();
  let historyStates = new Map();
  const renderedMoney = new WeakMap();
  const fieldClass = header => [...header.classList].find(c => /^record-table-column-field-\d+$/.test(c));
  // Reuse the native symbol and exact decimal string. Never round a
  // projected amount through JS Number or change the saved record.
  function presentMoney(node, symbol, digits = 2, prefix = "") {
    const previous = renderedMoney.get(node);
    const raw = previous?.text === node.data ? previous.raw : node.data;
    const match = /^([+−-]?)([\d,]+)(?:\.(\d+))?$/.exec(raw.trim());
    if (!match) return null;
    const fraction = (match[3] || "").padEnd(digits, "0");
    const amount = match[2] + (fraction ? "." + fraction : "");
    const negative = match[1] === "-" || match[1] === "−";
    const sign = !/[1-9]/.test(amount) ? "" : negative ? "−" : "+";
    const text = prefix + sign + symbol + amount;
    renderedMoney.set(node, {raw, text});
    if (node.data !== text) node.data = text;
    return sign === "−" ? "red" : sign ? "green" : undefined;
  }
  function presentPanel(slug) {
    if (!slug) return;
    const fields = document.querySelectorAll('aside [id^="fields-"][id*="-side-panel-"]');
    const keys = {amount:"Amount", balance:entries.includes(slug) ? "Outstanding" : "Balance",
      spent:"Spent", received:"Received", moneyIn:"Money in", moneyOut:"Money out",
      basis:"Cost basis", gain:"Realized"};
    for (const field of fields) {
      const key = field.id.split("-").pop();
      const display = field.querySelector('[class*="_typography_"]');
      if (!display) continue;
      const text = display.firstChild;
      if (["createdBy","updatedBy"].includes(key) && text?.data === "Ledger views · local")
        label(text, "OwnBook · local");
      if (!Object.hasOwn(keys, key)) continue;
      const symbol = display.querySelector("span");
      const value = symbol?.nextSibling;
      if (value?.nodeType !== Node.TEXT_NODE || !symbol.textContent.trim()) continue;
      const id = field.id.split("-side-panel-")[1].slice(0,36);
      const tone = presentMoney(value, symbol.textContent.trim(), currencies.get(id));
      if (tone === null) continue;
      symbol.dataset.bankCurrency = "";
      if (tone && !(key === "amount" && historyStates.has(id))) field.dataset.bankTone = tone;
      else delete field.dataset.bankTone;
    }
  }
  function markMovement(slug) {
    const selector = entries.includes(slug) ? tableSelector : registers[slug] ||
      (slug && '[id^="record-table-ledger"]:has(.header-cell)');
    const table = selector && document.querySelector(selector);
    if (!table) return;
    const tones = {
      Scheduled:"blue", Open:"orange", Cleared:"green", Reconciled:"green", Pending:"blue",
      Overdue:"red", Paid:"green", Partial:"orange", Active:"green", "Needs review":"orange", Accepted:"green",
    };
    const headers = [...table.querySelectorAll(".header-cell")];
    const showStatus = headers.some(h => h.textContent.trim() === "Status");
    for (const header of headers) {
      const key = header.textContent.trim();
      if (!["Amount","Spent","Received","Payment","Deposit","Market value","Cost basis","Asset value","Realized","Running balance","Balance","Money in","Money out","Open balance","Balance due","Outstanding","Status"].includes(key)) continue;
      const col = fieldClass(header);
      if (!col) continue;
      for (const cell of table.querySelectorAll(".table-cell."+col+" .record-table-cell-display")) {
        let tone;
        if (key === "Status") tone = tones[cell.textContent.trim()];
        else {
          const symbol = cell.querySelector("span");
          const node = symbol?.nextSibling;
          const currency = symbol?.textContent.trim();
          if (node?.nodeType !== Node.TEXT_NODE || !currency) continue;
          const row = cell.closest("[data-selectable-id]");
          const id = row?.dataset.selectableId;
          // The face amount stays available for reconciliation. If Status
          // is hidden, keep the correction visible alongside that number.
          const history = key === "Amount" && historyStates.get(id);
          tone = presentMoney(node, currency, currencies.get(id),
            history && !showStatus ? history + " · " : "");
          if (tone === null) continue;
          if (history) tone = undefined;
          symbol.dataset.bankCurrency = "";
        }
        if (tone) cell.dataset.bankTone = tone;
        else delete cell.dataset.bankTone;
      }
    }
  }
  style.append(document.createTextNode(`
    [data-bank-currency] {display:none}
    .record-table-cell-display:has([data-bank-currency]) {font-variant-numeric:tabular-nums}
  `));
  // Narrow Twenty windows navigate straight to the full CRM record, which
  // has no action panel. Open the existing accounting dialog on those rows.
  // Source forms use the same document dialog on all screen sizes.
  function handleAccountingRow(event) {
    const slug = current();
    const source = orders.includes(slug) || slug === "estimates-and-orders";
    const report = slug === "reports";
    if (!source && !report && (!entries.includes(slug) || window.innerWidth > 768))
      return;
    if (
      event.defaultPrevented ||
      event.button !== 0 ||
      event.metaKey ||
      event.ctrlKey ||
      event.altKey ||
      event.shiftKey ||
      !(event.target instanceof Element) ||
      event.target.closest(
        'button,input,select,textarea,[role="checkbox"],[contenteditable="true"]',
      ) ||
      !window.getSelection()?.isCollapsed
    )
      return;
    const path = report ? "/object/ledgerReport/" : source
      ? "/object/ledgerSourceForm/"
      : "/object/" + objectName + "/";
    const cell = event.target.closest(
      ".record-table-cell-content, [data-read-only=true][data-record-table-record-id]",
    );
    const link =
      event.target.closest("a") ||
      cell?.querySelector('a[href^="' + path + '"]') ||
      cell
        ?.closest("[data-selectable-id]")
        ?.querySelector('a[href^="' + path + '"]');
    if (
      !link?.pathname.startsWith(path) ||
      !link.closest(".record-index-container-gater-for-drag-select")
    )
      return;
    const id = link.pathname.slice(path.length);
    if (!/^[a-f0-9-]{36}$/.test(id)) return;
    // Native chips navigate on mouse-down. Keep the row mounted until
    // the click, so a compact screen can open the accounting details.
    event.stopPropagation();
    if (event.type === "mousedown") return;
    event.preventDefault();
    if (report) {
      if (summary?.dataset.section === slug) {
        summary.dataset.report = id;
        sendReport();
      }
      return;
    }
    openForm(slug, source ? "source" : "detail", id);
  }
  document.addEventListener("mousedown", handleAccountingRow, true);
  document.addEventListener("click", handleAccountingRow, true);
  // Forward plain clicks on read-only fields to Twenty's own record chip.
  // Preserve selection, keyboard navigation, CRM links and native controls.
  document.addEventListener(
    "click",
    (event) => {
      if (
        event.button !== 0 ||
        event.defaultPrevented ||
        event.metaKey ||
        event.ctrlKey ||
        event.shiftKey ||
        event.altKey ||
        !entries.includes(current()) ||
        !(event.target instanceof Element) ||
        event.target.closest(
          'a,button,input,select,textarea,[role="button"],[role="checkbox"],[contenteditable="true"]',
        )
      )
        return;
      const cell = event.target.closest(
        tableSelector + ' .table-cell [data-read-only="true"][data-record-table-record-id]',
      );
      if (!cell || !window.getSelection()?.isCollapsed) return;
      const link = cell
        .closest("[data-selectable-id]")
        ?.querySelector(
          'a[href^="/object/' + objectName + '/' +
            CSS.escape(cell.dataset.recordTableRecordId) +
            '"]',
        );
      if (!link) return;
      event.stopPropagation();
      link.click();
    },
    true,
  );
  const current = () =>
    sections.find((slug) => location.pathname === "/accounting/" + slug);
  let summary,
    panel,
    form,
    modal,
    queued = false,
    selected;
  const presets = Object.fromEntries(
    [...pages, ...workflows].filter(page => page.kind).map(page => [page.slug, page.kind]),
  );
  const presetViews = new Map(Object.entries(presets).flatMap(([slug, kind]) => {
    const id = window.ledgerLists?.[slug]?.[1];
    return id ? [[id, {entryKind:{eq:kind}}]] : [];
  }));
  window.ownBookPreset = viewId => presetViews.get(viewId) || {};
  // Existing saved views may already include a user-removable copy of
  // the fixed type. A conjunction of only that type is still unfiltered.
  function onlyPreset(filter, kind) {
    const keys = Object.keys(filter);
    if (!keys.length) return true;
    if (keys.length !== 1 || !kind) return false;
    if (Array.isArray(filter.and)) return filter.and.every(f => onlyPreset(f, kind));
    return filter.entryKind?.eq === kind && Object.keys(filter.entryKind).length === 1;
  }
  let scope;
  function sendReport() {
    if (current() !== "reports" || !summary?.dataset.ready || !summary.dataset.report) return;
    summary.contentWindow?.postMessage({type:"ledger:report", record:summary.dataset.report}, origin);
    delete summary.dataset.report;
  }
  function sendScope() {
    selection();
    if (scope && summary?.dataset.section === scope.slug && current() === scope.slug)
      summary.contentWindow?.postMessage({type:"ledger:scope", ...scope}, origin);
  }
  // A view change cancels its own ID reads. The query comes from Twenty's
  // active list context, independent of selection, pagination and rendering.
  window.ownBookList = (collection, filter, readPage) => {
    const slug = current();
    if (!slug || window.ledgerLists[slug][0] !== "/objects/" + collection) return;
    const controller = new AbortController();
    const {signal} = controller;
    function publish(state, ids = null) {
      if (signal.aborted || current() !== slug) return;
      scope = {slug, state, ids};
      sendScope();
    }
    async function collect() {
      const ids = new Set();
      let count, cursor;
      do {
        const page = await readPage(cursor, signal);
        if (signal.aborted || current() !== slug) return;
        count ??= page?.totalCount;
        if (!Number.isSafeInteger(count) || count < 0 || count !== page?.totalCount ||
            !Array.isArray(page.edges)) throw Error("Invalid list response");
        for (const {node} of page.edges) {
          if (!node?.id || ids.has(node.id)) throw Error("Invalid record ID");
          ids.add(node.id);
        }
        if (ids.size === count) break;
        const next = page.pageInfo?.endCursor;
        if (!next || next === cursor || !page.edges.length || ids.size > count)
          throw Error("Incomplete list");
        cursor = next;
      } while (true);
      publish("ready", [...ids]);
    }
    if (onlyPreset(filter, presets[slug])) publish("ready");
    else {
      publish("loading");
      collect().catch(() => publish("error"));
    }
    return () => controller.abort();
  };
  const panelId = () =>
    new URL(location.href).searchParams
      .get("panel")
      ?.match(
        /^\/object\/(?:transaction|ledgerEntry|ledgerAccount)\/([a-f0-9-]{36})(?:[/?]|$)/,
      )?.[1];

  function make(slug, surface, params = {}) {
    const f = document.createElement("iframe");
    f.dataset.documentTools = surface;
    f.dataset.section = slug;
    f.title = slug + " " + surface;
    f.setAttribute(
      "sandbox",
      "allow-scripts allow-same-origin allow-forms allow-downloads allow-popups allow-popups-to-escape-sandbox",
    );
    f.style.cssText =
      "display:block;flex:none;width:100%;border:0;height:" +
      (surface === "form" ? "100%" : surface === "panel" ? "92px" : "116px");
    f.src =
      origin +
      "/twenty/" +
      (imported.includes(slug) || byType.includes(slug)
        ? "transactions"
        : endpoints[slug] || slug) +
      "?" +
      new URLSearchParams({
        surface,
        ...params,
        ...(imported.includes(slug) ? { view: slug } : {}),
        ...(byType.includes(slug) ? { workflow: slug } : {}),
      });
    return f;
  }

  window.ownBookSelection = (collection, rule, total, loading, error, firstId) => {
    const slug = current();
    if (!slug || window.ledgerLists[slug][0] !== "/objects/" + collection) return;
    const all = rule.mode === "exclusion";
    const ids = all ? rule.excludedRecordIds : rule.selectedRecordIds;
    const count = all ? total : ids.length;
    const state = all && error ? "error"
      : all && (loading || !Number.isInteger(count)) ? "loading" : "ready";
    // The native count probe includes the first selected ID. This is also
    // authoritative for a single remaining row after Select all exclusions.
    const single = count === 1 && state === "ready" ? (all ? firstId : ids[0]) : null;
    selected = {slug, all, ids, count, state, single};
    selection();
  };
  function selection() {
    if (!summary?.isConnected || selected?.slug !== summary.dataset.section ||
        current() !== selected.slug) return;
    const {slug, all, ids, count, state} = selected;
    const list = scope?.slug === slug ? scope : null;
    summary.contentWindow?.postMessage({
      type:"ledger:selection", all, ids, count,
      state: all && state === "ready" ? list?.state || state : state,
      matching: all ? list?.ids : null,
    }, origin);
  }

  function sync() {
    queued = false;
    const slug = current();
    // The record index and view bar are siblings in Twenty 2.70.
    const index =
      slug &&
      document.querySelector(".record-index-container-gater-for-drag-select");
    const bar = index && index.parentElement.previousElementSibling;
    if (
      summary &&
      (!bar ||
        slug !== summary.dataset.section ||
        summary.nextElementSibling !== bar)
    ) {
      currencies.clear();
      historyStates.clear();
      if (scope?.slug !== slug) scope = null;
      if (selected?.slug !== slug) selected = null;
      summary.remove();
      summary = null;
    }
    if (bar && !summary) {
      summary = make(slug, "summary");
      bar.before(summary);
    }
    present(slug, bar);
    markMovement(slug);
    presentPanel(slug);
    const record = entries.includes(slug) || slug === chart ? panelId() : null;
    const header =
      record &&
      document.querySelector(
        'aside a[href*="/object/' +
          (slug === chart ? "ledgerAccount" : objectName) +
          "/" +
          record +
          '"]',
      );
    const rail = header?.closest("aside")?.lastElementChild;
    if (
      panel &&
      (!rail ||
        panel.parentElement !== rail ||
        panel.dataset.record !== record ||
        slug !== panel.dataset.section)
    ) {
      panel.remove();
      panel = null;
    }
    if (rail && !panel && rail.children.length >= 2) {
      panel = make(slug, "panel", { record });
      panel.dataset.record = record;
      rail.firstElementChild.after(panel);
    }
  }
  function schedule() {
    if (!queued) {
      queued = true;
      requestAnimationFrame(sync);
    }
  }
  new MutationObserver(schedule).observe(document, {
    subtree: true,
    childList: true,
    characterData: true,
    attributes: true,
    attributeFilter: ["href", "data-testid"],
  });
  window.addEventListener("popstate", schedule);
  function openForm(slug, intent, record) {
    if (modal) return;
    modal = document.createElement("dialog");
    modal.setAttribute("aria-label", slug + " editor");
    modal.style.cssText =
      "padding:0;border:0;width:100%;height:100%;max-width:none;max-height:none;background:transparent";
    // Twenty scales the top document on phones. The embedded dialog already
    // uses its own viewport, so keep the frame and its click coordinates 1:1.
    modal.style.zoom = "calc(1 / var(--t-zoom, 1))";
    // The child form owns Escape, dirty-state prompts and in-flight writes.
    modal.addEventListener("cancel", (ev) => ev.preventDefault());
    form = make(slug, "form", record ? { intent, record } : { intent });
    modal.append(form);
    document.body.append(modal);
    modal.showModal();
    form.focus();
  }
  document.addEventListener("ownbook:quick-action", ({detail}) => {
    const {slug, intent} = detail || {};
    const intents = registry[slug]?.actions ? ["new", ...registry[slug].actions] : [];
    if (intents.includes(intent) && !document.querySelector("dialog[open]"))
      openForm(slug, intent);
  });
  function deepLink() {
    if (current() !== sales || modal) return;
    const url = new URL(location.href);
    const q = url.searchParams;
    const kind = q.get("related"),
      uid = q.get("record");
    if (
      ["people", "companies", "opportunities"].includes(kind) &&
      /^[a-f0-9-]{36}$/.test(uid)
    ) {
      openForm(sales, "related");
      form.dataset.kind = kind;
      form.dataset.uid = uid;
      q.delete("related");
      q.delete("record");
    } else if (q.get("create") === "1") {
      openForm(sales, "create");
      q.delete("create");
    } else if (/^\d+$/.test(q.get("entry"))) {
      openForm(sales, "entry", q.get("entry"));
      q.delete("entry");
    } else return;
    history.replaceState(history.state, "", url);
  }
  window.addEventListener("message", (e) => {
    if (e.origin !== origin) return;
    if (
      e.data === "ledger:ready" &&
      form &&
      e.source === form.contentWindow &&
      form.dataset.uid
    ) {
      form.contentWindow.postMessage(
        {
          type: "ledger:related",
          kind: form.dataset.kind,
          uid: form.dataset.uid,
        },
        origin,
      );
      delete form.dataset.uid;
      return;
    }
    if (!e.data?.type) return;
    const { type, intent, record, height, changed, warning } = e.data;
    const frame = [summary, panel].find(
      (f) => f?.isConnected && f.contentWindow === e.source,
    );
    if (
      type === "ledger:finish" &&
      ((form && e.source === form.contentWindow) ||
        (frame && frame === summary && changed))
    ) {
      if (form && e.source === form.contentWindow) {
        modal.close();
        modal.remove();
        modal = form = null;
      }
      if (changed) {
        if (warning) window.alert(warning);
        location.reload();
      }
      return;
    }
    if (!frame || current() !== frame.dataset.section) return;
    const slug = frame.dataset.section;
    if (type === "ledger:scope-ready" && frame === summary) {
      summary.dataset.ready = "true";
      sendReport();
      currencies = new Map(e.data.currencies);
      historyStates = new Map(e.data.history);
      markMovement(slug);
      presentPanel(slug);
      sendScope();
      return;
    }
    if (type === "ledger:size" && Number.isFinite(height)) {
      frame.style.height = Math.min(320, Math.max(36, height)) + "px";
      frame.toggleAttribute("data-expanded", !!e.data.expanded);
      frame.toggleAttribute("data-editing", !!e.data.editing);
      return;
    }
    if (type === "ledger:mounted" && frame === summary) {
      selection();
      deepLink();
      return;
    }
    if (type !== "ledger:document") return;
    const detail = frame === panel;
    if (detail && (!record || record !== panelId())) return;
    if (!detail && slug === "bank-transactions" && ["bank-void","bank-detail"].includes(intent)) {
      if (selected?.slug === slug && selected.single && selected.single === record)
        openForm(slug,intent,record);
      return;
    }
    const allowed =
      !detail && activity.includes(slug)
        ? [presets[slug]]
        : detail
          ? slug === chart
            ? ["account"]
            : ["edit", "copy", "pay", "detail"]
          : slug === chart
            ? ["account"]
            : slug === sales
              ? ["create", "drafts"]
              : slug === "recurring"
                ? ["create"]
                : ["bank-transactions", "reconcile"].includes(slug)
                  ? ["statement"]
                  : registry[slug]?.actions
                    ? ["new", "drafts", ...registry[slug].actions]
                    : [];
    if (!detail && orders.includes(slug) && intent === "import") {
      location.assign("/accounting/import-data");
      return;
    }
    if (allowed.includes(intent))
      openForm(slug, intent, detail ? record : null);
  });
  schedule();
})();
