import { useEffect, useState } from "react";
import { productApi } from "../../../service/billingService";
import { plainRate } from "../../../utils/rateFormat";

/* Items 322 and 323: what the product page says about tax. Where the company that sells it is on automatic tax, or asked to move, the
 * tax code and its published rate are shown instead of the typed rate. */

/** GET /products/{id}/tax-info; null until it is read, or when it can't be (the page then shows the product's own values only). */
export function useProductTaxInfo(product) {
  const [info, setInfo] = useState(null);
  useEffect(() => {
    let off = false;
    if (!product?.id) return undefined;
    Promise.resolve().then(() => productApi.taxInfo(product.id)).then((r) => { if (!off) setInfo(r || null); }).catch(() => {});
    return () => { off = true; };
  }, [product]);
  return info;
}

const Fact = ({ label, children, wide }) => (
  <div className={wide ? "col-span-2" : undefined}>
    <p className="text-xs text-slate-500 uppercase tracking-wider">{label}</p>
    <p className="text-sm font-medium text-slate-900 mt-1">{children}</p>
  </div>
);

export function TaxFacts({ product, info }) {
  const auto = info?.automatic_tax;
  const typed = `${plainRate(product.tax_percentage) || "0"}%`;
  return (
    <>
      {auto && <Fact label="Tax" wide><span data-testid="automatic-tax">{auto.text}</span>{!auto.started && <span className="block text-xs font-normal text-slate-600">Used from the day {auto.company} moves to automatic tax.</span>}</Fact>}
      {!auto && <Fact label="Tax Rate">{typed}</Fact>}
      {auto && info.manual_rate_used && <Fact label="Tax rate for companies on manual tax">{typed}</Fact>}
      <Fact label="Price includes tax">{product.tax_inclusive ? "Yes" : "No"}</Fact>
    </>
  );
}

export function PriceSettingWarning({ product, info }) {
  if (!info?.price_includes_tax_differs) return null;
  return (
    <p role="note" data-testid="price-setting-warning" className="mb-6 rounded-xl border border-amber-200 bg-amber-50 px-4 py-3 text-sm text-amber-900">
      This product&apos;s price {product.tax_inclusive ? "includes tax" : "does not include tax"}, but your organization&apos;s setting for new items is that prices {info.price_includes_tax_default ? "include tax" : "do not include tax"}. Check that this is what you want.
    </p>
  );
}
