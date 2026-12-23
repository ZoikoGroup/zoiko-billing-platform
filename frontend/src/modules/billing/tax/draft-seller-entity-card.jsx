import { useEffect, useState } from "react";
import { governedTaxApi, invoiceApi } from "../../../service/billingService";
import { regimeIs } from "../../tax-governance/regime";
import SellerEntityPicker, { useSellerEntities, hasChoice } from "./seller-entity-picker";

// R2-10: change the issuing company of a DRAFT invoice. Issued invoices keep
// the entity they were issued under (the server refuses a change), so the card
// only renders for drafts, and only when the organization has several active
// seller entities.
export default function DraftSellerEntityCard({ invoice, onSaved }) {
  const { entities, defaultId } = useSellerEntities();
  const current = invoice?.seller_entity_id ?? defaultId;
  const [value, setValue] = useState(current);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  useEffect(() => { setValue(current); }, [current]);

  if (String(invoice?.status || "").toLowerCase() !== "draft" || !hasChoice(entities)) return null;
  const changed = value != null && value !== current;
  const save = async () => {
    setBusy(true);
    setError(null);
    try {
      await invoiceApi.update(invoice.id, { seller_entity_id: value });
      // UK Part D: a governed company works the tax out again for its own country; a manual one is left as it is.
      const governed = (id) => regimeIs(entities.find((e) => e.id === id)?.tax_regime, "GOVERNED");
      if (governed(value) || governed(current)) await governedTaxApi.ensureQuote(invoice.id).catch(() => null);
      if (onSaved) await onSaved();
    } catch (err) {
      setError(err?.detail || err?.message || "Couldn't change the issuing company.");
    } finally {
      setBusy(false);
    }
  };
  return (
    <div className="rounded-3xl border border-slate-200 bg-white p-5">
      <SellerEntityPicker entities={entities} value={value} onChange={setValue} disabled={busy} />
      {error && <p role="alert" className="mt-2 text-xs text-red-800">{error}</p>}
      <button type="button" onClick={save} disabled={!changed || busy}
        className="mt-3 inline-flex items-center rounded-lg border border-slate-200 px-3 py-2 text-xs font-medium text-slate-700 hover:bg-slate-50 disabled:opacity-50">
        Save issuing company
      </button>
    </div>
  );
}
