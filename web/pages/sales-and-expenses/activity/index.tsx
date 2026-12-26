import { partyFor } from "../../../movement";
import { Action } from "../../../ui";
import { Metrics, Toolbar } from "../../../shared/Toolbar";
import workspace from "../../../../twenty/workspace.json";
import { activityMetrics } from "../../list-tools/metrics";
import { IconPlus } from "twenty-ui/icon";
import { R } from "../../../format";
import { params, launch, settings } from "../../../host";

const workflow = params.get("workflow");
export const activityPage = workspace.workflows.find(page => page.slug === workflow);

export function ActivityHeader({ book, summary }: { book: R; summary: R }) {
  const { kind, label, hint, source } = activityPage;
  const empty =
    source && !book.sourceForms?.some((row: R) => row.kind === kind);
  const ready =
    source ||
    [
      "BANK",
      partyFor(kind) === "Customer"
        ? "OPERATING_REVENUE"
        : "OPERATING_EXPENSE",
    ].every((role) => book.accounts.some((a: R) => a.role === role));
  return (
    <Toolbar>
      <div className="doc-row">
        <span className="view-context">
          {source && "Alpha · "}
          {summary.filtered
            ? "Filtered records"
            : !ready
              ? "Set up a bank account and the relevant income or expense account first."
              : empty
                ? kind === "Estimate"
                  ? "Import estimates from QuickBooks to review them and create invoices."
                  : "Import purchase orders from QuickBooks to review them and create bills."
                : hint}
        </span>
        <div className="doc-actions">
          {!source && (
            <Action onClick={() => settings("custom-fields", kind)}>
              Custom fields
            </Action>
          )}
          <Action
            className="primary"
            disabled={!ready}
            onClick={() =>
              source ? settings("import-data", kind) : launch(kind)
            }
          >
            <IconPlus />
            {label}
          </Action>
        </div>
      </div>
      <Metrics scope={summary} rows={activityMetrics(summary, kind, book)} />
    </Toolbar>
  );
}
