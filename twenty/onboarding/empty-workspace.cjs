// Run before dist/main in the disposable Twenty 2.70.0 server container.
// Skip only the example-record phase. Keep schema, owner, permissions and apps.
{
  const fs = require("node:fs");
  const path = "dist/engine/core-modules/workspace/services/workspace.service.js";
  const digest = text => require("node:crypto").createHash("sha256").update(text).digest("hex");
  const original = "ab797fd301054da0686c9e660c16b0b1ea7236cb677363614154ae413525ce2e";
  const empty = "d206d5cdc44af2040dcbad205b75bae2f96f671e48c8afd2cf6a4a9f18e0d04f";
  const source = fs.readFileSync(path, "utf8");
  if (digest(source) !== empty) {
    const call = `await this.prefillCreatedWorkspaceRecords({
                workspaceId: workspace.id,
                schemaName: (0, _getworkspaceschemanameutil.getWorkspaceSchemaName)(workspace.id)
            });`;
    const updated = source.replace(call, "/* OwnBook starts empty. */");
    if (digest(source) !== original || digest(updated) !== empty) {
      throw Error("Review workspace initialization before upgrading Twenty.");
    }
    fs.writeFileSync(path + ".next", updated);
    fs.renameSync(path + ".next", path);
  }
}
