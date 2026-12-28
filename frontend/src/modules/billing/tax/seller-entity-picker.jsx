import FullLabelSelect from "../../../components/FullLabelSelect";
import { useEffect, useId, useState } from "react";
import { listLegalEntities } from "../../tax-governance/governanceService";
import { fetchAllPages } from "../../tax-control-center/taxRegistryService";
import { countryName } from "../../../utils/geo";

// R2-10: "Issuing company" picker for invoices and quotations. Lists the
// organization's ACTIVE seller legal entities (the tenant tax endpoint is
// organization scoped and returns active entities by default), starts on the
// default entity, and renders nothing when there is only one to choose from.
// The server re-validates the choice (own organization, active).

/** { entities, defaultId, loading, error } for the picker. A failed load
 *  leaves entities empty, so the picker stays hidden and the server default applies. */
export function useSellerEntities() {
  const [state, setState] = useState({ entities: [], loading: true, error: null });
  useEffect(() => {
    let cancelled = false;
    fetchAllPages(listLegalEntities)
      .then((all) => {
        if (!cancelled) setState({ entities: all.filter((e) => e.is_active !== false), loading: false, error: null });
      })
      .catch((err) => {
        if (!cancelled) setState({ entities: [], loading: false, error: err?.message || "Couldn't load seller companies." });
      });
    return () => { cancelled = true; };
  }, []);
  const def = state.entities.find((e) => e.is_default) || state.entities[0];
  return { ...state, defaultId: def ? def.id : null };
}

/** Item 82: starts a new document on the customer's "Billed by" company, else the first product's "Sold by" company. What the
 *  user picks always wins (`seller_picked`), and with neither set the document stays where it was. The flags live in the
 *  form, so a restored draft keeps the user's choice; the server payload never carries them. */
export function useSuggestedSeller({ form, setForm, entities, defaultId, lines }) {
  const known = (id) => (id != null && entities.some((e) => e.id === Number(id)) ? Number(id) : null);
  const suggested = known(form.billed_by_entity_id) ?? known(lines.find((l) => known(l.sold_by_entity_id) != null)?.sold_by_entity_id);
  useEffect(() => {
    if (defaultId == null) return;
    setForm((p) => {
      if (p.seller_picked) return p;
      if (suggested != null) return p.seller_entity_id === suggested ? p : { ...p, seller_entity_id: suggested, seller_suggested: true };
      return p.seller_suggested ? { ...p, seller_entity_id: defaultId, seller_suggested: false } : p;
    });
  }, [suggested, defaultId, setForm]);
}

export const hasChoice = (entities) => (entities?.length || 0) > 1;

/** "Zoiko UK Ltd · United Kingdom" (UK Part D): the country decides which tax applies, so it is part of the name. */
export const sellerLabel = (e) =>
  `${e.legal_name || e.entity_code}${e.country_code ? ` · ${countryName(e.country_code) || e.country_code}` : ""}`;

export default function SellerEntityPicker({ entities, value, onChange, disabled = false, className = "" }) {
  const id = useId();
  if (!hasChoice(entities)) return null;
  return (
    <div className={className}>
      <label htmlFor={id} className="block text-xs font-medium text-slate-600 mb-1">Issuing company</label>
      <FullLabelSelect
        id={id}
        value={value ?? ""}
        disabled={disabled}
        onChange={(e) => onChange(e.target.value === "" ? null : Number(e.target.value))}
        className="block w-full rounded-lg border border-slate-200 px-3 py-2.5 text-sm transition-colors focus:border-brand-300 focus:outline-none focus:ring-2 focus:ring-brand/30"
      >
        {entities.map((e) => (
          <option key={e.id} value={e.id}>
            {sellerLabel(e)}{e.is_default ? " - default" : ""}
          </option>
        ))}
      </FullLabelSelect>
    </div>
  );
}
