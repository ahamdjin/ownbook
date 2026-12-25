import { InvoicePaper } from "../../pages/invoices/preview";
import { dueDate } from "./controls";
export function SampleInvoice({ b, bookId, settings }: any) {
  return (
    <InvoicePaper
      bookId={bookId}
      company={b.company.name}
      branding={settings}
      invoice={{ ...settings, number: "INV-00001" }}
      day={b.today}
      due={dueDate(b.today, settings.terms)}
      items={[{ description: "Design services", qty: 2, rate: 150 }]}
      pricing={{ gross: [30000], subtotal: 30000, total: 30000 }}
    />
  );
}
