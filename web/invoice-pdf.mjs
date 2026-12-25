// Render the customer-facing print view without loading third-party resources.
import { chromium } from "playwright-core";
const [url] = process.argv.slice(2);
const { origin, hostname, protocol } = new URL(url);
if (hostname !== "127.0.0.1" || protocol !== "http:")
  throw Error("Local invoices only");
const browser = await chromium.launch({ channel: "chrome", headless: true });
try {
  const page = await browser.newPage({ serviceWorkers: "block" });
  page.setDefaultTimeout(15000);
  await page.route("**/*", (route) =>
    new URL(route.request().url()).origin === origin
      ? route.continue()
      : route.abort(),
  );
  await page.goto(url);
  await page.locator("main.inv-print .invoice-paper").waitFor();
  await page.evaluate(async () => {
    await document.fonts.ready;
    await Promise.all(Array.from(document.images, (img) => img.decode()));
  });
  process.stdout.write(
    await page.pdf({ format: "Letter", printBackground: true }),
  );
} finally {
  await browser.close();
}
