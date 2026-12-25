// Browser-only display fixtures for lists without rows in Northstar Studio.
// Intercept list reads, never create records or replace nonempty results.
import { randomUUID } from "node:crypto";

const money = (cents) => ({
  __typename: "Currency",
  currencyCode: "USD",
  amountMicros: String(cents * 10000),
});
const day = "2026-12-01";
const amount = money(12345);
const form = (entryKind) => ({
  name: entryKind + "-001",
  entryKind,
  entryDay: day,
  amount: {
    ...money(entryKind === "PurchaseOrder" ? -12345 : 12345),
    currencyCode: "EUR",
  },
  partyName: "Sample company",
  recordState: "Open",
  reference: "001",
});
export const samples = {
  "bill-payments": [
    "transactions",
    [
      {
        name: "PAY-001",
        entryKind: "Payment",
        transactionTitle: "Sample vendor",
        entryDay: day,
        amount: money(-12345),
        memo: "Payment",
        paymentState: "Posted",
      },
    ],
    ["−$123.45"],
  ],
  estimates: ["ledgerSourceForms", [form("Estimate")], ["+€123.45"]],
  "purchase-orders": [
    "ledgerSourceForms",
    [form("PurchaseOrder")],
    ["−€123.45"],
  ],
  "estimates-and-orders": [
    "ledgerSourceForms",
    [form("PurchaseOrder"), form("Estimate")],
    ["−€123.45", "+€123.45"],
  ],
  planning: [
    "ledgerPlans",
    [
      {
        name: "Monthly",
        amount,
        planKind: "Budget",
        periodLabel: "December",
        recordState: "Open",
      },
    ],
    ["+$123.45"],
  ],
  portfolio: [
    "ledgerHoldings",
    [
      {
        name: "Sample holding",
        holdingKind: "Stock",
        quantity: 1,
        quotedDay: day,
        amount,
        basis: money(13000),
        gain: money(-655),
      },
    ],
    ["+$123.45", "+$130.00", "−$6.55"],
  ],
  "employees-and-time": [
    "ledgerWorkRecords",
    [
      {
        name: "Sample worker",
        entryKind: "Time",
        entryDay: day,
        partyName: "Sample customer",
        duration: 3600,
        recordState: "Approved",
      },
    ],
    [],
  ],
  "opening-inventory": [
    "ledgerStockItems",
    [
      {
        name: "Sample product",
        sku: "001",
        entryDay: day,
        quantity: 1,
        amount,
      },
    ],
    ["+$123.45"],
  ],
};
export async function addSamples(page, origin) {
  await page.route("**/api/books/*?native=true", async (route) => {
    if (!page.url().endsWith("/portfolio")) return route.continue();
    const response = await route.fetch();
    const book = await response.json();
    if (book.holdings.length === 0)
      book.holdings = [
        { id: 1, kind: "Security", cost: 13000, value: 12345, gain: -655 },
      ];
    return route.fulfill({ response, json: book });
  });
  await page.route(origin + "/graphql", async (route) => {
    const request = route.request();
    const slug = new URL(page.url()).pathname.split("/").pop();
    const spec = samples[slug];
    if (!spec || request.method() !== "POST") return route.continue();
    const [collection, rows] = spec;
    const { query } = request.postDataJSON();
    if (
      !query?.startsWith("query FindMany") ||
      !query.includes(collection + "(")
    )
      return route.continue();
    const response = await route.fetch();
    const body = await response.json();
    const result = body.data?.[collection];
    if (result?.totalCount === 0 && result.edges?.length === 0) {
      const type = result.__typename.replace(/Connection$/, "");
      result.edges = rows.map((fields, i) => ({
        __typename: type + "Edge",
        cursor: String(i + 1),
        node: {
          __typename: type,
          id: randomUUID(),
          createdAt: day + "T00:00:00Z",
          updatedAt: day + "T00:00:00Z",
          deletedAt: null,
          position: i + 1,
          ...fields,
        },
      }));
      result.totalCount = rows.length;
      result.pageInfo.startCursor = "1";
      result.pageInfo.endCursor = String(rows.length);
    }
    return route.fulfill({ response, json: body });
  });
}
