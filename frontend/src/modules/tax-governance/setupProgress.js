import { useCallback, useEffect, useState } from "react";
import { regimeIs } from "./regime";
import { getCompaniesSetup } from "./companySetupService";
import { listActivations, listRegimeChanges } from "./governanceService";

const BASE = "/billing/tax/governance";

/** {entity id: its row of GET /country-setup/companies}, or an error with a way to try again. */
export function useCompaniesSetup() {
  const [state, setState] = useState({ byId: null, error: null });
  const reload = useCallback(() => {
    setState((s) => ({ ...s, error: null }));
    return Promise.resolve().then(getCompaniesSetup)
      .then((r) => setState({ byId: Object.fromEntries((r?.items || []).map((i) => [i.entity_id, i])), error: null }))
      .catch((e) => setState({ byId: null, error: e?.message || "Try again." }));
  }, []);
  useEffect(() => { reload(); }, [reload]);
  return { ...state, reload };
}

/** Requests of each company that Zoiko has not decided yet, for the notice on a company that is already governed. */
export function useOpenChanges(entities) {
  const [byId, setById] = useState({});
  useEffect(() => {
    let cancelled = false;
    const read = (fn) => Promise.resolve().then(fn).then((r) => r?.items || []).catch(() => null);   // null = could not be read
    Promise.all(entities.filter((e) => regimeIs(e.tax_regime, "GOVERNED")).map(async (e) => [e.id, {
      activations: await read(() => listActivations({ seller_entity_id: e.id })),
      changes: await read(() => listRegimeChanges({ seller_entity_id: e.id })),
    }])).then((pairs) => { if (!cancelled) setById(Object.fromEntries(pairs)); });
    return () => { cancelled = true; };
  }, [entities]);
  return byId;
}

/** A change that is waiting for Zoiko on an entity that is already governed. Returns { to } for "View request", or null. */
export function pendingChange(entity, open) {
  if (!regimeIs(entity.tax_regime, "GOVERNED") || !open) return null;
  const proposed = (rows) => (rows || []).some((r) => String(r.status || "").toUpperCase() === "PROPOSED");
  if (proposed(open.changes)) return { to: `${BASE}/regime?entity=${entity.id}` };
  if (proposed(open.activations)) return { to: `${BASE}/activations` };
  return null;
}
