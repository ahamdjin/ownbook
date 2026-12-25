// Enhance only the native admin provider editor. Never transport credentials.
(() => {
  const style = document.createElement("style");
  style.textContent = `
    #ledger-provider-help {font:13px/1.5 Inter,sans-serif;color:var(--t-font-color-secondary);margin:12px 0;padding:12px;border-radius:8px;border:1px solid var(--t-border-color-medium)}
  `;
  document.head.append(style);
  function update() {
    if (!location.pathname.startsWith("/settings/")) return;
    if (
      /^\/settings\/admin-panel\/config-variables\/(OPENAI|ANTHROPIC|GOOGLE|MISTRAL|XAI)_API_KEY$/.test(
        location.pathname,
      )
    ) {
      const input = document.querySelector(
        '[data-page-surface="main"] input[placeholder="Enter a new secret value"]:enabled:not([type="password"])',
      );
      if (input) {
        input.type = "password";
        input.autocomplete = "new-password";
      }
    }
    // The native provider form owns validation, permissions, storage and save.
    const isRouter =
      location.pathname === "/settings/admin-panel/ai/new-provider" &&
      new URLSearchParams(location.search).get("provider") === "openrouter";
    if (isRouter) guideRouter();
    else document.getElementById("ledger-provider-help")?.remove();
  }
  function guideRouter() {
    const main = document.querySelector('[data-page-surface="main"]');
    const selector = Array.from(
      main?.querySelectorAll("[role=button][aria-haspopup=dialog]") || [],
    ).find((e) => /\(\d[\d,]* models?\)/i.test(e.textContent));
    if (!selector) return;
    let help = document.getElementById("ledger-provider-help");
    if (!help) {
      help = document.createElement("div");
      help.id = "ledger-provider-help";
      help.textContent =
        "OpenRouter · Choose Openrouter from the provider list, enter your key and confirm the base URL is https://openrouter.ai/api/v1 before saving.";
      selector.parentElement.before(help);
    }
    const selected = /^openrouter \(/i.test(selector.textContent.trim());
    const endpoint = main.querySelector(
      'input[placeholder="https://api.example.com/v1"]',
    );
    if (!endpoint) return;
    const url = "https://openrouter.ai/api/v1";
    if (selected) {
      if (endpoint.value || endpoint.dataset.routerPreset) return;
      endpoint.dataset.routerPreset = "true";
    } else {
      if (!endpoint.dataset.routerPreset) return;
      delete endpoint.dataset.routerPreset;
      if (endpoint.value !== url) return;
    }
    Object.getOwnPropertyDescriptor(
      HTMLInputElement.prototype,
      "value",
    ).set.call(endpoint, selected ? url : "");
    endpoint.dispatchEvent(new Event("input", { bubbles: true }));
  }
  new MutationObserver(update).observe(document, {
    childList: true,
    subtree: true,
    attributeFilter: ["placeholder", "disabled"],
  });
  for (const key of ["pushState", "replaceState"]) {
    const original = history[key].bind(history);
    history[key] = (...args) => {
      const result = original(...args);
      queueMicrotask(update);
      return result;
    };
  }
  window.addEventListener("popstate", update);
  update();
})();
