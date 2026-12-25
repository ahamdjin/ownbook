import policy from "../../preservation/import_limits.json";

export const uploadLimit = `Up to ${policy.files} files, ${policy.mib} MiB total`;
export const exceedsLimit = (files: File[]) =>
  files.length > policy.files ||
  files.reduce((total, file) => total + file.size, 0) > policy.mib * 1024 ** 2;
