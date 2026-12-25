import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync, existsSync } from "node:fs";
import { withBookSettings } from "./navigation.mjs";
const root = new URL("../../web/settings/", import.meta.url);
const pages = JSON.parse(readFileSync(new URL("pages.json", root)));
const base = [
  { label: "User", items: [{ path: "profile" }] },
  {
    label: "Workspace",
    items: ["general", "objects", "layout", "developers"].map((path) => ({
      path,
    })),
  },
  { label: "Other", items: [{ path: "admin-panel" }] },
];
test("unique page folders in the real drawer, no submenu gateway", () => {
  const groups = withBookSettings(base, pages);
  assert.deepEqual(
    groups.map((s) => s.label),
    ["Setup", "User", "Workspace", "Data & layout", "Invoicing", "Connections", "Other"],
  );
  const paths = groups.flatMap((section) => section.items.map((i) => i.path));
  assert.deepEqual(paths.slice(0, 2), ["import-data", "getting-started"]);
  assert.equal(new Set(paths).size, paths.length);
  assert.equal(paths.includes("accounting"), false);
  for (const p of pages) {
    assert.ok(paths.includes(p.path), p.path);
    const folder = p.path === "import-data" ? "../pages/import-data" : p.path;
    assert.ok(existsSync(new URL(folder + "/index.tsx", root)), p.path);
    assert.ok(existsSync(new URL(folder + "/README.md", root)), p.path);
    if (p.after)
      assert.equal(paths.indexOf(p.path), paths.indexOf(p.after) + 1);
  }
  assert.equal(base[1].items.length, 4);
});
test("honor hidden native destinations", () => {
  const hidden = structuredClone(base);
  hidden[1].items[0].isHidden = true;
  hidden[2].items[0].isHidden = true;
  const paths = withBookSettings(hidden, pages).flatMap((s) =>
    s.items.map((i) => i.path),
  );
  for (const p of pages) assert.ok(!paths.includes(p.path), p.path);
});

test("keep unknown settings and skip empty groups", () => {
  const limited = structuredClone(base);
  limited[1].items = [
    { path: "general" },
    { path: "developers", isHidden: true },
    { path: "extra" },
  ];
  const groups = withBookSettings(limited, pages);
  assert.deepEqual(
    groups.map((s) => s.label),
    ["Setup", "User", "Workspace", "Invoicing", "Other"],
  );
  assert.ok(groups[2].items.some((item) => item.path === "extra"));
  assert.ok(
    !groups
      .flatMap((s) => s.items)
      .some((item) => item.path === "book-api-keys"),
  );
});
