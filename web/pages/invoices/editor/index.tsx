import { Checkbox, Modal, Action } from "../../../ui";
import { Branding } from "../../../settings/invoicing/branding";
import { Defaults } from "../../../settings/invoicing/defaults";
import { SampleInvoice } from "../../../settings/invoicing/SampleInvoice";
import {
  Field,
  fieldsFor,
  Choice,
  Uploader,
  terms,
  dueDate,
} from "../../../settings/invoicing/controls";
import {
  FieldInputs,
  FieldValues,
  fieldPreview,
  resetContactFields,
} from "../../../settings/custom-fields/values";
import { DeliverySettings } from "../delivery";
import { useEffect, useState } from "react";
import {
  IconPlus,
  IconX,
  IconSettings,
  IconPencil,
  IconEye,
  IconTrash,
  IconBox,
} from "twenty-ui/icon";
import { parties } from "../../../directory";
import { money } from "../../../format";
import { InvoicePaper, dueLabel, type Row } from "../preview";
import { frequencies } from "../../../workflow-format";
import { RecordLink } from "../../../twenty";
import "../style.css";

const selectOptions = (list: Row[]) =>
  list.map((x) => (
    <option key={x.id} value={x.id}>
      {x.name}
    </option>
  ));
export function Sheet({
  title,
  close,
  children,
  save,
  busy,
  submit,
  error,
}: any) {
  return (
    <Modal
      className="invoice-sheet"
      aria-label={title}
      dismiss={() => { if (!busy) close(); }}
    >
      <form
        onSubmit={(e) => {
          e.preventDefault();
          save();
        }}
      >
        <div className="inv-between">
          <h2>{title}</h2>
          <Action onClick={close} disabled={busy} aria-label="Close panel">
            <IconX />
          </Action>
        </div>
        {children}
        {error && <div role="alert">{error}</div>}
        <div className="inv-actions">
          <Action onClick={close} disabled={busy}>
            Cancel
          </Action>
          <Action className="primary" type="submit" disabled={busy}>
            {submit}
          </Action>
        </div>
      </form>
    </Modal>
  );
}
export const freshLine = (account: any) => ({
  account,
  qty: "1",
  rate: "",
  product: "",
  unit: "Service",
  taxable: true,
  description: "",
});
const partyInfo = (b: Row, key: any) => {
  const choice = parties(b, "Customer").find((x) => x.id == key);
  const contact = b.contacts.find((c: Row) => c.id == key);
  return (
    contact ||
    b.directory?.find(
      (r: Row) => r.uid === choice?.crm_id && r.source === choice?.crm_source,
    ) ||
    {}
  );
};
function initial(b: Row, m: Row) {
  const defaults = b.invoiceSettings;
  const who = partyInfo(b, m.contact);
  const saved = m.invoice || {};
  const editing = !!m.editing;
  const term = saved.terms || (editing || m.draft ? "custom" : defaults.terms);
  const invoice = {
    billTo: who.name || "",
    billing: who.address || "",
    email: who.email || "",
    shipping: "",
    notes: defaults.notes,
    instructions: defaults.instructions,
    number: editing && !m.ref?.startsWith("Twenty-") ? m.ref : "",
    reference: "",
    discountType: "percent",
    discount: "",
    files: [],
    ...saved,
    terms: term,
  };
  const items = m.items.map((r: Row) => ({
    ...freshLine(r.account),
    ...r,
    rate: r.rate ?? r.foreignAmount ?? r.amount ?? "",
  }));
  return {
    ...m,
    day: m.day || b.today,
    due: term === "custom" ? m.due : dueDate(m.day || b.today, term),
    items,
    invoice,
    taxRate: m.taxRate ?? (m.draft || editing ? "" : defaults.taxRate),
    currency: m.currency || "USD",
  };
}
export function InvoiceEditor({
  manage,
  b,
  bookId,
  reload,
  m,
  api,
  saveAux,
  action,
  close,
  busy,
  error,
  err,
}: any) {
  const settingsOnly = m.type === "invoiceSettings";
  const revenue = b.accounts.filter((x: Row) => x.role === "OPERATING_REVENUE");
  const [doc, update] = useState<Row>(() =>
    initial(
      b,
      settingsOnly ? { day: b.today, items: [freshLine(revenue[0]?.id)] } : m,
    ),
  );
  const [mode, show] = useState(settingsOnly ? "settings" : "editor");
  const [settings, configure] = useState<Row>(b.invoiceSettings);
  const [panel, setPanel] = useState<Row>(null);
  const [narrow, setNarrow] = useState(
    () => matchMedia("(max-width:930px)").matches,
  );
  const [showPreview, toggle] = useState(!narrow);
  useEffect(() => {
    const mq = matchMedia("(max-width:930px)");
    const adjust = () => {
      setNarrow(mq.matches);
      toggle(!mq.matches);
    };
    mq.addEventListener("change", adjust);
    return () => mq.removeEventListener("change", adjust);
  }, []);
  const [reading, setReading] = useState(false);
  const [quote, result] = useState<Row>();
  const i = doc.invoice,
    items = doc.items;
  const change = (p: Row) => update((old: Row) => ({ ...old, ...p }));
  const patch = (p: Row) =>
    update((old: Row) => ({ ...old, invoice: { ...old.invoice, ...p } }));
  const line = (index: number, p: Row) =>
    update((old: Row) => ({
      ...old,
      items: old.items.map((r: Row, j: number) =>
        j === index ? { ...r, ...p } : r,
      ),
    }));
  const priceRequest = JSON.stringify({
    op: "invoiceQuote",
    currency: doc.currency,
    taxRate: doc.taxRate,
    invoice: { discount: i.discount, discountType: i.discountType },
    items: items.map(({ qty, rate, taxable }) => ({ qty, rate, taxable })),
  });
  useEffect(() => {
    let live = true;
    const t = setTimeout(
      () =>
        api("/" + bookId + "/preview", JSON.parse(priceRequest))
          .then((p: Row) => {
            if (live) result({ ...p, request: priceRequest });
          })
          .catch((e: Error) => {
            if (live) result({ error: e.message, request: priceRequest });
          }),
      75,
    );
    return () => {
      live = false;
      clearTimeout(t);
    };
  }, [priceRequest, bookId]);
  const pricing =
    quote?.request === priceRequest && !quote?.error ? quote : null;
  const quoteError = quote?.request === priceRequest ? quote?.error : "";
  const customer = partyInfo(b, doc.contact);
  const options = parties(b, "Customer");
  const identity = options.find((c) => c.id == doc.contact);
  const customerPath =
    identity?.crm_id && !identity.unavailable && b.directory
      ? "/crm/" + identity.crm_source + "/" + identity.crm_id + "/opportunities"
      : "";
  const [deals, setDeals] = useState<Row[]>([]);
  const [dealsError, setDealsError] = useState(false);
  useEffect(() => {
    let live = true;
    setDeals([]);
    setDealsError(false);
    if (customerPath)
      api(customerPath)
        .then((rows) => {
          if (live) setDeals(rows);
        })
        .catch(() => {
          if (live) setDealsError(true);
        });
    return () => {
      live = false;
    };
  }, [customerPath, bookId]);
  const related = deals.filter(
    (deal) =>
      deal.uid === doc.opportunityId ||
      (!b.acts.some(
        (a) =>
          a.kind === "Invoice" && !a.correction && a.opportunityId === deal.uid,
      ) &&
        !b.drafts.some(
          (d) => d.id !== doc.draft && d.payload.opportunityId === deal.uid,
        )),
  );
  function linkDeal(uid: string) {
    const deal = related.find((d) => d.uid === uid);
    const custom = { ...doc.custom };
    for (const f of b.customFields)
      if (
        f.sourceObject === "opportunities" ||
        (f.sourceObject && f.sourceObject !== identity?.crm_source)
      )
        delete custom[f.id];
    change({
      opportunityId: uid || undefined,
      dealLinks: deal
        ? { personId: deal.person, companyId: deal.company }
        : undefined,
      custom,
    });
  }
  const foreign = doc.currency !== "USD" && doc.currency !== "";
  const fmt = (v: number) => money(v, doc.currency);
  function selectCustomer(contact: any, who = partyInfo(b, contact)) {
    if (doc.opportunityId && contact != doc.contact) {
      const next = options.find((c) => c.id == contact);
      if (
        (next?.crm_id !== doc.dealLinks?.companyId &&
          next?.crm_id !== doc.dealLinks?.personId) ||
        !next?.crm_id
      ) {
        if (m.opportunityId) {
          err(
            "This invoice is linked to an opportunity. Choose its company or point of contact.",
          );
          return;
        }
        linkDeal("");
      }
    }
    update((old: Row) => ({
      ...old,
      contact,
      custom: resetContactFields(b, old),
      job: "",
      invoice: {
        ...old.invoice,
        billTo: who.name || "",
        billing: who.address || "",
        shipping: "",
        email: who.email || "",
      },
    }));
  }
  function pickProduct(index: number, p: Row) {
    if (!p) return line(index, freshLine(revenue[0]?.id));
    line(index, {
      product: p.name,
      account: p.account,
      rate: p.rate,
      description: p.description,
      unit: p.unit,
      taxable: p.taxable,
    });
  }
  const openPanel = (data: Row) => {
    err("");
    setPanel(data);
  };
  const panelChange = (p: Row) => setPanel({ ...panel, ...p });
  const cancel = () => {
    if (busy) return;
    setDelivery(false);
    err("");
    if (mode !== "editor" && !settingsOnly) {
      show("editor");
      configure(b.invoiceSettings);
    } else close();
  };
  const saveSettings = async () => {
    const saved = await saveAux({ op: "invoiceSettings", settings });
    if (!saved) return;
    if (settingsOnly) return close();
    const fresh = saved.book.invoiceSettings;
    configure(fresh);
    const changed: Row = {};
    for (const k of ["notes", "instructions"])
      if (i[k] === b.invoiceSettings[k]) changed[k] = fresh[k];
    if (!doc.editing && !doc.draft) {
      if (i.terms === b.invoiceSettings.terms) {
        changed.terms = fresh.terms;
        change({ due: dueDate(doc.day, fresh.terms) });
      }
      if (!foreign && doc.taxRate === b.invoiceSettings.taxRate)
        change({ taxRate: fresh.taxRate });
    }
    patch(changed);
    show("editor");
  };
  const savePanel = async () => {
    if (panel.type === "customer") {
      const res = await saveAux({
        op: "invoiceCustomer",
        name: panel.name,
        email: panel.email,
        address: panel.address,
      });
      if (!res) return;
      selectCustomer(res.id, partyInfo(res.book, res.id));
    } else {
      const { type, index, ...product } = panel;
      const res = await saveAux({ op: "product", product });
      if (!res) return;
      if (index != null)
        pickProduct(
          index,
          res.book.products.find((x: Row) => x.id === res.id),
        );
    }
    openPanel(null);
  };
  const submit = (draft = false) => {
    const { invoice, ...rest } = doc;
    const { pricing, branding, customer, ...details } = invoice;
    const op = draft ? "draft" : doc.editing ? "editDocument" : "post";
    action(
      { ...rest, invoice: details, op },
      draft ? "Draft saved" : doc.editing ? "Invoice updated" : "Invoice saved",
    );
  };
  const field = fieldsFor(i, patch);
  const auxiliary = fieldsFor(panel, panelChange);
  const [delivery, setDelivery] = useState(settingsOnly && !!m.delivery);
  const setting = mode === "settings";
  const title = setting
    ? "Invoice settings"
    : doc.editing
      ? "Edit invoice"
      : doc.draft
        ? "Invoice draft"
        : "New invoice";
  const emptyProduct = { type: "product", ...freshLine(revenue[0]?.id) };
  return (
    <Modal
      className="inv-workspace"
      aria-label={title}
      dismiss={cancel}
    >
      <div className="inv-bar">
        <h2>{title}</h2>
        <span className="inv-book">{b.company.name}</span>
        <div className="inv-actions">
          {!setting && (
            <Action
              aria-label="Invoice settings"
              onClick={() => {
                err("");
                if (narrow) toggle(false);
                show("settings");
              }}
            >
              <IconSettings /> Settings
            </Action>
          )}
          {setting && (
            <Action className="outline" onClick={() => setDelivery(!delivery)}>
              {delivery ? "Branding & defaults" : "Email, payments & reminders"}
            </Action>
          )}
          {!delivery && (
            <Action
              onClick={() => toggle(!showPreview)}
              aria-pressed={showPreview}
            >
              <IconEye />
              {showPreview
                ? narrow
                  ? "Edit"
                  : "Hide preview"
                : "Show preview"}
            </Action>
          )}
          <Action aria-label="Close" disabled={busy} onClick={cancel}>
            <IconX />
          </Action>
        </div>
      </div>
      {setting && delivery ? (
        <DeliverySettings {...{ api, bookId, b, reload }} />
      ) : (
        <>
          <div className={"inv-body" + (showPreview ? " with-preview" : "")}>
            <form
              key={mode}
              id="invoice-form"
              className="inv-fields"
              onInvalidCapture={() => {
                if (narrow) toggle(false);
              }}
              onSubmit={(e) => {
                e.preventDefault();
                if (!reading && !busy) setting ? saveSettings() : submit();
              }}
            >
              {setting ? (
                <>
                  <Branding
                    {...{ b, bookId, manage, setReading, settings, configure }}
                  />
                  <Defaults {...{ settings, configure }} />
                </>
              ) : (
                <>
                  <section>
                    <div className="inv-between">
                      <h3>Customer</h3>
                      <Action onClick={() => openPanel({ type: "customer" })}>
                        <IconPlus />
                        Add customer
                      </Action>
                    </div>
                    <div className="inv-grid">
                      <Choice
                        label="Customer"
                        required
                        value={doc.contact}
                        set={selectCustomer}
                      >
                        <option value="">Select customer</option>
                        {selectOptions(options)}
                      </Choice>
                      {field("email", "Customer email", {
                        type: "email",
                        maxLength: 254,
                        placeholder: "Optional",
                      })}
                    </div>
                    {identity?.crm_id && (
                      <RecordLink
                        kind={identity.crm_source}
                        uid={identity.crm_id}
                      />
                    )}
                    {related.length > 0 &&
                      !m.opportunityId &&
                      !m.ref?.startsWith("Twenty-") && (
                        <Choice
                          label="Opportunity"
                          value={doc.opportunityId || ""}
                          set={linkDeal}
                        >
                          <option value="">No opportunity</option>
                          {related.map((r) => (
                            <option key={r.uid} value={r.uid}>
                              {r.name} ·{" "}
                              {r.amount
                                ? money(
                                    Math.round(Number(r.amount) * 100),
                                    "USD",
                                  )
                                : "Check amount"}
                            </option>
                          ))}
                        </Choice>
                      )}
                    {dealsError && (
                      <small>Related opportunities are unavailable.</small>
                    )}
                    <div className="inv-grid">
                      {field("billing", "Billing address", {
                        multiline: true,
                        maxLength: 500,
                      })}
                      {field("shipping", "Shipping address", {
                        multiline: true,
                        maxLength: 500,
                        placeholder: "Optional",
                      })}
                    </div>
                  </section>
                  <section>
                    <div className="inv-grid">
                      {field("number", "Invoice no.", {
                        placeholder: "Auto-generated",
                        maxLength: 80,
                      })}
                      {field("reference", "Reference", {
                        placeholder: "PO or project reference",
                        maxLength: 150,
                      })}
                    </div>
                    <div className="inv-grid three">
                      <Field
                        label="Invoice date"
                        type="date"
                        required
                        max={b.today}
                        value={doc.day}
                        set={(day) =>
                          change({
                            day,
                            due:
                              i.terms === "custom"
                                ? doc.due
                                : dueDate(day, i.terms),
                          })
                        }
                      />
                      <Choice
                        label="Terms"
                        value={i.terms}
                        set={(terms) =>
                          change({
                            invoice: { ...i, terms },
                            due:
                              terms === "custom"
                                ? doc.due
                                : dueDate(doc.day, terms),
                          })
                        }
                      >
                        {[...terms, "custom"].map((x) => (
                          <option key={x} value={x}>
                            {dueLabel(x)}
                          </option>
                        ))}
                      </Choice>
                      <Field
                        label="Due date"
                        type="date"
                        required
                        min={doc.day}
                        value={doc.due}
                        set={(due) =>
                          change({ due, invoice: { ...i, terms: "custom" } })
                        }
                      />
                    </div>
                    {(doc.opportunityId || doc.ref?.startsWith("Twenty-")) && (
                      <RecordLink
                        kind="opportunities"
                        uid={doc.opportunityId || doc.ref.slice(7)}
                      />
                    )}
                  </section>
                  <FieldInputs {...{ b, doc, change, manage, bookId, api }} />
                  <section>
                    <div className="inv-between">
                      <h3>Products and services</h3>
                      <Action onClick={() => openPanel({ type: "catalog" })}>
                        <IconBox />
                        Catalog
                      </Action>
                    </div>
                    {items.map((r: Row, index: number) => {
                      const n = index + 1;
                      return (
                        <div className="inv-item" key={index}>
                          <div className="inv-item-top">
                            <Choice
                              label={"Product or service " + n}
                              value={r.product || ""}
                              set={(v) =>
                                v === "__create__"
                                  ? openPanel({ ...emptyProduct, index })
                                  : pickProduct(
                                      index,
                                      b.products.find((p) => p.name === v),
                                    )
                              }
                            >
                              <option value="">Custom line</option>
                              <option value="__create__">
                                + Add product or service
                              </option>
                              {r.product &&
                                !b.products.some(
                                  (x) => x.name === r.product,
                                ) && (
                                  <option value={r.product}>{r.product}</option>
                                )}
                              {b.products.map((x) => (
                                <option key={x.id} value={x.name}>
                                  {x.name}
                                </option>
                              ))}
                            </Choice>
                            <Choice
                              label={"Income account " + n}
                              required
                              value={r.account}
                              set={(account) => line(index, { account })}
                            >
                              {selectOptions(revenue)}
                            </Choice>
                            <Action
                              aria-label={"Remove line " + n}
                              disabled={items.length === 1}
                              onClick={() =>
                                change({
                                  items: items.filter((_, j) => j !== index),
                                })
                              }
                            >
                              <IconTrash />
                            </Action>
                          </div>
                          <Field
                            label={"Description " + n}
                            maxLength={500}
                            placeholder="Describe the work or item"
                            value={r.description}
                            set={(description) => line(index, { description })}
                          />
                          <div className="inv-values">
                            <Choice
                              label={"Unit " + n}
                              value={r.unit}
                              set={(unit) => line(index, { unit })}
                            >
                              {["Service", "Item", "Hour"].map((u) => (
                                <option key={u}>{u}</option>
                              ))}
                            </Choice>
                            <Field
                              label={"Qty " + n}
                              value={r.qty}
                              type="number"
                              required
                              step=".0001"
                              min=".0001"
                              set={(qty) => line(index, { qty })}
                            />
                            <Field
                              label={"Rate " + n}
                              value={r.rate}
                              type="number"
                              required
                              min=".0001"
                              step=".0001"
                              placeholder="0.00"
                              set={(rate) => line(index, { rate })}
                            />
                            <label className="inv-checkbox">
                              <Checkbox
                                aria-label={"Taxable " + n}
                                checked={!!r.taxable}
                                disabled={foreign}
                                onCheckedChange={(checked) =>
                                  line(index, { taxable: checked })
                                }
                              />
                              Taxable
                            </label>
                            <div className="inv-amount">
                              <small>Amount</small>
                              <b>{fmt(pricing?.gross[index])}</b>
                            </div>
                          </div>
                        </div>
                      );
                    })}
                    <Action
                      className="outline"
                      disabled={items.length >= 100}
                      onClick={() =>
                        change({ items: [...items, freshLine(revenue[0]?.id)] })
                      }
                    >
                      <IconPlus />
                      Add line
                    </Action>
                  </section>
                  <section>
                    <div className="inv-grid three">
                      <Choice
                        label="Discount type"
                        value={i.discountType}
                        set={(discountType) => patch({ discountType })}
                      >
                        <option value="percent">Percent (%)</option>
                        <option value="amount">Fixed amount</option>
                      </Choice>
                      {field("discount", "Discount", {
                        type: "number",
                        min: 0,
                        step: i.discountType === "amount" ? ".01" : ".0001",
                        max: i.discountType === "percent" ? 100 : undefined,
                        placeholder: "0",
                      })}
                      <Field
                        label="Sales tax %"
                        value={doc.taxRate}
                        type="number"
                        min="0"
                        max="100"
                        step=".0001"
                        disabled={foreign}
                        placeholder="0"
                        set={(taxRate) => change({ taxRate })}
                      />
                    </div>
                    <div className="inv-summary">
                      <span>
                        Subtotal <b>{fmt(pricing?.subtotal)}</b>
                      </span>
                      {!!pricing?.discount && (
                        <span>
                          Discount <b>−{fmt(pricing.discount)}</b>
                        </span>
                      )}
                      {!!Number(doc.taxRate) && (
                        <span>
                          Sales tax on {fmt(pricing?.taxable)}{" "}
                          <b>{fmt(pricing?.tax)}</b>
                        </span>
                      )}
                      <span>
                        Total <b>{fmt(pricing?.total)}</b>
                      </span>
                    </div>
                  </section>
                  <section>
                    <h3>Invoice details</h3>
                    <div className="inv-grid">
                      <Choice
                        label="Job"
                        value={doc.job || ""}
                        set={(job) => change({ job })}
                      >
                        <option value="">No job</option>
                        {selectOptions(
                          b.jobs.filter((j) => j.contact == doc.contact),
                        )}
                      </Choice>
                      {!doc.editing && (
                        <Choice
                          label="Repeat"
                          disabled={foreign}
                          value={doc.frequency || ""}
                          set={(frequency) => change({ frequency })}
                        >
                          <option value="">One time</option>
                          {frequencies.map((f) => (
                            <option key={f}>{f}</option>
                          ))}
                        </Choice>
                      )}
                      <Field
                        label="Currency"
                        value={doc.currency}
                        placeholder="USD"
                        minLength={3}
                        maxLength={3}
                        pattern="[A-Z]{3}"
                        set={(v) => {
                          const currency = v.toUpperCase();
                          change({
                            currency,
                            ...(currency.length === 3 && currency !== "USD"
                              ? { taxRate: "", frequency: "" }
                              : {}),
                          });
                        }}
                      />
                      {foreign && (
                        <Field
                          label="USD per unit"
                          value={doc.rate}
                          required
                          type="number"
                          step=".000001"
                          min=".000001"
                          set={(rate) => change({ rate })}
                        />
                      )}
                    </div>
                    {foreign && (
                      <small>
                        Use a two-decimal currency. Foreign invoices are
                        one-time and tax-free.
                      </small>
                    )}
                    {!!doc.frequency && (
                      <small>
                        Review each occurrence in Recurring before posting.
                      </small>
                    )}
                    {field("notes", "Message to customer", {
                      multiline: true,
                      maxLength: 2000,
                    })}
                    {field("instructions", "Payment instructions", {
                      multiline: true,
                      maxLength: 2000,
                    })}
                    <Field
                      label="Private memo"
                      maxLength={500}
                      value={doc.description}
                      set={(description) => change({ description })}
                    />
                  </section>
                  <section>
                    <h3>Attachments</h3>
                    <small>
                      Saved with this invoice in your local book. Excluded from
                      the customer PDF.
                    </small>
                    {i.files.map((f: Row, n: number) => (
                      <div className="inv-between" key={n}>
                        <span>{f.name}</span>
                        <Action
                          aria-label={"Remove " + f.name}
                          onClick={() =>
                            patch({ files: i.files.filter((_, j) => j !== n) })
                          }
                        >
                          <IconX />
                        </Action>
                      </div>
                    ))}
                    {i.files.length < 5 && (
                      <Uploader
                        reading={setReading}
                        add={(f) => patch({ files: [...i.files, f] })}
                      />
                    )}
                  </section>
                </>
              )}
            </form>
            {showPreview && (
              <aside className="inv-preview">
                <div className="inv-caption">
                  {setting ? "Sample invoice" : "Customer preview"}
                </div>
                {setting ? (
                  <SampleInvoice {...{ b, bookId, settings }} />
                ) : (
                  <InvoicePaper
                    bookId={bookId}
                    company={b.company.name}
                    fields={fieldPreview(b, doc)}
                    invoice={i}
                    items={items}
                    day={doc.day}
                    due={doc.due}
                    pricing={pricing}
                    branding={(doc.editing && i.branding) || b.invoiceSettings}
                    customer={i.billTo || customer.name}
                    currency={doc.currency}
                    taxRate={doc.taxRate}
                  />
                )}
              </aside>
            )}
          </div>
          {(error || (!setting && quoteError)) && !panel && (
            <div role="alert">{error || quoteError}</div>
          )}
          <div className="inv-bottom">
            <Action onClick={cancel} disabled={busy}>
              Cancel
            </Action>
            {!setting && (
              <strong>
                {doc.editing ? "Corrected total" : "Total"} ·{" "}
                {fmt(pricing?.total)}
              </strong>
            )}
            <div className="inv-actions">
              {!setting && !doc.editing && (
                <Action
                  className="outline"
                  disabled={reading || busy}
                  onClick={() => submit(true)}
                >
                  Save draft
                </Action>
              )}
              <Action
                form="invoice-form"
                type="submit"
                className="primary"
                disabled={reading || busy || (!setting && !!quoteError)}
              >
                {busy
                  ? "Saving…"
                  : setting
                    ? "Save settings"
                    : doc.editing
                      ? "Save changes"
                      : "Save and close"}
              </Action>
            </div>
          </div>
        </>
      )}
      {panel && (
        <Sheet
          key={panel.type}
          title={
            panel.type === "customer"
              ? "Add customer"
              : panel.type === "catalog"
                ? "Products and services"
                : panel.id
                  ? "Edit product or service"
                  : "Add product or service"
          }
          close={() => openPanel(null)}
          busy={busy}
          error={error}
          save={panel.type === "catalog" ? () => openPanel(null) : savePanel}
          submit={
            panel.type === "customer"
              ? "Save customer"
              : panel.type === "catalog"
                ? "Done"
                : "Save item"
          }
        >
          {panel.type === "customer" ? (
            <>
              <p>
                This creates a customer in this book. You can link it to a
                CRM person or company from the book menu.
              </p>
              {auxiliary("name", "Customer name", {
                required: true,
                maxLength: 200,
              })}
              {auxiliary("email", "Email", { type: "email", maxLength: 254 })}
              {auxiliary("address", "Address", {
                multiline: true,
                maxLength: 500,
              })}
            </>
          ) : panel.type === "catalog" ? (
            <>
              <Action
                className="outline"
                onClick={() => openPanel(emptyProduct)}
              >
                <IconPlus />
                Add product or service
              </Action>
              {b.products.map((p) => (
                <div className="inv-between catalog-row" key={p.id}>
                  <span>
                    {p.name}
                    <small>
                      {p.unit} · {p.rate}
                    </small>
                  </span>
                  {p.custom && <FieldValues fields={p.custom} definitions={b.customFields} />}
                  <Action
                    aria-label={"Edit " + p.name}
                    onClick={() => openPanel({ ...p, type: "product" })}
                  >
                    <IconPencil />
                    Edit
                  </Action>
                </div>
              ))}
            </>
          ) : (
            <ProductFields {...{ panel, panelChange, revenue }} />
          )}
        </Sheet>
      )}
    </Modal>
  );
}

export function ProductFields({ panel, panelChange, revenue }: any) {
  const auxiliary = fieldsFor(panel, panelChange);
  return (
    <>
      {auxiliary("name", "Name", { required: true, maxLength: 150 })}
      {auxiliary("description", "Description", { maxLength: 500 })}
      <div className="inv-grid">
        <Choice
          label="Unit"
          value={panel.unit}
          set={(unit) => panelChange({ unit })}
        >
          {["Item", "Hour", "Service"].map((u) => (
            <option key={u}>{u}</option>
          ))}
        </Choice>
        {auxiliary("rate", "Unit price", {
          type: "number",
          step: ".0001",
          min: ".0001",
          required: true,
        })}
      </div>
      <Choice
        label="Income account"
        required
        value={panel.account}
        set={(account) => panelChange({ account })}
      >
        {selectOptions(revenue)}
      </Choice>
      <label className="inv-checkbox">
        <Checkbox
          checked={!!panel.taxable}
          onCheckedChange={(checked) => panelChange({ taxable: checked })}
        />
        Taxable
      </label>
    </>
  );
}
