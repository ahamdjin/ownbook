import {
  defineField,
  FieldType,
  OnDeleteAction,
  RelationType,
  STANDARD_OBJECT_UNIVERSAL_IDENTIFIERS,
} from "twenty-sdk/define";
export default defineField({
  universalIdentifier: "c9f726b4-04b5-4606-9286-b32122e716d6",
  objectUniversalIdentifier: "28bb2acc-1783-58e7-8bbc-440d79bca457",
  type: FieldType.RELATION,
  name: "opportunity",
  label: "Opportunity",
  icon: "IconTarget",
  relationTargetObjectMetadataUniversalIdentifier:
    STANDARD_OBJECT_UNIVERSAL_IDENTIFIERS.opportunity.universalIdentifier,
  relationTargetFieldMetadataUniversalIdentifier:
    "875c722f-503f-4b9f-bdda-9f38343c54c5",
  universalSettings: {
    relationType: RelationType.MANY_TO_ONE,
    onDelete: OnDeleteAction.SET_NULL,
    joinColumnName: "opportunityId",
  },
});
