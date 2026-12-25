import {
  defineField,
  FieldType,
  OnDeleteAction,
  RelationType,
  STANDARD_OBJECT_UNIVERSAL_IDENTIFIERS,
} from "twenty-sdk/define";
export default defineField({
  universalIdentifier: "875c722f-503f-4b9f-bdda-9f38343c54c5",
  objectUniversalIdentifier:
    STANDARD_OBJECT_UNIVERSAL_IDENTIFIERS.opportunity.universalIdentifier,
  type: FieldType.RELATION,
  name: "transactions",
  label: "Transactions",
  icon: "IconArrowsExchange",
  relationTargetObjectMetadataUniversalIdentifier:
    "28bb2acc-1783-58e7-8bbc-440d79bca457",
  relationTargetFieldMetadataUniversalIdentifier:
    "c9f726b4-04b5-4606-9286-b32122e716d6",
  universalSettings: { relationType: RelationType.ONE_TO_MANY },
});
