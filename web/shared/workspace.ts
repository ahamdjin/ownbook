import workspace from "../../twenty/workspace.json";
import { embedded, host, listenHost, params, sendHost, surface } from "../host";

type WorkspaceTarget = { id?: string; warning?: string };

// A tab keeps its book through navigation and reloads. The shared preference
// only seeds new tabs. Embedded workspaces with a host binding bypass both.
const tabBook = "ownbook.activeBook";
export function preferredBook() {
  return sessionStorage.getItem(tabBook) || localStorage.getItem("company");
}

export function rememberBook(id: string, switched: boolean, books: { id: string }[]) {
  sessionStorage.setItem(tabBook, id);
  const recent = localStorage.getItem("company");
  if (switched || !books.some(book => book.id === recent))
    localStorage.setItem("company", id);
}

// All picker frames share the book service origin. Send only an invalidation,
// never a selected book ID. Other tabs keep their own active workspace.
const directoryChange = "ownbook-workspaces-updated";
function broadcast(key: string) {
  try {
    localStorage.setItem(key, crypto.randomUUID());
  } catch {
    // A completed save must still succeed when storage is disabled.
  }
}

export const notifyWorkspaceChange = () => broadcast(directoryChange);

// Widgets from different companies share the same service origin. Reloading
// a book resets report periods and reconciliation selections, so scope saves.
const updateKey = (id: string) => "ownbook-book-updated:" + id;
export const notifyBookUpdate = (id: string) => broadcast(updateKey(id));

export function watchBookUpdates(id: string, pinned: boolean, refresh: () => void) {
  const key = updateKey(id);
  const onStorage = (event: StorageEvent) => {
    if (event.key === key ||
        (!pinned && event.key === tabBook && event.storageArea === sessionStorage)) refresh();
  };
  window.addEventListener("storage", onStorage);
  return () => window.removeEventListener("storage", onStorage);
}

export function watchWorkspaceDirectory(refresh: () => void) {
  const onStorage = (event: StorageEvent) => {
    if (event.key === directoryChange) refresh();
  };
  window.addEventListener("storage", onStorage);
  window.addEventListener("focus", refresh);
  return () => {
    window.removeEventListener("storage", onStorage);
    window.removeEventListener("focus", refresh);
  };
}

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
    notifyWorkspaceChange();
  }
  progress("Opening workspace…");
  return workspace;
}

// Opening is a separate operation. It cannot submit a creation or import payload.
export async function openBoundWorkspace(
  id: string,
  handoff: { workspaceTab?: string },
  api: (path: string, payload: Record<string, unknown>) => Promise<{ ticket?: string }>,
  progress?: (message: string) => void,
) {
  const started = Date.now();
  const timer = setInterval(() => {
    const seconds = Math.floor((Date.now() - started) / 1000);
    progress?.(`Opening workspace… ${seconds}s elapsed. Starting local services can take a minute or more. Keep this tab open.`);
  }, 10000);
  try {
    const { ticket } = await api("/" + id + "/open", handoff);
    if (typeof ticket !== "string" || !/^[a-f0-9]{64}$/.test(ticket))
      throw Error("Could not open the workspace. Please try again.");
    // postMessage queues navigation. Keep the form disabled until the old
    // frame actually leaves so a slow redirect cannot submit a second open.
    await new Promise<void>((resolve, reject) => {
      const left = () => {
        clearTimeout(timeout);
        resolve();
      };
      const timeout = setTimeout(() => {
        window.removeEventListener("pagehide", left);
        reject(new Error("The workspace did not open. Select it again to retry."));
      }, 45000);
      window.addEventListener("pagehide", left, { once: true });
      sendHost({ type: "ledger:switch", ticket });
    });
  } finally {
    clearInterval(timer);
  }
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
