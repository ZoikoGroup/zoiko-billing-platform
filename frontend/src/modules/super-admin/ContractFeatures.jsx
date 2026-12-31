import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { Check, X } from "lucide-react";

import { Button, StatusPill } from "../../components/billing-ui";
import DecisionReasonDialog from "../../components/DecisionReasonDialog";
import { getContractFeatures, revokeCommercialOverride, setContractFeatureNo } from "../../service/commercialService";
import { FEATURE_META } from "../billing-admin/zoikoPlanCatalog";

const OVERRIDES = "/super-admin/commercial/overrides";
// Same names as the customer sees on their own subscription page.
const NAMES = Object.fromEntries(FEATURE_META.map((f) => [f.key, f.label]));

const why = (f) => {
  if (f.source === "checks_paused") return "Plan checks are switched off for every company right now.";
  if (f.source === "blocked_by_zoiko") return "Switched off by Zoiko for every company.";
  if (f.change?.status === "approved") return `Changed by Zoiko: ${f.change.reason}`;
  return f.included ? null : "The contract says No.";
};

/** Item 350: what one company's contract includes. A Super Admin can ask to set a feature to No; a different Super Admin approves it. */
export default function ContractFeatures({ organizationId, orgName }) {
  const [data, setData] = useState(null);
  const [error, setError] = useState(null);
  const [ask, setAsk] = useState(null);
  const [busy, setBusy] = useState(false);
  const [said, setSaid] = useState(null);

  const load = useCallback(async () => {
    setError(null);
    try { setData(await getContractFeatures(organizationId)); }
    catch (e) { setError(e?.message || "The contract features could not be loaded."); }
  }, [organizationId]);
  useEffect(() => { load(); }, [load]);

  const save = async (reason) => {
    const { feature, undo } = ask;
    const name = NAMES[feature.key] || feature.label;
    setAsk(null); setBusy(true); setSaid(null);
    try {
      if (undo) {
        await revokeCommercialOverride(feature.change.id, reason);
        setSaid({ ok: true, text: `The change to ${name} was undone. The contract applies again.` });
        await load();
      } else {
        setData(await setContractFeatureNo(organizationId, feature.entitlement_definition_id, reason));
        setSaid({ ok: true, text: `Sent for approval: ${name} set to No. It stays on until a different Super Admin approves it.` });
      }
    } catch (e) {
      setSaid({ ok: false, text: e?.message || "The change could not be saved." });
    } finally { setBusy(false); }
  };

  if (error) {
    return <p role="alert" className="text-sm text-red-700">{error} <button type="button" onClick={load} className="font-semibold underline">Try again</button></p>;
  }
  if (!data) return <div role="status" aria-label="Loading contract features" className="h-24 rounded-xl bg-slate-100 motion-safe:animate-pulse" />;
  if (!data.is_contract) return <p className="text-sm text-slate-600">{orgName} is not on a contract plan. Its features come from its plan.</p>;

  return (
    <div>
      {said ? (
        <p role={said.ok ? "status" : "alert"} className={`mb-3 rounded-lg px-3 py-2 text-sm ${said.ok ? "bg-emerald-50 text-emerald-950" : "bg-red-50 text-red-800"}`}>{said.text}</p>
      ) : null}
      <ul className="divide-y divide-slate-100">
        {data.features.map((f) => {
          const name = NAMES[f.key] || f.label;
          const waiting = f.change?.status === "pending_approval";
          const note = why(f);
          return (
            <li key={f.key} className="flex flex-col gap-2 py-3 sm:flex-row sm:items-center sm:justify-between">
              <div className="flex min-w-0 items-start gap-2.5">
                {f.included
                  ? <Check size={17} role="img" aria-label="Included" className="mt-0.5 shrink-0 text-emerald-700" />
                  : <X size={17} role="img" aria-label="Not included" className="mt-0.5 shrink-0 text-red-700" />}
                <div className="min-w-0">
                  <p className="text-sm font-medium text-slate-800">{name}</p>
                  {f.checked ? null : <p className="text-xs text-slate-600">Kept on record only. The product does not check this yet, so No would not block anything.</p>}
                  {note ? <p className="break-words text-xs text-slate-600">{note}</p> : null}
                  {waiting ? <p className="break-words text-xs text-slate-600">Reason given: {f.change.reason}</p> : null}
                </div>
              </div>
              <div className="flex shrink-0 flex-wrap items-center gap-2 pl-7 sm:pl-0">
                {waiting ? (
                  <>
                    <StatusPill tone="amber">{f.change.included ? "Yes" : "No"}, waiting for approval</StatusPill>
                    <Link to={OVERRIDES} className="text-sm font-semibold text-brand-600 underline hover:text-brand-700">{f.change.requested_by_me ? "See the request" : "Review it"}</Link>
                  </>
                ) : f.change ? (
                  <Button size="sm" variant="secondary" disabled={busy} onClick={() => setAsk({ feature: f, undo: true })} aria-label={`Undo the change to ${name}`}>Undo</Button>
                ) : f.included && f.source !== "checks_paused" ? (
                  <Button size="sm" variant="secondary" disabled={busy} onClick={() => setAsk({ feature: f })} aria-label={`Set ${name} to No`}>Set to No</Button>
                ) : null}
              </div>
            </li>
          );
        })}
      </ul>
      {ask ? (
        <DecisionReasonDialog
          title={`${ask.undo ? "Undo the change to" : "Set to No:"} ${NAMES[ask.feature.key] || ask.feature.label}`}
          message={ask.undo
            ? `What the contract says applies to ${orgName} again straight away.`
            : `${orgName} can no longer use this once a different Super Admin approves it. What they already have stays.`}
          confirmLabel={ask.undo ? "Undo" : "Send for approval"} tone={ask.undo ? "primary" : "danger"}
          help={ask.undo ? { staff: true, action: "revoke", type: "override", ids: [ask.feature.change.id] } : { staff: true, action: "request", type: "contract_feature", ids: [Number(organizationId), ask.feature.entitlement_definition_id] }}
          onConfirm={save} onClose={() => setAsk(null)}
        />
      ) : null}
    </div>
  );
}
