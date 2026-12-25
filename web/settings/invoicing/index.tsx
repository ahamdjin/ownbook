import { Action, Tabs } from "../../ui";
import type { SettingsProps } from "../types";
import { useState } from "react";
import { Branding } from "./branding";
import { Defaults } from "./defaults";
import { SampleInvoice } from "./SampleInvoice";
import { DeliverySettings } from "../../pages/invoices/delivery";

export function Invoicing(props: SettingsProps & { page: string }) {
  const { page, b, id, saveAux, busy, toast, err } = props;
  const [settings, configure] = useState(b.invoiceSettings);
  const [reading, setReading] = useState(false);
  const [tab, select] = useState("Design");
  const section = page.split("/")[1];
  if (["email", "payments", "reminders"].includes(section))
    return (
      <div className="inv-workspace">
        <DeliverySettings {...props} bookId={id} section={section} />
      </div>
    );
  const branding = section === "branding";
  const dirty = JSON.stringify(settings) !== JSON.stringify(b.invoiceSettings);
  return (
    <div className="inv-workspace">
      {branding && (
        <Tabs items={["Design", "Preview"]} tab={tab} set={select} />
      )}
      <form
        className="inv-fields"
        onInvalidCapture={() => select("Design")}
        onSubmit={async (e) => {
          e.preventDefault();
          if (busy || reading || !dirty) return;
          const saved = await saveAux({ op: "invoiceSettings", settings });
          if (saved) {
            configure(saved.book.invoiceSettings);
            toast(
              branding ? "Invoice branding saved" : "Invoice defaults saved",
            );
          }
        }}
      >
        <div hidden={tab === "Preview"} className="pref-sections">
          {branding ? (
            <Branding {...{ b, bookId: id, settings, configure, setReading }} />
          ) : (
            <Defaults {...{ settings, configure }} />
          )}
        </div>
        {tab === "Preview" && (
          <div className="pref-paper">
            <SampleInvoice b={b} bookId={id} settings={settings} />
          </div>
        )}
        <div className="pref-line">
          {dirty && (
            <Action
              disabled={busy || reading}
              onClick={() => {
                configure(b.invoiceSettings);
                err("");
              }}
            >
              Discard changes
            </Action>
          )}
          <Action
            type="submit"
            className="primary"
            disabled={!dirty || busy || reading}
          >
            Save changes
          </Action>
        </div>
      </form>
    </div>
  );
}
