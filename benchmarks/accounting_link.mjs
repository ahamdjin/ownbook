import { registry } from "./workspace_source.mjs";

// Exercise the installed drawer with the same tab assignments as the installer.
const groups = Object.fromEntries(Object.values(registry.folders)
  .filter(folder => folder.slugs).map(folder => [folder.name, folder.slugs]));
export async function accountingLink(page, slug) {
  const link = page.locator('a[href="/accounting/' + slug + '"]').first();
  const group = Object.keys(groups).find((name) => groups[name].includes(slug));
  if (group) {
    const folder = page
      .locator("button.navigation-drawer-item[aria-expanded]")
      .filter({ hasText: group })
      .first();
    await folder.waitFor();
    if (!(await link.isVisible())) await folder.click();
  }
  await link.waitFor();
  return link;
}

export async function openWorkflow(page, slug) {
  await (await accountingLink(page, slug)).click();
  await page.waitForURL((url) => url.pathname === "/accounting/" + slug);
  const frame = page.frameLocator(
    'iframe[data-document-tools="summary"][data-section="' + slug + '"]',
  );
  await frame.locator(".document-tools").waitFor();
  if (!["sales-and-expenses", "invoices", "bills"].includes(slug)) {
    if (slug !== "import-data")
      await frame.locator('[aria-controls="accounting-workflow"]').click();
    await frame.locator("#accounting-workflow").waitFor();
  }
}
