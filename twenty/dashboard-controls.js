// Keep custom controls out of the upstream React tree wherever possible.
(() => {
  const url = window.ownBookWorkspace.bookOrigin + "/twenty/overview?widget=";
  const names = {
    cash: "Cash flow",
    summary: "Business summary",
    recent: "Recent transactions",
    due: "Upcoming payments",
  };
  const kind = (value) => Object.keys(names).find((key) => value === url + key);
  const registry = window.ownBookWorkspace;
  const destinations = new Set([
    ...Object.values(registry.pages).filter(page => !page.standaloneOnly).map(page => page.slug),
    ...registry.workflows.map(page => page.slug),
    ...Object.keys(registry.importedViews),
    ...Object.keys(registry.worksheets),
  ]);
  // Only accept a registered page from the clicked dashboard widget.
  // Build the URL here so a tab never inherits a widget's sandbox.
  window.addEventListener("message", (event) => {
    if (event.origin !== registry.bookOrigin || event.data?.type !== "ownbook:open-page" ||
        !navigator.userActivation.isActive) return;
    const source = Array.from(document.querySelectorAll("#root iframe")).find(
      frame => frame.contentWindow === event.source && kind(frame.src),
    );
    if (!source) return;
    const { slug, record, create } = event.data;
    if (!destinations.has(slug)) return;
    const target = new URL("/accounting/" + slug, location.origin);
    if (record != null || create) {
      if (slug !== registry.pages.transactions.slug) return;
      if (record != null) {
        if (!Number.isSafeInteger(record) || record <= 0 || create) return;
        target.searchParams.set("entry", String(record));
      } else target.searchParams.set("create", "1");
    }
    window.open(target.href, "_blank", "noopener");
  });
  const style = document.createElement("style");
  style.textContent = `
    .ledger-options,.ledger-switch,.ledger-record {
      background:transparent;color:var(--t-font-color-secondary);border:0;cursor:pointer;
      border-radius:5px;display:inline-flex;align-items:center;flex-shrink:0;
      padding:5px;font:inherit;font-size:13px;gap:6px
    }
    :is(.ledger-options,.ledger-switch,.ledger-record):is(:hover,:focus-visible) {
      background:var(--t-background-transparent-light);color:var(--t-font-color-primary)
    }
    .ledger-options{margin-left:auto;z-index:3;pointer-events:auto}
    [data-dropdown-content][data-book-menu]{min-width:min(245px,calc(100vw - 24px))}
    .ledger-switch{width:100%;min-height:32px;padding:6px 8px;gap:8px}
    .ledger-switch svg:last-child{margin-left:auto}
    .ledger-record {text-decoration:none;border:1px solid var(--t-border-color-strong);
      padding:4px 7px;white-space:nowrap;margin-right:4px}
    [data-ledger-embed]{display:none!important}
    #root.ledger-shell [data-ledger-overlay]{overflow:clip;bottom:auto}
  `;
  document.head.append(style);
  const svg = (path) =>
    '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round">' +
    path +
    "</svg>";
  function control(key) {
    const button = document.createElement("button");
    button.className = "ledger-options";
    button.type = "button";
    button.setAttribute(
      "aria-label",
      (button.title = "Customize " + names[key]),
    );
    button.innerHTML = svg(
      '<path d="M3 7h4m4 0h10M3 17h10m4 0h4"/><circle cx="9" cy="7" r="2.5"/><circle cx="15" cy="17" r="2.5"/>',
    );
    for (const event of ["mousedown", "pointerdown", "touchstart"])
      button.addEventListener(event, (e) => e.stopPropagation());
    button.onclick = (e) => {
      e.stopPropagation();
      document.dispatchEvent(
        new CustomEvent("ledger-settings", { detail: key }),
      );
    };
    return button;
  }
  // Keep one empty drop row. Follow the grid as items move and resize.
  let grid;
  function size() {
    if (!grid) return;
    const overlay = grid.parentElement?.querySelector(
      "[data-selectable-id]",
    )?.parentElement;
    if (
      !overlay ||
      !overlay.firstElementChild?.hasAttribute("data-selectable-id")
    )
      return;
    overlay.dataset.ledgerOverlay = "";
    overlay.style.height = grid.offsetHeight + 63 + "px";
  }
  const resize = new ResizeObserver(size);
  function recordAction() {
    const panel = new URL(location.href).searchParams.get("panel");
    const match = (panel || location.pathname).match(
      /^\/object\/(company|person|opportunity)\/([a-f0-9-]{36})(?:[/?]|$)/,
    );
    const existing = document.querySelector(".ledger-record:not([data-ledger-action])");
    const anchor =
      match &&
      (panel
        ? document.querySelector('button[aria-label="Expand record"]')
        : document.querySelector(
            '[data-testid="page-header-side-panel-button"]',
          ));
    if (!anchor) {
      existing?.remove();
      return;
    }
    const link = existing || document.createElement("a");
    link.className = "ledger-record";
    const kind = {
      company: "companies",
      person: "people",
      opportunity: "opportunities",
    }[match[1]];
    link.href =
      "/accounting/sales-and-expenses?related=" + kind + "&record=" + match[2];
    if (!existing) {
      link.innerHTML =
        svg('<path d="M5 3h14v18l-4-2-3 2-3-2-4 2zM9 8h6M9 12h4"/>') +
        "Accounting";
      link.title = "View transactions and create a document";
    }
    if (link.nextSibling !== anchor) anchor.before(link);
  }
  // Each bound book has its own origin. Keep the label through CRM navigation.
  const labelKey = "ownbook.company";
  let company = sessionStorage.getItem(labelKey);
  document.addEventListener("ledger:company", ({ detail }) => {
    company = detail;
    sessionStorage.setItem(labelKey, company);
    sync();
  });
  function sync() {
    queued = false;
    recordAction();
    const dropdown = document.querySelector(
      '[data-testid="workspace-dropdown"]',
    );
    const label = dropdown?.querySelector(":scope > div[aria-hidden]");
    if (label && company && label.dataset.company !== company) {
      label.dataset.company = company;
      dropdown.title = company;
      dropdown.dataset.initials = company.split(/\s+/u).slice(0, 2)
        .map(word => Array.from(word)[0]).join("").toUpperCase();
      dropdown.closest('[aria-haspopup="menu"]')?.setAttribute("aria-label", company);
    }
    // Preserve Twenty's native workspace menu and add switching as its first action.
    const menu =
      dropdown &&
      document.getElementById(
        dropdown
          .closest('[aria-haspopup="menu"]')
          ?.getAttribute("aria-controls"),
      );
    if (menu && !menu.querySelector(".ledger-switch")) {
      menu.dataset.bookMenu = "";
      const action = document.createElement("button");
      action.className = "ledger-switch";
      action.type = "button";
      action.setAttribute("role", "menuitem");
      action.innerHTML =
        svg('<path d="M3 21h18M5 21V4h10v17M15 9h4v12M9 8h2m-2 4h2m-2 4h2"/>') +
        "Switch or create workspace" +
        svg('<path d="m9 6 6 6-6 6"/>');
      action.onclick = () => {
        dropdown.click();
        document.dispatchEvent(new Event("ledger-workspaces"));
      };
      const header = menu.querySelector('[class*="_header_"]');
      if (header) header.after(action);
      else (menu.firstElementChild || menu).prepend(action);
    }
    if (location.pathname !== "/accounting/overview") {
      if (grid) {
        resize.disconnect();
        grid = null;
      }
      return;
    }
    const next = document.querySelector(
      '.react-grid-layout:has(iframe[src^="' + url + '"])',
    );
    if (grid !== next) {
      resize.disconnect();
      grid = next;
      if (grid) resize.observe(grid);
    }
    if (!grid) return;
    size();
    for (const f of grid.querySelectorAll("iframe")) {
      const key = kind(f.src),
        header = f.closest(".widget")?.querySelector(".widget-card-header");
      if (key && header && !header.querySelector(".ledger-options"))
        header.append(control(key));
    }
    const panel = document.querySelector(
      "#scroll-wrapper-scroll-wrapper-side-panel",
    );
    if (!panel) return;
    const input = [
      ...panel.querySelectorAll("input,textarea,[contenteditable],div"),
    ].find((i) => kind(i.value || i.textContent.trim()));
    const key = input && kind(input.value || input.textContent.trim());
    const old = panel.querySelector("[data-ledger-custom]");
    if (old?.dataset.ledgerCustom === key && key) return;
    old?.remove();
    panel
      .querySelectorAll("[data-ledger-embed]")
      .forEach((el) => delete el.dataset.ledgerEmbed);
    if (!key) return;
    let box = input;
    while (
      box.parentElement &&
      box.parentElement !== panel &&
      !box.textContent.includes("URL to Embed")
    )
      box = box.parentElement;
    if (box.querySelectorAll("input,textarea").length > 1) box = input;
    box.dataset.ledgerEmbed = "";
    const frame = document.createElement("iframe");
    frame.dataset.ledgerCustom = key;
    frame.title = "Customize " + names[key];
    frame.src = url + "customize&focus=" + key;
    frame.style.cssText =
      "display:block;width:100%;height:min(70vh,540px);border:none";
    box.before(frame);
  }
  window.addEventListener("message", (e) => {
    if (e.origin !== window.ownBookWorkspace.bookOrigin || e.data !== "ledger:close")
      return;
    const f = document.querySelector("[data-ledger-custom]");
    if (f && e.source === f.contentWindow) {
      const close = document.querySelector(
        '[data-testid="side-panel-close-button"],[aria-label="Close side panel"]',
      );
      if (close) close.click();
      else {
        const button = control(f.dataset.ledgerCustom);
        button.append("Customize " + names[f.dataset.ledgerCustom]);
        f.replaceWith(button);
      }
    }
  });
  let queued = false;
  new MutationObserver(() => {
    if (!queued) {
      queued = true;
      requestAnimationFrame(sync);
    }
  }).observe(document, {
    childList: true,
    subtree: true,
    attributes: true,
    attributeFilter: ["src", "aria-expanded"],
  });
})();
