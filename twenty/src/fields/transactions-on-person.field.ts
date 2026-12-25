import {
  defineField,
  FieldType,
  OnDeleteAction,
  RelationType,
  STANDARD_OBJECT_UNIVERSAL_IDENTIFIERS,
} from "twenty-sdk/define";
export default defineField({
  universalIdentifier: "a1f9c8d6-b1cf-55f3-af10-10677c9f4ce1",
  objectUniversalIdentifier:
    STANDARD_OBJECT_UNIVERSAL_IDENTIFIERS.person.universalIdentifier,
  type: FieldType.RELATION,
  name: "transactions",
  label: "Transactions",
  icon: "IconArrowsExchange",
  relationTargetObjectMetadataUniversalIdentifier:
    "28bb2acc-1783-58e7-8bbc-440d79bca457",
  relationTargetFieldMetadataUniversalIdentifier:
    "ef6d67db-43a3-589d-b02f-a4c9d5e8d91c",
  universalSettings: { relationType: RelationType.ONE_TO_MANY },
});
