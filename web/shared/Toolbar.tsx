import type { R } from "../format";
import { useLayoutEffect, useRef, type ComponentProps } from "react";
import { sendHost } from "../host";
import "./toolbar.css";

type Props = ComponentProps<"div"> & { expanded?: boolean; editing?: boolean };

// Observe the current bar only. Also publish changes to editing and expansion
// when the button changes without affecting the measured height.
export function Toolbar({ expanded, editing, className, ...props }: Props) {
  const ref = useRef<HTMLDivElement>(null);
  useLayoutEffect(() => {
    const element = ref.current;
    if (!element) return;
    const report = () => sendHost({
      type: "ledger:size",
      height: element.scrollHeight,
      ...(expanded !== undefined && { expanded }),
      ...(editing !== undefined && { editing }),
    });
    const observer = new ResizeObserver(report);
    observer.observe(element);
    return () => observer.disconnect();
  }, [expanded, editing]);
  return <div {...props} ref={ref} className={["document-tools", className].filter(Boolean).join(" ")} />;
}

export type Metric = readonly [string, string | number, string?];
export function Metrics({
  rows,
  scope,
}: {
  rows: readonly Metric[];
  scope: R;
}) {
  if (scope.scopeState)
    return (
      <div role="status">
        {scope.scopeState === "loading"
          ? "Updating totals…"
          : "Totals unavailable. Refresh to try again."}
      </div>
    );
  return (
    <div
      className="doc-metrics"
      role="group"
      aria-label={scope.filtered ? "Filtered totals" : "Book totals"}
    >
      {rows.map(([label, value, color]) => (
        <div key={label}>
          <span>{label}</span>
          <strong style={{ color }}>
            {typeof value === "number" ? value.toLocaleString("en-US") : value}
          </strong>
        </div>
      ))}
    </div>
  );
}
