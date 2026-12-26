import workspace from "../twenty/workspace.json";

// The service checks the referring workspace against its registry on navigation.
export const embedded = location.pathname.startsWith("/twenty/");
export const host = embedded && document.referrer
  ? new URL(document.referrer).origin
  : workspace.defaultHost;
export const localService = location.origin === workspace.bookOrigin;

export const params = new URLSearchParams(location.search);
export const surface = window.parent !== window && embedded &&
  ["form", "panel", "summary"].includes(params.get("surface"))
    ? params.get("surface") : null;
export const intent = params.get("intent");
export const targetRecord = params.get("record");

export function sendHost(message: string | { type: string; [key: string]: unknown }) {
  window.parent.postMessage(message, host);
}
export function listenHost(handler: (event: MessageEvent) => void) {
  const receive = (event: MessageEvent) => {
    if (event.source === window.parent && event.origin === host) handler(event);
  };
  window.addEventListener("message", receive);
  return () => window.removeEventListener("message", receive);
}

export const finish = (changed = false, warning = "") =>
  sendHost({ type: "ledger:finish", changed, warning });
export const launch = (intent: string, record?: string) =>
  sendHost({ type: "ledger:document", intent, record });
export const settings = (page: string, kind?: string) =>
  sendHost({ type: "ledger:settings", page, kind });

// A secondary switch may release only the tab that initiated it.
export async function workspaceHandoff(destination?: string): Promise<{workspaceTab?: string}> {
  // The primary server stays running. Returning there never pauses another
  // server, even if this tab's registration socket is still reconnecting.
  if (!embedded || host === workspace.defaultHost ||
      destination === workspace.defaultHost || destination === host) return {};
  // The host replies immediately, even while its registration socket is
  // reconnecting. Retry only the ID lookup, never a create or switch request.
  const requestTab = () => sendHost("ledger:workspace-tab");
  return new Promise<{workspaceTab: string}>((resolve, reject) => {
    const retry = setInterval(requestTab, 200);
    function cleanup() {
      clearInterval(retry);
      clearTimeout(timeout);
      cancel();
    }
    const cancel = listenHost(event => {
      if (event.data?.type !== "ledger:workspace-tab") return;
      const value = event.data.workspaceTab;
      if (typeof value !== "string" || !/^[a-f0-9]{32}$/.test(value)) return;
      cleanup();
      resolve({workspaceTab: value});
    });
    const timeout = setTimeout(() => {
      cleanup();
      reject(new Error("Workspace connection unavailable. Save your work and reload this tab."));
    }, 2000);
    requestTab();
  });
}
