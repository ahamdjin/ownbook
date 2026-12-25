import workspace from "../../twenty/workspace.json";
import { embedded, host, listenHost, params, sendHost, surface } from "../host";

type WorkspaceTarget = { id?: string; warning?: string };

// A different tab can finish an import while this screen is still open.
// Only refresh the picker. Reloading the book also resets reports and selections.
export async function refreshWorkspaceDirectory<T extends { books: { id: string }[] }>(
  activeId: string,
  read: () => Promise<T>,
  current: () => boolean,
  publish: (directory: T) => void,
  fail: (message: string) => void,
) {
  try {
    const directory = await read();
    if (!current()) return;
    if (!directory.books?.some(book => book.id === activeId))
      throw Error("The current workspace is unavailable. Reload before switching.");
    publish(directory);
  } catch (error) {
    if (current()) fail(error instanceof Error ? error.message : "Could not refresh workspaces.");
  }
}

export async function prepareWorkspace(
  request: Record<string, unknown> & WorkspaceTarget,
  api: (path: string, payload: Record<string, unknown>) => Promise<WorkspaceTarget>,
  progress: (message: string) => void,
) {
  let workspace: WorkspaceTarget = request;
  if (request.op === "create") {
    progress("Creating your workspace and book. This can take a few minutes. Keep this tab open.");
    workspace = await api("", request);
  }
  progress("Opening workspace…");
  return workspace;
}

export const pages = (Object.keys(workspace.pages) as (keyof typeof workspace.pages)[]).map(frame => ({
  section: undefined as string | undefined,
  standaloneOnly: false,
  ...workspace.pages[frame],
  frame,
}));
export const documentPages = pages.filter(p => "actions" in p);
export const documentKindFor = (label: string) =>
  documentPages.find(page => page.label === label)?.kind;

export function customFieldKind(label: string) {
  const page = pages.find(p => p.label === label);
  if (!page) return undefined;
  if ("fieldKind" in page) return page.fieldKind;
  if ("kind" in page) return page.kind;
}

export function documentActions(kind: string): readonly string[] {
  return documentPages.find(page => page.kind === kind)?.actions ?? [];
}

export const initialPage = embedded
  ? pages.find(p => p.frame === location.pathname.split("/")[2])?.label ?? "Overview"
  : "Overview";
export const widget =
  initialPage === "Overview" && embedded
    ? params.get("widget")
    : null;

// Every accounting tab, including workflows and worksheets, has one public route.
const destinations = new Map<string, string>();
for (const page of pages) {
  if (page.standaloneOnly) continue;
  destinations.set(page.label, page.slug);
  if ("title" in page) destinations.set(page.title, page.slug);
}
for (const page of workspace.workflows) destinations.set(page.title, page.slug);
for (const [slug, page] of Object.entries({ ...workspace.importedViews, ...workspace.worksheets }))
  destinations.set(page.title, slug);

export function workspaceUrl(screen: string, record?: number) {
  const { migration, settings, transactions } = workspace.pages;
  if (screen === migration.label) return new URL("/settings/" + migration.slug, host);
  if (screen === settings.label) return new URL("/settings/general", host);
  const slug = record != null || screen === "Create"
    ? transactions.slug : destinations.get(screen);
  if (!slug) throw Error("Unknown accounting destination: " + screen);
  const url = new URL("/accounting/" + slug, host);
  if (record != null) url.searchParams.set("entry", String(record));
  else if (screen === "Create") url.searchParams.set("create", "1");
  return url;
}

export function launch(screen: string, record?: number) {
  const url = workspaceUrl(screen, record);
  // Opening a tab directly from a dashboard iframe carries its download
  // restrictions into every subsequent page, including reports and imports.
  if (widget && window.parent !== window && url.pathname.startsWith("/accounting/")) {
    sendHost({
      type: "ownbook:open-page",
      slug: url.pathname.slice("/accounting/".length),
      record,
      create: screen === "Create" && record == null,
    });
    return;
  }
  window.open(url.href, "_blank", "noopener");
}

// Initialize once at the frame entry point, before React paints.
export function initializeWorkspace() {
  const rootElement = document.documentElement;
  rootElement.classList.add(
    initialPage === "Settings" ? "ledger-preferences" : "books",
  );
  function applyTheme(dark: boolean) {
    rootElement.classList.toggle("dark", dark);
    rootElement.classList.toggle("light", !dark);
  }
  const requestedTheme = params.get("theme");
  applyTheme(
    requestedTheme
      ? requestedTheme === "dark"
      : embedded && matchMedia("(prefers-color-scheme: dark)").matches,
  );
  if (embedded && window.parent !== window) {
    listenHost((event) => {
      const theme = event.data?.ledgerTheme;
      if (theme === "dark" || theme === "light") applyTheme(theme === "dark");
    });
    sendHost("ledger:theme");
  }
  if (embedded) document.documentElement.classList.add("twenty");
  if (widget)
    document.documentElement.classList.add("widget", "widget-" + widget);
  if (surface) rootElement.classList.add("document-embed");
}
