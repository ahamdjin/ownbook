import {
  defineField,
  FieldType,
  OnDeleteAction,
  RelationType,
  STANDARD_OBJECT_UNIVERSAL_IDENTIFIERS,
} from "twenty-sdk/define";
export default defineField({
  universalIdentifier: "04dcd861-a6c8-5a13-8f55-b27292c32a72",
  objectUniversalIdentifier: "28bb2acc-1783-58e7-8bbc-440d79bca457",
  type: FieldType.RELATION,
  name: "company",
  label: "Company",
  icon: "IconBuilding",
  relationTargetObjectMetadataUniversalIdentifier:
    STANDARD_OBJECT_UNIVERSAL_IDENTIFIERS.company.universalIdentifier,
  relationTargetFieldMetadataUniversalIdentifier:
    "51b3f136-61da-5d25-8417-799080e427dd",
  universalSettings: {
    relationType: RelationType.MANY_TO_ONE,
    onDelete: OnDeleteAction.SET_NULL,
    joinColumnName: "companyId",
  },
});
