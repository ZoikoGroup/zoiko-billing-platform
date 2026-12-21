import { useCallback, useEffect, useState } from "react";

import { getStoredUser } from "../../api/client";
import { InlineError, MUTED, PANEL, STRONG, TaxTable, useStepUp } from "./shared";
import { approveFxPolicy, getFxStatus, listFxPolicies, listFxRates, retireFxPolicy } from "./taxComplianceService";
import { canWriteTaxRegistry, canApproveTaxRegistry } from "./access";

import { platformRolesOf } from "../../config/roles";
/* Statutory FX policy (P1-1, D6). Platform data only. Policies say which approved
 * source and date rule convert a document currency into a jurisdiction's reporting
 * currency; with none approved, tax is held for review. The commercial display rate
 * is never used. Backend enforces roles and maker/checker; buttons only mirror them. */

const POLICY_COLUMNS = [
  { key: "country_code", label: "Country" },
  { key: "pair", label: "Conversion" },
  { key: "source_name", label: "Approved source" },
  { key: "date_rule", label: "Date rule" },
  { key: "fallback_days", label: "Fallback days" },
  { key: "status", label: "Status" },
  { key: "actions", label: "Actions" },
];

export default function FxPolicyScreen() {
  const role = platformRolesOf(getStoredUser());
  const [policies, setPolicies] = useState([]);
  const [status, setStatus] = useState([]);
  const [rates, setRates] = useState([]);
  const [error, setError] = useState(null);
  const stepUp = useStepUp();

  const load = useCallback(async () => {
    try {
      const [p, s, r] = await Promise.all([listFxPolicies(), getFxStatus(), listFxRates()]);
      setPolicies(p.items || []); setStatus(s.items || []); setRates(r.items || []); setError(null);
    } catch (e) { setError(e?.message || "Could not load the FX policy."); }
  }, []);
  useEffect(() => { load(); }, [load]);

  const act = async (fn) => {
    try { await fn(); await load(); } catch (e) { setError(e?.message || "That action failed."); }
  };

  const rows = policies.map((p) => ({
    ...p,
    pair: `${p.from_currency} to ${p.to_currency}`,
    actions: (
      <span className="flex gap-2">
        {p.status === "DRAFT" && canApproveTaxRegistry(role) && (
          <button type="button" className="text-sm font-medium underline" onClick={() => act(() => stepUp.run((b) => approveFxPolicy(p.id, b)))}>Approve</button>
        )}
        {p.status === "APPROVED" && canApproveTaxRegistry(role) && (
          <button type="button" className="text-sm font-medium underline" onClick={() => act(() => retireFxPolicy(p.id, "Retired from the Tax Control Center"))}>Retire</button>
        )}
      </span>
    ),
  }));

  return (
    <section className={PANEL} aria-labelledby="fx-title">
      <h2 id="fx-title" className={`text-lg font-bold ${STRONG}`}>Statutory FX policy</h2>
      <p className={`mb-4 text-sm ${MUTED}`}>
        Approved source and date rules for converting tax into a reporting currency. A missing, stale or ambiguous
        policy or rate holds the quote for Tax review; the commercial exchange rate is never used.
        {canWriteTaxRegistry(role) ? "" : " You can view policies; drafting needs the tax reviewer role."}
      </p>
      <InlineError message={error} />
      <TaxTable caption="Statutory FX policies" columns={POLICY_COLUMNS} rows={rows} empty="No policy has been drafted. Tax stays held for any cross-currency document." />
      <h3 className={`mt-6 mb-2 font-semibold ${STRONG}`}>Rate freshness</h3>
      <TaxTable caption="Newest rate per approved policy"
                columns={[{ key: "country_code", label: "Country" }, { key: "source_name", label: "Source" },
                  { key: "newest_rate_date", label: "Newest rate" }, { key: "stale_label", label: "Freshness" }]}
                rows={status.map((s) => ({ ...s, id: s.policy_id, stale_label: s.stale ? "Stale or missing" : "Current" }))}
                empty="No approved policy yet." />
      <p className={`mt-4 text-sm ${MUTED}`}>{rates.length} published rate{rates.length === 1 ? "" : "s"} on file.</p>
      {stepUp.modal}
    </section>
  );
}
