import { defineObject, defineView, FieldType } from "twenty-sdk/define";
import lists from "./lists.json";

// Stable IDs depend on an explicit key, never on the order of files or fields.
const keys: Record<string, number> = {
  Schedule: 1,
  BankLine: 2,
  ReconciliationLine: 3,
  Report: 4,
  Plan: 5,
  Holding: 6,
  SourceForm: 7,
  WorkRecord: 8,
  StockItem: 9,
  ImportRecord: 10,
};
const fields = [
  "name",
  "entryKind",
  "frequency",
  "nextDay",
  "recordState",
  "entryDay",
  "bankName",
  "partyName",
  "amount",
  "balance",
  "reportGroup",
  "dateBasis",
  "planKind",
  "periodLabel",
  "holdingKind",
  "quantity",
  "quotedDay",
  "basis",
  "gain",
  "reference",
  "duration",
  "sku",
  "bankDescription", "spent", "received", "category",
];
function schema(slug: keyof typeof lists) {
  const [key, title, icon, columns] = lists[slug] as [
    string,
    string,
    string,
    string[],
  ];
  const id = (n: number) =>
    "e71916fc-742d-4a36-bd73-" + String(300000000000 + keys[key] * 1000 + n);
  const nameSingular = "ledger" + key;
  const metadata = columns.map((col, i) => {
    const [name, label, format = "TEXT"] = (i ? col : "name:" + col).split(":");
    const index = fields.indexOf(name);
    if (index < 0 || !keys[key])
      throw Error("Unregistered ledger field " + name);
    const field = { name, label, universalIdentifier: id(10 + index) };
    if (format === "DATE")
      return {
        ...field,
        icon: "IconCalendar",
        type: FieldType.DATE as const,
        isNullable: true,
        defaultValue: null,
      };
    if (format === "CURRENCY")
      return {
        ...field,
        icon: "IconCurrencyDollar",
        type: FieldType.CURRENCY as const,
        universalSettings: { format: "full" as const, decimals: 2 },
        isNullable: true,
        defaultValue: null,
      };
    if (format === "NUMBER")
      return {
        ...field,
        icon: "IconNumber",
        type: FieldType.NUMBER as const,
        isNullable: true,
        defaultValue: null,
      };
    return {
      ...field,
      icon: i ? "IconTextCaption" : icon,
      type: FieldType.TEXT as const,
    };
  });
  return { id, metadata, nameSingular, title, icon, key };
}
export function objectFor(slug: keyof typeof lists) {
  const { id, metadata, nameSingular, title, icon, key } = schema(slug);
  return {
    universalIdentifier: id(0),
    nameSingular,
    namePlural: nameSingular + "s",
    labelSingular:
      "Ledger " + key.replace(/([a-z])([A-Z])/g, "$1 $2").toLowerCase(),
    labelPlural: title,
    description:
      "Read-only accounting view. Use the accounting actions to make changes.",
    icon,
    color: "gray",
    isUICreatable: false,
    isUIEditable: false,
    isSearchable: false,
    labelIdentifierFieldMetadataUniversalIdentifier:
      metadata[0].universalIdentifier,
    fields: metadata,
  } satisfies Parameters<typeof defineObject>[0];
}
export function viewFor(slug: keyof typeof lists) {
  const { id, metadata, title, icon, key } = schema(slug);
  // SDK validation needs the label first. Apply columns.json once installed.
  return {
    universalIdentifier: id(1),
    name: title,
    icon,
    position: 1,
    objectUniversalIdentifier: id(0),
    fields: metadata.map((f, i) => ({
      universalIdentifier: id(100 + fields.indexOf(f.name)),
      fieldMetadataUniversalIdentifier: f.universalIdentifier,
      position: i,
      isVisible: true,
      size: i ? 150 : 200,
    })),
  } satisfies Parameters<typeof defineView>[0];
}
