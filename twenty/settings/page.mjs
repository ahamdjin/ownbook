// Use the host's React instance and SettingsPageLayout. The book service checks
// the referring workspace and owns the editors, revision checks and storage.
export function makeSettingsPage(React, Layout) {
  const ledger = window.ownBookWorkspace.bookOrigin;
  const theme = () =>
    document.documentElement.classList.contains("dark") ? "dark" : "light";
  return function SettingsPage({ page }) {
    const query = new URLSearchParams({ page: page.path, theme: theme() });
    const search = new URLSearchParams(location.search);
    const kind = search.get("kind");
    const contacts = search.get("section") === "contacts";
    if (page.path === "custom-fields" && kind) query.set("kind", kind);
    return React.createElement(
      Layout,
      {
        title: page.label,
        links: [
          { children: "Settings" },
          ...(page.section ? [{ children: page.section }] : []),
          { children: page.label },
        ],
      },
      React.createElement("iframe", {
        id: "ledger-settings-frame",
        title: page.label,
        style: {
          width: "100%",
          height: "100%",
          flex: "1 1 auto",
          minHeight: 0,
          border: 0,
        },
        sandbox:
          "allow-scripts allow-same-origin allow-forms allow-popups allow-popups-to-escape-sandbox allow-top-navigation-by-user-activation",
        src: page.path === "import-data"
          ? ledger + "/twenty/migration" + (contacts ? "?section=contacts" : "")
          : ledger + "/twenty/settings?" + query,
      }),
    );
  };
}
