// Mirrors product_price_problem in backend utils/validators.py.
// Products sold through a plan or a meter may stay at 0: the plan or the
// meter's rate is what the customer pays. Everything else needs a price.
const PLAN_PRICED_TYPES = new Set(["subscription", "usage"]);
export const MAX_PRODUCT_PRICE = 999999999999.99;

export function productPriceError(product) {
  const raw = product?.default_price;
  const blank = raw === "" || raw === null || raw === undefined;
  const price = blank ? 0 : Number(raw);
  if (!Number.isFinite(price)) return "Enter a valid price.";
  if (price < 0) return "Price cannot be negative.";
  if (price > MAX_PRODUCT_PRICE) return "Price is too large.";
  if (PLAN_PRICED_TYPES.has(product?.product_type)) return null;
  return price > 0 ? null : "Price must be greater than 0.";
}
