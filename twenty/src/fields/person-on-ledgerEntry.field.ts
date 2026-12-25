import {
  defineField,
  FieldType,
  OnDeleteAction,
  RelationType,
  STANDARD_OBJECT_UNIVERSAL_IDENTIFIERS,
} from "twenty-sdk/define";
export default defineField({
  universalIdentifier: "ef6d67db-43a3-589d-b02f-a4c9d5e8d91c",
  objectUniversalIdentifier: "28bb2acc-1783-58e7-8bbc-440d79bca457",
  type: FieldType.RELATION,
  name: "person",
  label: "Person",
  icon: "IconUser",
  relationTargetObjectMetadataUniversalIdentifier:
    STANDARD_OBJECT_UNIVERSAL_IDENTIFIERS.person.universalIdentifier,
  relationTargetFieldMetadataUniversalIdentifier:
    "a1f9c8d6-b1cf-55f3-af10-10677c9f4ce1",
  universalSettings: {
    relationType: RelationType.MANY_TO_ONE,
    onDelete: OnDeleteAction.SET_NULL,
    joinColumnName: "personId",
  },
});
