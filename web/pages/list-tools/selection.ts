import { useEffect, useState } from "react";
import { sendHost, listenHost } from "../../host";

type Selection = {
  state: "loading" | "error" | "ready";
  ids: string[];
  all: boolean;
  count: number;
  matching?: string[] | null;
};

// Twenty selects either explicit IDs or a complete view minus excluded IDs.
// Resolve the rule against the book, never the virtualized rows on screen.
export function useSelection<T>(items: T[], identify: (item: T) => string) {
  const [selection, set] = useState<Selection | null>(null);
  useEffect(() => {
    const receive = (event: MessageEvent) => {
      if (
        event.data?.type === "ledger:selection" &&
        Array.isArray(event.data.ids)
      )
        set(event.data);
    };
    const unsubscribe = listenHost(receive);
    sendHost({ type: "ledger:mounted" });
    return unsubscribe;
  }, []);
  if (!selection || (selection.state === "ready" && selection.count === 0))
    return { rows: [] as T[], message: "" };
  if (selection.state === "loading")
    return { rows: [] as T[], message: "Checking selection…" };

  const { all, count, ids, matching } = selection;
  const designated = new Set(ids);
  const scope = matching ? new Set(matching) : null;
  const rows = items.filter((row) => {
    const id = identify(row);
    return all
      ? (!scope || scope.has(id)) && !designated.has(id)
      : designated.has(id);
  });
  const actual = new Set(rows.map(identify));
  if (
    selection.state !== "ready" ||
    rows.length !== count ||
    actual.size !== count ||
    actual.has(undefined) ||
    (!all && designated.size !== count) ||
    (all &&
      scope &&
      [...scope].some((id) => !designated.has(id) && !actual.has(id)))
  )
    return {
      rows: [] as T[],
      message: "Couldn’t verify every selected row. Refresh and select again.",
    };
  return { rows, message: "" };
}
