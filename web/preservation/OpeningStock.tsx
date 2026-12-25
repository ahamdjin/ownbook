import React from "react";

type Stock = {
  id: string;
  name: string;
  sku: string;
  day: string;
  quantity: string;
  value: string;
  asset: string;
};

const usd = new Intl.NumberFormat("en-US", {style: "currency", currency: "USD"});

export function StockTable({rows}: {rows: Stock[]}) {
  if (!rows.length) return <p>No matching products.</p>;
  return <div className="coverage-table" role="region" aria-label="Imported stock by product" tabIndex={0}>
    <table>
      <thead>
        <tr>
          <th scope="col">Product</th><th scope="col">SKU</th>
          <th scope="col" className="right">Quantity</th>
          <th scope="col" className="right">Asset value</th>
        </tr>
      </thead>
      <tbody>
        {rows.map(item => <tr key={item.id}>
          <td>{item.name}</td><td>{item.sku || "—"}</td>
          <td className="right">{item.quantity}</td>
          <td className="right">{usd.format(Number(item.value))}</td>
        </tr>)}
      </tbody>
    </table>
  </div>;
}

export function OpeningStock({stock}: {stock: {
  day: string; rows: Stock[]; value: string; reason?: string;
}}) {
  return <details className="backup-summary archive-fields">
    <summary>Opening inventory · {stock.reason ? "Review required" :
      stock.rows.length + (stock.rows.length === 1 ? " product · " : " products · ") + usd.format(Number(stock.value))}</summary>
    {stock.reason ? <p>{stock.reason} The archive keeps the original records. No opening quantities will be imported.</p> :
      <>
        <p>As of {stock.day}, quantities match the QuickBooks product list and values match the closing trial balance.
          The new book keeps this snapshot separately. No extra journal entry is needed.</p>
        <StockTable rows={stock.rows}/>
      </>}
  </details>;
}
