import { defineObject, FieldType } from "twenty-sdk/define";
export default defineObject({
  universalIdentifier: "aea28562-0960-5fbd-a37b-1e3695744302",
  nameSingular: "ledgerAccount",
  namePlural: "ledgerAccounts",
  labelSingular: "Ledger account",
  labelPlural: "Ledger accounts",
  description:
    "Read-only accounting records. Use Sales & expenses to post or correct transactions.",
  icon: "IconListTree",
  color: "gray",
  isUICreatable: false,
  isUIEditable: false,
  isSearchable: true,
  labelIdentifierFieldMetadataUniversalIdentifier:
    "bf29fe7f-24f3-5a8f-9015-0208f88ffdb6",
  fields: [
    {
      universalIdentifier: "bf29fe7f-24f3-5a8f-9015-0208f88ffdb6",
      name: "name",
      label: "Account",
      type: FieldType.TEXT,
      icon: "IconBook",
    },
    {
      universalIdentifier: "8394b1fc-20d2-5ddf-8161-4b362698a87d",
      name: "accountGroup",
      label: "Group",
      type: FieldType.TEXT,
      icon: "IconCategory",
    },
    {
      universalIdentifier: "8bb5b79d-686f-5fbe-a49f-3ed007136e84",
      name: "accountType",
      label: "Type",
      type: FieldType.TEXT,
      icon: "IconList",
    },
    {
      universalIdentifier: "9621f62a-9445-5371-a094-f848d2c9d638",
      name: "balance",
      label: "Balance",
      type: FieldType.CURRENCY,
      universalSettings: { format: "full" as const, decimals: 2 },
      icon: "IconCurrencyDollar",
      isNullable: true,
      defaultValue: null,
    },
    {
      universalIdentifier: "ebdecdb2-7bda-5f30-9e40-3b6d232e80e1",
      name: "bookName",
      label: "Book",
      type: FieldType.TEXT,
      icon: "IconBooks",
    },
  ],
});
