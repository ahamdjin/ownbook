import { useState } from "react";
import { IconExternalLink } from "twenty-ui/icon";
export function external(href: string, label: string) {
  return (
    <a href={href} target="_blank" rel="noopener noreferrer">
      {label} <IconExternalLink size={14} />
    </a>
  );
}
export function useDelivery({ api, bookId, b, reload }: any) {
  const cfg = b.delivery;
  const [busy, setBusy] = useState(false),
    [info, say] = useState(""),
    [error, fail] = useState("");
  async function run(op: string, payload: any = {}, notice = "") {
    if (busy) return;
    setBusy(true);
    say("");
    fail("");
    try {
      const result = await api("/" + bookId + "/delivery", {
        ...payload,
        revision: cfg.revision,
        version: b.company.version,
        op,
      });
      if (op !== "preview") await reload();
      say(notice);
      return result;
    } catch (e: any) {
      fail(e.message);
      await reload().catch(() => {});
    } finally {
      setBusy(false);
    }
  }
  return {
    cfg,
    run,
    busy,
    status: error ? (
      <div role="alert">{error}</div>
    ) : (
      <span role="status">{busy ? "Working…" : info}</span>
    ),
  };
}
export const offsets = [-7, -3, -1, 0, 1, 3, 7, 14, 30];
export function when(d: number) {
  return d === 0
    ? "On due date"
    : Math.abs(d) +
        (Math.abs(d) === 1 ? " day" : " days") +
        (d < 0 ? " before" : " after");
}
export const hourLabel = (h: number) => String(h).padStart(2, "0") + ":00";
