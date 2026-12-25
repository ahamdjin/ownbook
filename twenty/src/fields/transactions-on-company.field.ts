import {
  defineField,
  FieldType,
  OnDeleteAction,
  RelationType,
  STANDARD_OBJECT_UNIVERSAL_IDENTIFIERS,
} from "twenty-sdk/define";
export default defineField({
  universalIdentifier: "51b3f136-61da-5d25-8417-799080e427dd",
  objectUniversalIdentifier:
    STANDARD_OBJECT_UNIVERSAL_IDENTIFIERS.company.universalIdentifier,
  type: FieldType.RELATION,
  name: "transactions",
  label: "Transactions",
  icon: "IconArrowsExchange",
  relationTargetObjectMetadataUniversalIdentifier:
    "28bb2acc-1783-58e7-8bbc-440d79bca457",
  relationTargetFieldMetadataUniversalIdentifier:
    "04dcd861-a6c8-5a13-8f55-b27292c32a72",
  universalSettings: { relationType: RelationType.ONE_TO_MANY },
});
