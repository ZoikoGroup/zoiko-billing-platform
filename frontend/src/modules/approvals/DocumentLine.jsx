import { money } from "./approvalsUi";

const BASIS = { from_invoice: "Tax taken from the original invoice", typed: "Tax typed by the person who asked" };

/** "against INV/2026/00002 · GBP 100.00 + VAT GBP 20.00 = GBP 120.00", and where the tax comes from (item 98). */
export function documentText(doc) {
  if (!doc) return "";
  const m = (v) => money(v, doc.currency);
  const sum = doc.net != null && doc.tax != null ? `${m(doc.net)} + ${doc.tax_name || "tax"} ${m(doc.tax)} = ${m(doc.total)}` : m(doc.total);
  return [doc.invoice_number ? `against ${doc.invoice_number}` : null, sum].filter(Boolean).join(" · ");
}

export default function DocumentLine({ item, className = "" }) {
  if (!item.document) return null;
  const basis = BASIS[item.document.tax_basis];
  return (
    <div data-testid="approval-document" className={className}>
      <p className="break-words text-xs font-medium text-slate-800">{documentText(item.document)}</p>
      {basis ? <p className="text-xs text-slate-600">{basis}</p> : null}
      {item.document.customer_note ? <p className="break-words text-xs text-slate-600">Note to customer: {item.document.customer_note}</p> : null}
    </div>
  );
}
