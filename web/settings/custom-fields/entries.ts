type Row = Record<string, any>;

// Imports keep the source label verbatim. In the book, resolve its unique
// name by ID so two same-named fields match the picker and CSV columns.
// Printed documents and locally posted values keep their original snapshots.
export function displayFields(fields: Row, definitions: Row[] = [], paper = false) {
  if (paper) return Object.values<Row>(fields).filter(field => field.print);
  const names = new Map(definitions.map(def => [def.id, def.label]));
  return Object.entries<Row>(fields).map(([id, field]) => {
    const label = field.definition != null && names.get(id);
    return label && label !== field.label ? { ...field, label } : field;
  });
}

export const rawFields = (fields: Row = {}) =>
  Object.fromEntries(Object.entries(fields).map(([key, x]) => [key, x.value]));

// A transaction can represent several source lines. Keep one result per
// definition ID without duplicating ledger postings or changing document data.
export function entriesFor({ detail }: Row): Row {
  const values: Row = { ...detail.partyFields, ...detail.custom };
  const groups = new Map<string, { location: string; field: Row }[]>();
  function collect(fields: Row | undefined, location: string) {
    for (const [key, field] of Object.entries<Row>(fields ?? {})) {
      if (typeof field?.value !== "string") continue;
      const group = groups.get(key) ?? [];
      group.push({ location, field });
      groups.set(key, group);
    }
  }
  detail.sourceLines?.forEach((line: Row, i: number) =>
    collect(line?.OwnBookFields, `Line ${i + 1}`),
  );
  detail.journalFieldLines?.forEach((line: Row, i: number) =>
    collect(line?.OwnBookFields, `Journal line ${i + 1}`),
  );
  detail.reportRows?.forEach((row: Row, i: number) =>
    collect(row.fields, `Row ${row.row ?? i + 1}`),
  );
  for (const [key, group] of groups) {
    if (Object.hasOwn(values, key)) {
      group.unshift({ location: "Document", field: values[key] });
    }
    const first = group[0].field;
    const value = group.every(({ field }) => field.value === first.value)
      ? first.value
      : group.map(({ location, field }) => `${location}: ${field.value}`).join(" | ");
    values[key] = { ...first, value, print: false };
  }
  return values;
}

export const searchFields = (a: Row) =>
  [
    ...Object.values<Row>(entriesFor(a)),
    ...(a.detail.sourceLineFields ?? []),
    ...(a.detail.journalFields ?? []),
  ].flatMap((f) => [f.label, f.value]);

export function exportFields(rows: Row[], defs: Row[]) {
  const used = new Set(rows.flatMap((a) => Object.keys(entriesFor(a))));
  const fields = defs.filter((f) => used.has(f.id));
  return {
    headers: fields.map((f) => f.label),
    values: (a: Row) => {
      const entries = entriesFor(a);
      return fields.map((f) => entries[f.id]?.value ?? "");
    },
  };
}
