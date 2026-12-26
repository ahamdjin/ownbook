// Scope this presentation to our accounting URLs. Twenty owns the workspace
// theme, router, sidebar links and dashboard grid, including edit mode.
(() => {
  const style = document.createElement("style");
  style.textContent = `
  .ownbook-search-row {
    display:grid; grid-template-columns:minmax(0,1fr) 27px;
    gap:var(--t-spacing-1); width:100%; align-items:center;
  }
  .ownbook-search-row > :first-child {min-width:0}
  #root .ownbook-search-row button.ownbook-plus {
    width:27px; height:27px; border-radius:var(--t-border-radius-sm);
    background:color-mix(in srgb, var(--ownbook-coral) 14%, transparent);
    color:var(--ownbook-burnt);
  }
  html.dark #root .ownbook-search-row button.ownbook-plus {
    color:color-mix(in srgb, var(--ownbook-coral) 75%, white);
  }
  html #root .ownbook-search-row button.ownbook-plus:is(:hover,[aria-expanded=true]) {
    background:color-mix(in srgb, var(--ownbook-coral) 24%, transparent);
  }
  .ownbook-search-help {
    padding:var(--t-spacing-4); color:var(--t-font-color-secondary);
    line-height:1.5; font-size:var(--t-font-size-sm);
  }
  /* Keep legacy bookmarks working without a second import destination. */
  #root #scroll-wrapper-scroll-wrapper-navigation-drawer a.navigation-drawer-item[href="/accounting/import-data"] {
    display:none;
  }
  /* Native view labels append the object name, even when it repeats the title. */
  a.navigation-drawer-item[href^="/accounting/"] .navigation-drawer-item-label span + span {
    display:none
  }
  /* Keep the existing disclosure buttons and align their arrows across CRM and books. */
  #root button.navigation-drawer-item[aria-expanded] .navigation-drawer-item-label {
    flex: 1;
    min-width: 0;
  }
  #root button.navigation-drawer-item[aria-expanded] .navigation-drawer-item-label > span:has(.tabler-icon-chevron-right) {
    margin-inline-start: auto;
    padding-inline: var(--t-spacing-1);
  }
  #root button.navigation-drawer-item[aria-expanded=true] .navigation-drawer-item-label {
    color: var(--t-font-color-primary);
    font-weight: 500;
  }
  /* A saved view carries an object icon plus a smaller view badge. Use the
     existing view glyph at normal size while preserving native folder guides. */
  #root a.navigation-drawer-item[href^="/accounting/"] svg.tabler-icon:has(+ div > svg.tabler-icon[width="12px"]) {
    display: none;
  }
  #root a.navigation-drawer-item[href^="/accounting/"] svg.tabler-icon + div:has(> svg.tabler-icon[width="12px"]) {
    position: static;
    display: flex;
    width: 16px;
    height: 16px;
    background: transparent;
    border: none;
  }
  #root a.navigation-drawer-item[href^="/accounting/"] svg.tabler-icon + div > svg.tabler-icon[width="12px"] {
    width: 16px;
    height: 16px;
    stroke: var(--t-font-color-secondary);
  }
  /* Several native views share one object. Highlight only this route. */
  #root.ledger-shell a.navigation-drawer-item:is([href^="/accounting/"],[href^="/objects/dashboards"]):not([data-book-active]):not(:hover):not(:focus-visible) {
    background:transparent
  }
  #root.ledger-shell .navigation-drawer-item[data-book-active] {
    background:var(--t-background-transparent-light);
    font-weight: 500;
    color:var(--t-font-color-primary)
  }
  #root.ledger-shell a.navigation-drawer-item[data-book-active] svg.tabler-icon + div > svg.tabler-icon {
    stroke: var(--t-color-blue10)
  }
`;
  document.head.append(style);
  const origin = window.ownBookWorkspace.bookOrigin;
  // All local screens, including settings and temporary dialogs, inherit
  // the active Twenty theme. Never change the host's preference on navigation.
  const frames = () => document.querySelectorAll('iframe[src^="' + origin + '/twenty/"]');
  const pushTheme = (frame) => frame.contentWindow?.postMessage({
    ledgerTheme: document.documentElement.classList.contains("dark") ? "dark" : "light",
  }, origin);
  new MutationObserver(() => frames().forEach(pushTheme)).observe(
    document.documentElement, {attributes: true, attributeFilter: ["class"]},
  );
  function sync() {
    const root = document.getElementById("root");
    if (!root) return;
    bindDrawer();
    // The activation loader shares its image URL with actual integrations.
    // Limit the brand substitution to Twenty's two activation routes.
    root.toggleAttribute("data-ownbook-activation", /^\/(verify|workspace-activation)\/?$/.test(location.pathname));
    const accounting = location.pathname.startsWith("/accounting/");
    root.classList.toggle("ledger-shell", accounting);
    if (!accounting) return;
    const path = location.pathname.replace(/\/manage$/, "");
    for (const link of root.querySelectorAll(
      'a.navigation-drawer-item:is([href^="/accounting/"],[href^="/objects/dashboards"])',
    )) {
      const active = link.pathname === path;
      link.toggleAttribute("data-book-active", active);
      if (active && link.getAttribute("aria-current") !== "page")
        link.setAttribute("aria-current", "page");
      else if (!active && link.hasAttribute("aria-current"))
        link.removeAttribute("aria-current");
    }
  }
  // Folders mount their child links on demand. Watch the drawer only, so
  // large tables and dashboard updates never cause another navigation pass.
  let drawer;
  const observeDrawer = new MutationObserver(sync);
  function bindDrawer() {
    const next = document.getElementById("scroll-wrapper-scroll-wrapper-navigation-drawer");
    if (drawer === next) return;
    observeDrawer.disconnect();
    drawer = next;
    if (drawer) observeDrawer.observe(drawer, {
      subtree: true, childList: true, attributes: true, attributeFilter: ["href","aria-current"],
    });
  }
  for (const method of ["replaceState", "pushState"]) {
    const original = history[method].bind(history);
    history[method] = function (...args) {
      const result = original(...args);
      queueMicrotask(sync);
      return result;
    };
  }
  window.addEventListener("popstate", sync);
  document.addEventListener("DOMContentLoaded", sync);
  if (document.readyState !== "loading") sync();
  document.addEventListener("ledger:drawer", () => {
    if (!drawer?.isConnected) sync();
  });
  window.addEventListener("message", (e) => {
    if (e.origin !== origin) return;
    if (e.data === "ledger:theme") {
      const frame = Array.from(frames()).find((f) => f.contentWindow === e.source);
      if (frame) pushTheme(frame);
      return;
    }
    // Twenty's iframe cannot initiate a download. The host accepts only CSV
    // text from the active local ledger after a user click, never a URL.
    if (e.data?.type === "ledger:csv") {
      const names = ["invoices", "bills", "transactions", "register", "ledger-detail"];
      if (
        !navigator.userActivation.isActive ||
        !location.pathname.startsWith("/accounting/") ||
        !names.includes(e.data.name) ||
        typeof e.data.csv !== "string" ||
        !Array.from(
          document.querySelectorAll(
            '#root iframe[src^="' + origin + '/twenty/"]',
          ),
        ).some((f) => f.contentWindow === e.source)
      )
        return;
      const url = URL.createObjectURL(
        new Blob([e.data.csv], { type: "text/csv;charset=utf-8" }),
      );
      const link = document.createElement("a");
      link.href = url;
      link.download = e.data.name + ".csv";
      link.click();
      setTimeout(() => URL.revokeObjectURL(url), 30_000);
      return;
    }
    if (e.data !== "ledger:ready") return;
    sync();
  });
})();

// The router can set the tab title again after hydration and on navigation.
;(() => {
  const syncTitle = () => {
    const title = document.title;
    const name = window.ownBookPageName?.();
    const branded = name ? name + " · OwnBook" : title.replace(/(^| [·|–-] )(Twenty|LedgerArchive)$/, "$1OwnBook");
    if (title !== branded) document.title = branded;
  };
  new MutationObserver(syncTitle).observe(document.head, {childList:true, subtree:true, characterData:true});
  syncTitle();
})();
