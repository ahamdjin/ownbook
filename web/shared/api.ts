// The local book service is same-origin, including when embedded by Twenty.
// Never send book data, ZIP files or the write header to the parent origin.
const bookRoot = "/api/books";
export function bookUrl(path = "") {
  if (path && !path.startsWith("/")) throw Error("Invalid book request.");
  return bookRoot + path;
}
const importUrl = (path: string) => bookUrl("/imports/" + path);
export function importFile(
  kind: "originals" | "documents" | "supplements" | "reconciliation" | "download",
  token: string,
  file?: number | string,
) {
  const suffix = file === undefined ? "" : "/" + encodeURIComponent(file);
  return importUrl(kind + "/" + encodeURIComponent(token) + suffix);
}
export const bookFile = (book: string, id: string | number) =>
  bookUrl("/" + encodeURIComponent(book) + "/files/" + encodeURIComponent(id));
const post = (body: BodyInit, type: string): RequestInit => ({
  method: "POST",
  headers: { "Content-Type": type, "X-Ledger": "local" },
  body,
});

async function readJson(url: string, options?: RequestInit) {
  const response = await fetch(url, options);
  const result = await response.json().catch(() => {
    throw Error("The local book service returned an unreadable response. Check the book before retrying.");
  });
  if (!response.ok) throw Error(result?.error || "The book request failed. Check the selected fields.");
  return result;
}

// Bind CRM lookups to the book that owns the calling screen. Switching books
// creates a new client without changing the destination of an older callback.
export function bookClient(bookId?: string) {
  return async (path = "", payload?: Record<string, unknown>) => {
    if (path.startsWith("/crm/")) {
      if (!bookId) throw Error("Choose a book before opening contacts.");
      path = "/" + encodeURIComponent(bookId) + path;
    }
    return readJson(bookUrl(path), payload === undefined
      ? undefined : post(JSON.stringify(payload), "application/json"));
  };
}

export function restoreBackup(digest: string, zip: Blob) {
  return readJson(importUrl("restore/" + encodeURIComponent(digest)), post(zip, "application/zip"));
}

export async function invoicePdf(bookId: string, id: string | number) {
  const response = await fetch(bookUrl("/" + encodeURIComponent(bookId) + "/invoice-pdf/" + encodeURIComponent(id)));
  if (!response.ok || !response.headers.get("content-type")?.startsWith("application/pdf"))
    throw Error("PDF unavailable. Open Details for print preview.");
  return response.blob();
}
