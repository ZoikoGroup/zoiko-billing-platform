import { useState, useEffect, useCallback } from "react";
import { DollarSign, RefreshCw, Search } from "lucide-react";
import HRPage from "../../../components/HRPage";
import { taxMappingApi, taxApi, productApi } from "../../../service/billingService";
import { extractArray } from "../../../utils/billing-helpers";
import { Spinner, EmptyState, ErrorState } from "../../../components/billing-shared";

// Tax Pricing: which tax rate a product (or every product in a category) gets
// when "Auto-calculate tax" fills in a line's rate. Lookup order, same as the
// invoice and quote forms use:
//   1. the product's own tax rate, 2. the rate mapped to the product,
//   3. the rate mapped to its category, 4. the organization's default rate.

const SOURCE_LABEL = {
  product: "Product's own rate",
  product_mapping: "Mapped to this product",
  category_mapping: "Mapped to its category",
  org_default: "Default tax rate",
  none: "No rate (add a default rate)",
};

export default function TaxPricingPage() {
  const [rows, setRows] = useState([]);
  const [rates, setRates] = useState([]);
  const [categories, setCategories] = useState([]);
  const [mappings, setMappings] = useState([]);
  const [search, setSearch] = useState("");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [savingKey, setSavingKey] = useState(null);

  const load = useCallback(async () => {
    try {
      setError(null);
      const [eff, rateRes, catRes, mapRes] = await Promise.all([
        taxMappingApi.effective({ search: search || undefined, per_page: 200 }),
        taxApi.list({ is_active: true, per_page: 200 }),
        productApi.listCategories({ per_page: 200 }),
        taxMappingApi.list(),
      ]);
      setRows(extractArray(eff));
      setRates(extractArray(rateRes));
      setCategories(extractArray(catRes));
      setMappings(Array.isArray(mapRes) ? mapRes : extractArray(mapRes));
    } catch (e) {
      setError(e.message || "Failed to load tax pricing");
    } finally {
      setLoading(false);
    }
  }, [search]);

  useEffect(() => { setLoading(true); load(); }, [load]);

  const mappedRate = (key, id) => mappings.find((m) => m[key] === id)?.tax_rate_id || "";

  const setMapping = async (target, taxRateId) => {
    const key = target.product_id ? `p${target.product_id}` : `c${target.category_id}`;
    setSavingKey(key);
    try {
      await taxMappingApi.set({ ...target, tax_rate_id: taxRateId ? Number(taxRateId) : null });
      await load();
    } catch (e) {
      setError(e.message || "Failed to save the mapping");
    } finally {
      setSavingKey(null);
    }
  };

  const RateSelect = ({ value, onChange, label, disabled, emptyLabel }) => (
    <select aria-label={label} value={value} disabled={disabled} onChange={(e) => onChange(e.target.value)}
      className="border border-slate-300 rounded-lg px-2 py-1.5 text-sm bg-white max-w-56">
      <option value="">{emptyLabel}</option>
      {rates.map((r) => <option key={r.id} value={r.id}>{r.name} ({Number(r.rate)}%)</option>)}
    </select>
  );

  return (
    <HRPage title="Tax Pricing" icon={DollarSign}>
      <div className="space-y-6">
        <p className="text-sm text-slate-600" data-testid="tax-pricing-intro">
          Choose which tax rate each product, or every product in a category, gets when <b>Auto-calculate tax</b> is on
          (Billing Configuration → Tax). A rate typed on a product wins, then a product mapping, then its category's
          mapping, then the Default Tax Rate. Rates themselves are managed under{" "}
          <a href="/billing/tax" className="text-brand-700 underline">Tax Rates</a>.
        </p>
        {error && <ErrorState message={error} onRetry={load} />}

        <section className="bg-white rounded-3xl border border-slate-200 p-5">
          <h2 className="text-base font-semibold text-slate-900 mb-3">Categories</h2>
          {categories.length === 0 ? (
            <p className="text-sm text-slate-500">No product categories yet.</p>
          ) : (
            <ul className="divide-y divide-slate-100">
              {categories.map((c) => (
                <li key={c.id} className="flex flex-wrap items-center justify-between gap-2 py-2 text-sm">
                  <span className="font-medium text-slate-800">{c.name}</span>
                  <RateSelect label={`Tax rate for category ${c.name}`} emptyLabel="Default tax rate"
                    value={mappedRate("category_id", c.id)} disabled={savingKey === `c${c.id}`}
                    onChange={(v) => setMapping({ category_id: c.id }, v)} />
                </li>
              ))}
            </ul>
          )}
        </section>

        <section className="bg-white rounded-3xl border border-slate-200 p-5">
          <div className="flex flex-wrap items-center justify-between gap-2 mb-3">
            <h2 className="text-base font-semibold text-slate-900">Which rate each product gets</h2>
            <div className="flex items-center gap-2">
              <div className="relative">
                <Search className="absolute left-3 top-1/2 -translate-y-1/2 h-4 w-4 text-slate-500" />
                <input className="pl-9 pr-3 py-2 border rounded-lg text-sm w-48" placeholder="Search products..." aria-label="Search products"
                  value={search} onChange={(e) => setSearch(e.target.value)} />
              </div>
              <button onClick={load} className="p-2 border rounded-lg hover:bg-slate-50" aria-label="Refresh" title="Refresh"><RefreshCw size={16} /></button>
            </div>
          </div>
          {loading ? <Spinner /> : rows.length === 0 ? (
            <EmptyState icon={DollarSign} title="No products" message="Products appear here once they are created." />
          ) : (
            <div className="overflow-x-auto">
              <table className="min-w-full text-sm">
                <thead>
                  <tr className="text-left text-xs uppercase tracking-wide text-slate-500">
                    <th className="py-2 pr-4">Product</th>
                    <th className="py-2 pr-4">Rate it gets</th>
                    <th className="py-2 pr-4">Why</th>
                    <th className="py-2">Map to a rate</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {rows.map((r) => (
                    <tr key={r.product_id} data-testid={`product-row-${r.product_id}`}>
                      <td className="py-2 pr-4"><div className="font-medium text-slate-800">{r.name}</div><div className="text-xs text-slate-500">{r.code}</div></td>
                      <td className="py-2 pr-4 font-medium">{r.source === "none" ? "—" : `${r.tax_percentage}%`}</td>
                      <td className="py-2 pr-4 text-slate-600">{SOURCE_LABEL[r.source] || r.source}</td>
                      <td className="py-2">
                        <RateSelect label={`Tax rate for ${r.name}`} emptyLabel="Category / default"
                          value={mappedRate("product_id", r.product_id)} disabled={savingKey === `p${r.product_id}` || r.source === "product"}
                          onChange={(v) => setMapping({ product_id: r.product_id }, v)} />
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </section>
      </div>
    </HRPage>
  );
}
