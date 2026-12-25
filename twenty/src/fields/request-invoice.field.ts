import {
  defineField,
  FieldType,
  STANDARD_OBJECT_UNIVERSAL_IDENTIFIERS,
} from "twenty-sdk/define";
export default defineField({
  universalIdentifier: "ad491a8d-5e84-4f1a-aea8-64c1146baee9",
  objectUniversalIdentifier:
    STANDARD_OBJECT_UNIVERSAL_IDENTIFIERS.opportunity.universalIdentifier,
  type: FieldType.BOOLEAN,
  name: "requestInvoiceDraft",
  label: "Request invoice draft",
  description:
    "Prepare one local invoice draft for this opportunity. Review the draft in Accounting before posting.",
  icon: "IconFileInvoice",
  defaultValue: false,
});
