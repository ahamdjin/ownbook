// The browser gets stable paths. Twenty's React Router reads its original
// workspace targets from history.state.masked on initial load and Back/Forward.
(() => {
  // Capture the one-time arrival before routing rewrites the public URL.
  const arrival = /^#ownbook-arrival=([a-f0-9]{32})$/.exec(location.hash)?.[1];
  if (arrival) history.replaceState(history.state, "", location.pathname + location.search);
  if (location.pathname.replace(/\/$/, "") === "/settings/accounting") {
    const {masked, ...state} = history.state || {};
    history.replaceState(state, "", "/settings/custom-fields" + location.search);
  }
  // Keep bookmarks made before the Transactions object rename.
  if (window.ledgerLists?.invoices?.[0] === "/objects/transactions" &&
      /^\/objects?\/ledgerEntr(?:y|ies)(?:\/|$)/.test(location.pathname)) {
    const path = location.pathname.replace("/objects/ledgerEntries", "/objects/transactions")
      .replace("/object/ledgerEntry", "/object/transaction");
    history.replaceState(history.state, "", path + location.search + location.hash);
  }
  const registry = window.ownBookWorkspace;
  const pages = Object.fromEntries(
    Object.values(registry.pages).filter(p => p.fallback).map(p => [p.slug, p.fallback]),
  );
  pages["legacy-overview"] = registry.legacyOverview;
  const views = {
    "chart-of-accounts/saved-view": [
      "/objects/ledgerAccounts",
      "ffe4bd11-ae72-4c53-84a6-ef9870ff001d",
    ],
    "invoices/saved-view": [
      window.ledgerLists?.invoices?.[0] || "/objects/transactions",
      "2e98c332-1166-45a6-ae1e-ff3969d61a8e",
    ],
    "bills/saved-view": [
      window.ledgerLists?.invoices?.[0] || "/objects/transactions",
      "9352af69-3175-45d0-85a0-ed0af0889fe7",
    ],
    transactions: [
      window.ledgerLists?.invoices?.[0] || "/objects/transactions",
      "3258f360-f8d3-4fa3-9c10-daac7069c968",
    ],
  };
  if (window.ledgerRoutes) {
    Object.assign(pages, window.ledgerRoutes.pages);
    for (const [name, id] of Object.entries(window.ledgerRoutes.views))
      views[name][1] = id;
  }
  Object.assign(pages, window.ledgerExtraPages || {});
  // Twenty owns the list, including filters, saved views, sorts and columns.
  // Preserve old workflow pages as aliases for their native views.
  const lists = window.ledgerLists || {};
  for (const slug of Object.keys(lists)) {
    if (pages[slug]) pages[slug + "/manage"] = pages[slug];
    delete pages[slug];
  }
  const routes = [
    ...Object.entries(lists).map(([slug, [path, view]]) => ({slug, path, view})),
    ...Object.entries(pages).map(([slug, path]) => ({ slug, path })),
    ...Object.entries(views).map(([slug, [path, view]]) => ({
      slug,
      path,
      view,
    })),
  ];

  function translate(href) {
    const url = new URL(href, location.href);
    if (url.origin !== location.origin) return;
    let pathname = url.pathname.endsWith("/")
      ? url.pathname.slice(0, -1)
      : url.pathname;
    for(const slug of Object.keys(lists)) {
      if(pathname === "/accounting/"+slug+"/manage" || pathname === pages[slug+"/manage"])
        pathname = "/accounting/"+slug;
    }
    const target = routes.find(
      ({ slug, path, view }) =>
        pathname === "/accounting/" + slug ||
        (pathname === "/accounting/manage-accounts" &&
          slug === "chart-of-accounts") ||
        (path === pathname &&
          (!view || url.searchParams.get("viewId") === view)),
    );
    if (!target) return;
    const { slug, path, view } = target;
    if (view) url.searchParams.delete("viewId");
    const canonical = view && Object.keys(lists).find(key => lists[key][1] === view);
    const visible = "/accounting/" + (canonical || slug) + url.search + url.hash;
    if (view) url.searchParams.set("viewId", view);
    return {
      visible,
      masked: { pathname: path, search: url.search, hash: url.hash },
    };
  }

  const replace = history.replaceState.bind(history);
  for (const name of ["replaceState", "pushState"]) {
    const original = history[name].bind(history);
    history[name] = function (state, title, href) {
      const result = href != null && translate(href);
      if (!result) return original(state, title, href);
      // The drawer and view router can both navigate to the same list.
      // Coalesce only identical destinations without additional route state.
      // Keep the newest router key but the current physical history index.
      const previous = history.state;
      if (name === "pushState" && state?.usr == null && previous?.usr == null &&
          previous?.masked?.pathname === result.masked.pathname &&
          previous.masked.search === result.masked.search &&
          result.visible === location.pathname + location.search + location.hash) {
        return replace({ ...state, idx: previous.idx, masked: result.masked }, title, result.visible);
      }
      return original(
        { ...state, masked: result.masked },
        title,
        result.visible,
      );
    };
  }
  if (translate(location.href))
    history.replaceState(history.state, "", location.href);

  // Preserve React's own link handlers while also giving Copy Link and
  // Open in New Tab the public address. Only inspect accounting candidates.
  const selector =
    'a[href^="/page/"],a[href^="/object/dashboard/"],a[href^="/objects/ledger"],a[href^="/objects/transactions"]';
  function updateLink(link) {
    const result = translate(link.href);
    if (result) {
      link.setAttribute("href", result.visible);
      if (link.classList.contains("navigation-drawer-item"))
        document.dispatchEvent(new Event("ledger:drawer"));
    }
  }
  const ledger = window.ownBookWorkspace.bookOrigin;
  // One lifetime per host tab, even on native pages with no accounting frame.
  // Background tabs keep the socket without relying on throttled timers.
  let workspaceTab;
  if (location.origin !== registry.defaultHost) {
    let connection, retry;
    function connect() {
      const registration = new URL("/workspace-tab", ledger);
      registration.protocol = "ws:";
      if (arrival) registration.searchParams.set("arrival", arrival);
      const socket = new WebSocket(registration);
      connection = socket;
      socket.onmessage = ({data}) => {
        if (socket === connection) workspaceTab = data;
      };
      socket.onclose = () => {
        if (socket !== connection) return;
        workspaceTab = undefined;
        retry = setTimeout(connect, 1500);
      };
    }
    window.addEventListener("pagehide", () => {
      clearTimeout(retry);
      workspaceTab = undefined;
      const old = connection;
      connection = undefined;
      old?.close();
    });
    window.addEventListener("pageshow", e => {
      if (e.persisted) connect();
    });
    connect();
  }
  // Keep large ZIPs streaming directly to the browser. Only local document
  // and import pages need native downloads. Preserve every other sandbox flag.
  const downloadPages = new Set(
    ["migration", "migration?section=contacts", "invoices", "bills", "transactions", "transactions?view=estimates-and-orders", "transactions?view=products-and-services", "transactions?view=inventory-counts"].map(
      (page) => ledger + "/twenty/" + page,
    ),
  );
  const managed = new WeakSet();
  function updateDownloads(frame) {
    if (!frame.isConnected) return;
    const enabled =
      frame.hasAttribute("sandbox") &&
      !frame.hasAttribute("srcdoc") &&
      downloadPages.has(frame.src) &&
      frame.closest("#root");
    if (enabled && !frame.sandbox.contains("allow-downloads")) {
      managed.add(frame);
      frame.sandbox.add("allow-downloads");
    } else if (!enabled && managed.delete(frame)) {
      frame.sandbox.remove("allow-downloads");
    } else return;
    // Chromium snapshots sandbox flags as navigation starts. Restart the
    // pending load once, including when Twenty reuses a previously managed
    // frame for another page. Reassigning just the same URL has no effect.
    const url = frame.getAttribute("src");
    if (url && !frame.hasAttribute("srcdoc") && /^https?:/.test(frame.src)) {
      frame.src = "about:blank";
      frame.src = url;
    }
  }
  function updateTree(node) {
    if (node.nodeType !== Node.ELEMENT_NODE) return;
    if (node instanceof HTMLIFrameElement) updateDownloads(node);
    else if (node.childElementCount)
      node.querySelectorAll("iframe[sandbox]").forEach(updateDownloads);
    if (node.matches(selector)) updateLink(node);
    if (node.childElementCount)
      node.querySelectorAll(selector).forEach(updateLink);
  }
  new MutationObserver((records) => {
    for (const record of records) {
      if (record.type === "attributes") {
        if (record.target instanceof HTMLIFrameElement)
          updateDownloads(record.target);
        else if (record.target.matches(selector)) updateLink(record.target);
      } else record.addedNodes.forEach(updateTree);
    }
  }).observe(document, {
    subtree: true,
    childList: true,
    attributes: true,
    attributeFilter: ["href", "src", "sandbox", "srcdoc"],
  });
  if (document.documentElement) updateTree(document.documentElement);
  // The summary tile is short. Host the editor above the grid so it stays usable
  // after the user resizes or repositions any of the four native widgets.
  let editor;
  document.addEventListener("ledger-workspaces", () => showPanel("workspaces"));
  document.addEventListener("ledger-settings", (e) =>
    showPanel("customize", e.detail),
  );
  window.addEventListener("message", (e) => {
    if (
      e.origin !== ledger ||
      !Array.from(document.querySelectorAll("iframe")).some(
        (f) =>
          f.src.startsWith(ledger + "/twenty/") && f.contentWindow === e.source,
      )
    )
      return;
    if (e.data === "ledger:workspace-ready" &&
        editor?.firstChild?.contentWindow === e.source) {
      // The child owns Back, Close and pending writes. Until it mounts,
      // leave the native Escape fallback available for a failed frame load.
      const frame = editor.firstChild;
      editor.oncancel = event => {
        event.preventDefault();
        frame.contentWindow.postMessage("ledger:workspace-dismiss", ledger);
      };
      return;
    }
    if (e.data === "ledger:workspace-tab") {
      e.source.postMessage({type: "ledger:workspace-tab", workspaceTab}, ledger);
      return;
    }
    if (e.data?.type === "ledger:spreadsheet") {
      const list = e.data.list;
      if (list !== "people" && list !== "companies") return;
      const importer = document.querySelectorAll('iframe[src^="' + ledger + '/twenty/migration"]');
      if (!Array.from(importer).some(frame => frame.contentWindow === e.source)) return;
      sessionStorage.setItem("ownbook.openImport", JSON.stringify({list, at: Date.now()}));
      location.assign("/objects/" + list);
      return;
    }
    if (e.data?.type === "ledger:setup") {
      document.dispatchEvent(new CustomEvent("ownbook:step", { detail: e.data.step }));
      return;
    }
    if (e.data?.type === "ledger:company") {
      if (typeof e.data.company === "string" && e.data.company.trim())
        document.dispatchEvent(new CustomEvent("ledger:company", { detail: e.data.company.trim() }));
      return;
    }
    // The sandbox cannot navigate the top window. Map known intents to
    // local settings destinations without accepting arbitrary URLs.
    if (e.data?.type === "ledger:settings") {
      if (e.data.page === "import-data") location.assign("/settings/import-data");
      if (e.data.page === "invoicing/branding")
        location.assign("/settings/invoicing/branding");
      if (e.data.page === "custom-fields" &&
          typeof e.data.kind === "string" && Object.hasOwn(registry.fieldScopes, e.data.kind))
        location.assign("/settings/custom-fields?kind=" + encodeURIComponent(e.data.kind));
      return;
    }
    if (e.data === "ledger:workspaces") return showPanel("workspaces");
    if (
      e.data?.type === "ledger:switch" &&
      /^[a-f0-9]{64}$/.test(e.data.ticket)
    )
      location.assign(ledger + "/open/" + e.data.ticket);
  });
  window.addEventListener("message", (event) => {
    if (event.origin !== ledger) return;
    if (
      event.data === "ledger:close" &&
      editor &&
      event.source === editor.firstChild.contentWindow
    ) {
      editor.close();
      return;
    }
    if (
      editor ||
      event.data !== "ledger:customize" ||
      !Array.from(document.querySelectorAll("iframe")).some(
        (frame) =>
          frame.contentWindow === event.source &&
          frame.src === ledger + "/twenty/overview?widget=summary",
      )
    )
      return;
    showPanel("customize");
  });
  function showPanel(mode, focus) {
    if (editor) return;
    const business = mode === "workspaces";
    const title = business ? "Workspaces" : "Customize business overview";
    editor = document.createElement("dialog");
    editor.setAttribute("aria-label", title);
    editor.style.cssText =
      "width:min(540px,94vw);height:min(640px,90vh);padding:0;border:1px solid var(--t-border-color-medium,#7776);border-radius:12px;background:var(--t-background-primary);box-shadow:0 16px 80px #0004;margin:auto";
    const frame = document.createElement("iframe");
    frame.title = title;
    if (business || focus)
      editor.style.height = business
        ? "min(480px,90vh)"
        : focus === "summary"
          ? "min(535px,90vh)"
          : "min(325px,90vh)";
    frame.src =
      ledger +
      "/twenty/overview?widget=" +
      mode +
      (focus ? "&focus=" + encodeURIComponent(focus) : "");
    frame.style.cssText = "width:100%;height:100%;border:0;display:block";
    editor.append(frame);
    editor.onclose = () => {
      editor.remove();
      editor = null;
    };
    document.body.append(editor);
    editor.showModal();
  }
})();
