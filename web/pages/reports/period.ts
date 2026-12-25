import { useRef, useState } from "react";
import type { R } from "../../format";
import type { bookClient } from "../../shared/api";

// A report is a dated snapshot of one book. It must never replace the book
// used by the dashboard, planning, or another workspace.
export function useReportPeriod(base: R, active: boolean, native: boolean) {
  const [result, show] = useState<{ base: R; snapshot: R } | null>(null);
  const request = useRef(0);
  const pending = useRef(false);

  function reset() {
    request.current++;
    pending.current = false;
    show(null);
  }

  async function run(
    api: ReturnType<typeof bookClient>,
    id: string,
    range: R,
    error: (message: string) => void,
    refresh = false,
  ) {
    // A focus refresh uses the last displayed dates. Let an explicit run finish.
    if (refresh && pending.current) return;
    pending.current = true;
    const token = ++request.current;
    const query = new URLSearchParams(range);
    if (native) query.set("native", "true");
    if (!refresh) error("");
    try {
      const snapshot = await api("/" + id + "?" + query);
      if (request.current === token) show({ base, snapshot });
    } catch (e) {
      if (request.current === token) error(e.message);
    } finally {
      if (request.current === token) pending.current = false;
    }
  }

  return {
    book: active && result && result.base === base ? result.snapshot : base,
    reset,
    run,
  };
}
