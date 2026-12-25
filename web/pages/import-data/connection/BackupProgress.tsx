import { useEffect, useState } from "react";
import type { Row } from "../format";

export function BackupProgress({
  api,
}: {
  api: (path: string) => Promise<Row>;
}) {
  const [status, setStatus] = useState<Row | null>(null);
  useEffect(() => {
    let active = true;
    let timer: ReturnType<typeof setTimeout>;
    async function refresh() {
      try {
        const next = await api("/imports/progress");
        if (active && next.running) setStatus(next);
      } catch {
        // The capture request owns success or failure. Never retry the POST here.
        if (active) setStatus(null);
      }
      if (active) timer = setTimeout(refresh, 2500);
    }
    refresh();
    return () => {
      active = false;
      clearTimeout(timer);
    };
  }, [api]);
  return (
    <p role="status">
      {!status?.responses
        ? "Waiting for QuickBooks…"
        : status.recordsFinished
          ? "Records saved. Saving attachments and PDFs · " +
            status.savedFiles +
            " files saved."
          : "Saving records and reports · " +
            status.responses +
            " QuickBooks responses saved."}{" "}
      Large backups can take several minutes. Keep this page open.
    </p>
  );
}
