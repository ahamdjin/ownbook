# Custom fields

Open `/settings/custom-fields` in Twenty.

FieldManager manages field definitions and PDF visibility. It also serves the inline workflow when editing a document. [definitions.ts](definitions.ts) reads fieldScopes from the [workspace registry](../../../twenty/workspace.json). The host accepts those same keys from book frames. The [workspace tests](../../../tests/test_shared_workspace.py) check every key against the book writer. Imported types outside that set retain their saved values. [values.tsx](values.tsx) supplies FieldInputs, FieldValues, preview and contact reset logic. Changes use the customField action. Check saved values in a reopened invoice, its PDF and a CSV export.

[Source](index.tsx)

[entries.ts](entries.ts) resolves saved definition IDs for transaction columns, search, filters, grouping and CSV. Source lines, journal lines and report rows stay on the original transaction. Different values under one ID retain their source positions in one cell, so no posting is multiplied. Document editors and PDF rendering continue to use the saved document snapshot.

Use `displayFields` for internal details and pass the book's definitions to `FieldValues`. Imported document, contact, item and report values can share a source label. Match the saved field key to the book definition so each has the same name as its report column. Preserve source labels in storage. Printed documents use the label and visibility saved at posting, even after renaming or deactivation.

---

[OwnBook](https://ownbook1.vercel.app/) · [User guide](https://ownbook1.vercel.app/docs/user-guide/introduction) · [Report a problem](https://ownbook1.vercel.app/#report)
