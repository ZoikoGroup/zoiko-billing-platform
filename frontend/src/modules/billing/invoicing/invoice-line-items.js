// Line-item helpers for the Create Invoice wizard (pure, no React).
//
// The backend (CalculationService) stays the source of truth for persisted
// totals; withLineFinancials only drives the wizard's live preview.

// Recomputes a line's discount/tax/total preview from its inputs.
export function withLineFinancials(item) {
  const qty = Number(item.quantity) || 0;
  const price = Number(item.unit_price) || 0;
  const discPct = Number(item.discount_percentage) || 0;
  const taxPct = Number(item.tax_percentage) || 0;
  const subtotal = qty * price;
  const discountAmt = (subtotal * discPct) / 100;
  const taxable = subtotal - discountAmt;
  const taxAmt = (taxable * taxPct) / 100;
  return { ...item, discount_amount: discountAmt, tax_amount: taxAmt, total: taxable + taxAmt };
}

const num = (v) => {
  const n = Number(v);
  return Number.isFinite(n) ? n : 0;
};

// Two lines are identical when they point at the same catalogue product (by id,
// never by name) AND every financially relevant attribute matches. Manual lines (no product_id) are never auto-merged:
// two free-text lines with the same words are not provably the same item.
export function canMergeLines(a, b) {
  if (!a?.product_id || !b?.product_id) return false;
  if (String(a.product_id) !== String(b.product_id)) return false;
  return (
    num(a.unit_price) === num(b.unit_price)
    && num(a.discount_percentage) === num(b.discount_percentage)
    && num(a.tax_percentage) === num(b.tax_percentage)
    && Boolean(a.is_tax_inclusive) === Boolean(b.is_tax_inclusive)
    && (a.pricing_plan_id ?? null) === (b.pricing_plan_id ?? null)
    && (a.price_source ?? null) === (b.price_source ?? null)
    && (a.original_currency ?? "") === (b.original_currency ?? "")
    && num(a.exchange_rate || 1) === num(b.exchange_rate || 1)
    && (a.description ?? "") === (b.description ?? "")
  );
}

// The row an added product belongs to: an identical one if there is one, else
// the first row of the same product, or -1.
function mergeTarget(rows, line) {
  const identical = rows.findIndex((row) => canMergeLines(row, line));
  if (identical !== -1 || !line?.product_id) return identical;
  return rows.findIndex((row) => row.product_id && String(row.product_id) === String(line.product_id));
}

// Appends `incoming` lines to `existing`. A product is on the invoice once
// (BUG-31): adding it again raises the quantity of its row, which keeps its own
// price, discount, tax and description, including any the user edited.
// Returns a new array; never mutates its inputs.
export function mergeLineItems(existing, incoming) {
  const result = existing.map((item) => ({ ...item }));
  for (const line of incoming) {
    const idx = mergeTarget(result, line);
    if (idx === -1) {
      result.push({ ...line });
    } else {
      // toFixed guards against 0.1 + 0.2 style drift on fractional quantities.
      const quantity = Number((num(result[idx].quantity) + num(line.quantity || 1)).toFixed(6));
      result[idx] = withLineFinancials({ ...result[idx], quantity });
    }
  }
  return result;
}
