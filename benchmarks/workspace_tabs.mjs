// Exercise real host navigation, cookies and book frames in one Chrome profile.
// Start with both tabs on the main dashboard of an isolated test installation.
import assert from "node:assert/strict";

const summary = page => page.frameLocator('iframe[src*="widget=summary"]').first();
const workspaceMenu = page => page.getByTestId("workspace-dropdown").first();

export async function checkDashboard(page, name) {
  const frame = summary(page);
  await frame.getByTitle(name, { exact: true }).waitFor();
  await frame.getByText("Bank accounts", { exact: true }).waitFor();
  // dashboard-controls.js paints the sidebar label from data-company. The
  // native dropdown's text can be hidden and still contain its old name.
  const menu = workspaceMenu(page);
  await menu.and(page.getByTitle(name, { exact: true })).waitFor();
  assert.equal(await menu.locator("[data-company]").getAttribute("data-company"), name);
  const text = await frame.locator("body").innerText();
  assert.doesNotMatch(text, /unavailable|showing saved names/i);
  return { origin: new URL(page.url()).origin, amounts: text.match(/-?\$[\d,.]+/g) };
}

export async function switchBook(page, name) {
  await workspaceMenu(page).click();
  await page.getByText("Switch or create workspace", { exact: true }).click();
  const picker = page.frameLocator('iframe[src*="widget=workspaces"]').first();
  // The sample flag is part of the button text, outside the business name.
  const escaped = name.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  await picker.locator("button.row")
    .filter({ hasText: new RegExp("^" + escaped + "(?: · Sample)?\\s*$") })
    .click();
  return checkDashboard(page, name);
}

export async function checkWorkspaceTabs(a, b, main, other) {
  assert.equal(a.context(), b.context());
  assert.notEqual(a, b);
  const primary = await checkDashboard(a, main);
  assert.ok(primary.amounts?.length);
  assert.deepEqual(await checkDashboard(b, main), primary);
  const secondary = await switchBook(a, other);
  assert.notEqual(secondary.origin, primary.origin);
  assert.ok(secondary.amounts?.length);
  assert.deepEqual(await checkDashboard(b, main), primary);
  const pair = (left, right) => Promise.all([left, right]);
  assert.deepEqual(await pair(switchBook(a, main), switchBook(b, other)), [primary, secondary]);
  await pair(a.reload(), b.reload());
  assert.deepEqual(await pair(checkDashboard(a, main), checkDashboard(b, other)), [primary, secondary]);
  await switchBook(b, main);
  assert.deepEqual(await pair(switchBook(a, other), switchBook(b, other)), [secondary, secondary]);
  await switchBook(b, main);
  await pair(a.reload(), b.reload());
  assert.deepEqual(await pair(checkDashboard(a, other), checkDashboard(b, main)), [secondary, primary]);
  console.log("PASS two Chrome tabs swap, join, separate and reload with matching book totals");
}
