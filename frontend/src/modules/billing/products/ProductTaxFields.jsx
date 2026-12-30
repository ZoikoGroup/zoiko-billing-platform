import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import FullLabelSelect from "../../../components/FullLabelSelect";
import { getCurrencyForCountry } from "../../../utils/currency";
import { regimeIs } from "../../tax-governance/regime";
import { listClassifications, listSetupTaxCodes, proposeClassification } from "../../tax-governance/governanceService";
import { sellerLabel, hasChoice } from "../tax/seller-entity-picker";

/* Tax fields of the product form (28 Dec 2026, items 72 and 82). A company on governed tax takes VAT from the product's
 * approved tax code; the typed rate and the free-text group are only for companies on manual tax and never change the code.
 * The code is a request: a Finance Approver approves it, so it is sent after the product itself is saved. */

const CONTROL = "w-full px-4 py-2.5 border border-slate-300 rounded-xl text-sm bg-white focus:outline-none focus:ring-2 focus:ring-brand/30";
const LABEL = "block text-sm font-medium text-slate-700 mb-1";

const TAX_NAMES = { GB: "VAT", AU: "GST", IN: "GST" };
/** Item 213: what tax is called for the company that sells the product; with none chosen, the name all companies share. */
export function taxNameFor(entities, soldBy) {
  const chosen = (entities || []).find((e) => e.id === Number(soldBy));
  const names = new Set((chosen ? [chosen] : entities || []).map((e) => TAX_NAMES[String(e.country_code || "").toUpperCase()] || "tax"));
  return names.size === 1 ? [...names][0] : "tax";
}
/** The new product with its seller, priced in the seller's currency unless the person chose one. */
export function withSeller(product, entities, id) {
  const seller = (entities || []).find((e) => e.id === id);
  const currency = !product.id && !product.currency_picked && seller ? getCurrencyForCountry(seller.country_code)?.code : null;
  return { ...product, sold_by_entity_id: id, ...(currency ? { currency } : {}) };
}

const automatic = (e) => e.automatic_tax ?? regimeIs(e.tax_regime, "GOVERNED");       // on automatic tax, or asking to move (item 323)

/** Item 323: the typed rate is hidden when the company that sells the product is on automatic tax; with none chosen, when all are. */
export function manualTaxHidden(entities, soldBy) {
  const chosen = (entities || []).find((e) => e.id === Number(soldBy));
  const sellers = chosen ? [chosen] : entities || [];
  return sellers.length > 0 && sellers.every(automatic);
}

/** Published codes, and which kinds of company the organization has. A failed read hides the field; it never blocks the form. */
export function useProductTaxSetup(entities) {
  const [codes, setCodes] = useState([]);
  useEffect(() => {
    let off = false;
    Promise.resolve().then(() => listSetupTaxCodes()).then((r) => { if (!off) setCodes(r?.items || []); }).catch(() => {});
    return () => { off = true; };
  }, []);
  const governed = (entities || []).filter(automatic);
  return { codes, anyGoverned: governed.length > 0 };
}

/** The approved code and the request waiting for approval, for a saved product. */
function useCurrentCode(productId) {
  const [state, setState] = useState({ approved: null, waiting: null });
  useEffect(() => {
    if (!productId) { setState({ approved: null, waiting: null }); return undefined; }
    let off = false;
    Promise.resolve().then(() => listClassifications({ product_id: productId })).then((r) => {
      if (off) return;
      const rows = (r?.items || []).filter((x) => x.product_id === productId);
      const is = (x, s) => String(x.status).toUpperCase() === s;
      setState({ approved: rows.find((x) => is(x, "APPROVED")) || null, waiting: rows.find((x) => is(x, "PROPOSED")) || null });
    }).catch(() => {});
    return () => { off = true; };
  }, [productId]);
  return state;
}

export function TaxCodeField({ data, setData, codes, taxName = "tax" }) {
  const { approved, waiting } = useCurrentCode(data.id);
  if (codes.length === 0) return null;
  const label = (row) => { const c = codes.find((x) => x.tax_code_id === row.tax_code_id); return c ? `${c.name} (${c.code})` : row.tax_code; };
  const value = data.tax_code_choice ?? approved?.tax_code_id ?? "";
  return (
    <div>
      <label htmlFor="product-f-tax-code" className={LABEL}>Tax code</label>
      <FullLabelSelect id="product-f-tax-code" value={waiting ? waiting.tax_code_id : value} disabled={Boolean(waiting)} aria-describedby="product-f-tax-code-hint"
        onChange={(e) => {
          const id = e.target.value ? Number(e.target.value) : null;
          setData((p) => ({ ...p, tax_code_choice: id && id !== approved?.tax_code_id ? id : undefined }));
        }}
        className={`${CONTROL} disabled:bg-slate-50 disabled:text-slate-500`}>
        <option value="">Not chosen yet</option>
        {codes.map((c) => <option key={c.tax_code_id} value={c.tax_code_id}>{`${c.name} (${c.code})`}</option>)}
      </FullLabelSelect>
      <p id="product-f-tax-code-hint" className="mt-1 text-xs text-slate-500">
        {waiting ? `${label(waiting)} is waiting for your Finance Approver.${approved ? ` Until then ${label(approved)} stays in use.` : ""}`
          : `Companies on governed tax use this code to work out ${taxName}. Your Finance Approver approves it after you save.`}
      </p>
    </div>
  );
}

export function ManualTaxHeading({ taxName = "tax" }) {
  return (
    <div data-testid="manual-tax-heading">
      <p className="text-sm font-medium text-slate-700">Used only by companies on manual tax</p>
      <p className="text-xs text-slate-500">These fields never change the tax code or the {taxName} of a company on governed tax.</p>
    </div>
  );
}

/** Which company sells the product ("Sold by") or bills the customer ("Billed by"). Only with a choice of companies. */
export function CompanyField({ id, label, hint, value, onChange, entities, className = CONTROL, labelClassName = LABEL }) {
  if (!hasChoice(entities)) return null;
  return (
    <div>
      <label htmlFor={id} className={labelClassName}>{label}</label>
      <FullLabelSelect id={id} value={value ?? ""} aria-describedby={`${id}-hint`}
        onChange={(e) => onChange(e.target.value ? Number(e.target.value) : null)} className={className}>
        <option value="">Not set</option>
        {entities.map((e) => <option key={e.id} value={e.id}>{sellerLabel(e)}</option>)}
      </FullLabelSelect>
      <p id={`${id}-hint`} className="mt-1 text-xs text-slate-500">{hint}</p>
    </div>
  );
}

/** Sends the chosen code for approval once the product is saved: null when nothing was chosen, else what to tell the user. */
export async function requestTaxCode(productId, taxCodeId) {
  if (!taxCodeId || !productId) return null;
  try {
    await proposeClassification({ product_id: productId, tax_code_id: taxCodeId, reason: "Chosen on the product form" });
    return { ok: true, message: "Product saved. Its tax code is waiting for your Finance Approver." };
  } catch (err) {
    return { ok: false, message: `The product is saved, but its tax code was not sent for approval: ${err?.message || "please try again"}` };
  }
}

export function TaxCodeNotice({ notice, onDismiss }) {
  if (!notice) return null;
  return (
    <div role={notice.ok ? "status" : "alert"} data-testid="tax-code-notice"
      className={`flex flex-wrap items-start justify-between gap-2 rounded-xl border px-4 py-3 text-sm ${notice.ok ? "border-emerald-200 bg-emerald-50 text-emerald-900" : "border-amber-200 bg-amber-50 text-amber-900"}`}>
      <span className="min-w-0">{notice.message}{!notice.ok && <>{" "}<Link to="/billing/tax/governance/classification" className="font-medium underline">Open product classification</Link></>}</span>
      <button type="button" onClick={onDismiss} className="font-medium underline">Dismiss</button>
    </div>
  );
}
