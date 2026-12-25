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
