import { InlineAction } from "../../../ui";
import { useState } from "react";
import { IconChevronRight } from "twenty-ui/icon";

import { Row } from "../format";
function readable(raw: string) {
  try {
    return JSON.stringify(JSON.parse(raw), null, 2);
  } catch {
    return raw;
  }
}
export function originalAmount(record: Row) {
  const amount = record.TotalAmt ?? record.Total;
  const currency = record.CurrencyRef?.value ?? record.CurrencyCode;
  if (amount == null) return record.Id ? "ID " + record.Id : "";
  if (!/^[A-Z]{3}$/.test(currency) || !Number.isFinite(Number(amount)))
    return [currency, amount].filter((v) => v != null).join(" ");
  return Number(amount).toLocaleString("en-US", {
    style: "currency",
    currency,
  });
}

export function Original({ raw, number, reveal }: any) {
  const [expanded, toggle] = useState(Boolean(reveal));
  const v = JSON.parse(raw);
  const name =
    v.DisplayName ||
    v.CompanyName ||
    v.FullyQualifiedName ||
    v.Name ||
    v.tenantName ||
    v.PurchaseOrderNumber ||
    v.QuoteNumber ||
    v.InvoiceNumber ||
    v.Reference ||
    v.DocNumber ||
    v.PaymentRefNum ||
    v.Header?.ReportName ||
    v.profile ||
    (v.Id ? "ID " + v.Id : "Record " + number);
  return (
    <div className="original">
      <InlineAction
        type="button"
        onClick={() => toggle(!expanded)}
        aria-expanded={expanded}
      >
        <IconChevronRight size={14} />
        <b>{name}</b>
        <span>
          {v.TxnDate ||
            v.AccountType ||
            v.Date ||
            v.Code ||
            v.Type ||
            v.PrimaryEmailAddr?.Address ||
            ""}
        </span>
        <span>
          {v.Active === false || v.Status === "ARCHIVED"
            ? "Inactive"
            : v.response && v.data && v.Status
              ? v.Status
              : originalAmount(v)}
        </span>
      </InlineAction>
      {expanded && <pre>{readable(raw)}</pre>}
    </div>
  );
}
