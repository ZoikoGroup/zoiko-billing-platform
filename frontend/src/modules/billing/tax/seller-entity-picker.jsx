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
      <select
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
      </select>
    </div>
  );
}
