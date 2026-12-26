# Invoicing

[index.tsx](index.tsx) selects one of the five editors. Branding and defaults share the revision-checked invoiceSettings write. Preserve values owned by the other page when saving. [controls.tsx](controls.tsx) supplies reusable fields, choices and uploads. Its fieldsFor helper binds the editor, product panel, defaults and branding to the same input behavior. Each caller owns its state updates. [SampleInvoice.tsx](SampleInvoice.tsx) reuses the document preview. [delivery-tools.tsx](delivery-tools.tsx) provides delivery settings state.

Use [the invoice workspace](../../pages/invoices/README.md) for individual drafts, delivery and PDF output. Check a newly created draft and a previously posted document after changing defaults.

## Modules

- [Invoice branding](branding/README.md)
- [Invoice defaults](defaults/README.md)
- [Invoice email](email/README.md)
- [Online payments](payments/README.md)
- [Payment reminders](reminders/README.md)

---

[OwnBook](https://ownbook1.vercel.app/) · [Invoices](https://ownbook1.vercel.app/docs/user-guide/invoices) · [Report a problem](https://ownbook1.vercel.app/#report)
