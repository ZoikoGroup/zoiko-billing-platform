import { useCallback, useEffect, useId, useState } from "react";

import { Field, FORM_CONTROL_CLASS } from "../../components/billing-ui";
import { InlineError, MUTED, PANEL, STRONG, useStepUp } from "./shared";
import { backfillCertificationIdentity, listUnmatchedCertificationScopes } from "./taxComplianceService";
import SmartReason from "../../components/SmartReason";

/* Unmatched certification scopes (R3-1, D-R2-c): platform administrators only. Lists scopes that cannot match a request yet
 * (no seller legal entity, or a registration reference without its internal registration), by scope id, title and masked
 * references only. The administrator names the organization, the seller legal entity and, where needed, the tax registration
 * for one scope, with a reason and an MFA code. The server refuses a seller or registration of another organization and
 * writes an audit entry. Required before any flag leaves audit mode. No tenant names, tax numbers or secrets are shown. */

const toId = (value) => {
  const n = Number(String(value).trim());
  return Number.isInteger(n) && n > 0 ? n : null;
};

function ScopeRow({ item, onDone }) {
  const id = useId();
  const needsSeller = item.missing.includes("seller_entity_id");
  const needsRegistration = item.missing.includes("registration_entity_id");
  const [organization, setOrganization] = useState("");
  const [seller, setSeller] = useState("");
  const [registration, setRegistration] = useState("");
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const stepUp = useStepUp();

  const orgId = toId(organization);
  const sellerId = needsSeller ? toId(seller) : null;
  const registrationId = needsRegistration ? toId(registration) : null;
  const ready = Boolean(orgId) && reason.trim().length >= 10
    && (!needsSeller || Boolean(sellerId)) && (!needsRegistration || Boolean(registrationId));

  const submit = async (event) => {
    event.preventDefault();
    if (!ready) return;
    setError(null);
    setBusy(true);
    const mapping = { scope_id: item.id, organization_id: orgId };
    if (sellerId) mapping.seller_entity_id = sellerId;
    if (registrationId) mapping.registration_entity_id = registrationId;
    try {
      const result = await stepUp.run((body) => backfillCertificationIdentity({ mappings: [mapping], reason: reason.trim(), ...body }));
      if (result) onDone();
    } catch (err) {
      setError(err?.message || "The scope could not be updated.");
    } finally {
      setBusy(false);
    }
  };

  return (
    <li className="rounded-xl border border-slate-200 p-3 dark:border-slate-700">
      <form onSubmit={submit} aria-labelledby={`${id}-name`}>
        <p id={`${id}-name`} className={`text-sm font-semibold ${STRONG}`}>Scope {item.id}: {item.title}</p>
        <p className={`mb-2 text-xs ${MUTED}`}>
          {item.jurisdiction_code} / {item.scenario} / {item.pack_version}; seller reference {item.seller_ref || "none"}
          {item.registration_ref ? `; registration reference ${item.registration_ref}` : ""}. Missing:{" "}
          {item.missing.map((m) => (m === "seller_entity_id" ? "seller legal entity" : "tax registration")).join(" and ")}.
        </p>
        <InlineError message={error} />
        <div className="grid gap-3 sm:grid-cols-2">
          <Field label="Organization ID" htmlFor={`${id}-org`}>
            <input autoComplete="off" id={`${id}-org`} className={FORM_CONTROL_CLASS} inputMode="numeric" value={organization}
                   onChange={(e) => setOrganization(e.target.value)} />
          </Field>
          {needsSeller && (
            <Field label="Seller legal entity ID" htmlFor={`${id}-seller`}>
              <input autoComplete="off" id={`${id}-seller`} className={FORM_CONTROL_CLASS} inputMode="numeric" value={seller}
                     onChange={(e) => setSeller(e.target.value)} />
            </Field>
          )}
          {needsRegistration && (
            <Field label="Tax registration ID" htmlFor={`${id}-registration`}>
              <input autoComplete="off" id={`${id}-registration`} className={FORM_CONTROL_CLASS} inputMode="numeric" value={registration}
                     onChange={(e) => setRegistration(e.target.value)} />
            </Field>
          )}
          <Field label="Reason (at least 10 characters, recorded in the audit log)" htmlFor={`${id}-reason`}>
            <input autoComplete="off" id={`${id}-reason`} className={FORM_CONTROL_CLASS} value={reason} maxLength={2000}
                   onChange={(e) => setReason(e.target.value)} />
            <SmartReason ask={orgId ? { staff: true, action: "request", type: "scope_identity", ids: [item.id, orgId] } : null} value={reason} onPick={setReason} />
          </Field>
        </div>
        <button type="submit" disabled={busy || !ready}
                className="mt-3 rounded-lg bg-slate-900 px-3 py-2 text-sm font-semibold text-white disabled:opacity-50 dark:bg-slate-100 dark:text-slate-900">
          Set seller and registration
        </button>
      </form>
      {stepUp.modal}
    </li>
  );
}

export function UnmatchedScopesPanel() {
  const [data, setData] = useState(null);
  const [error, setError] = useState(null);

  const load = useCallback(async () => {
    try {
      setData(await listUnmatchedCertificationScopes());
      setError(null);
    } catch (err) {
      setError(err?.message || "Could not load the unmatched scopes.");
    }
  }, []);
  useEffect(() => { load(); }, [load]);

  const items = data?.items || [];
  return (
    <section className={PANEL} aria-labelledby="unmatched-scopes-title">
      <h2 id="unmatched-scopes-title" className={`text-lg font-bold ${STRONG}`}>Unmatched certification scopes</h2>
      <p className={`mb-4 text-sm ${MUTED}`}>
        Scopes that cannot match a request yet because they have no seller legal entity (or no tax registration). Set them here
        before any flag leaves audit mode. The seller and registration must belong to the organization you name; each change needs a
        reason and an MFA code and is written to the audit log.
      </p>
      <InlineError message={error} />
      {data && (
        <p role="status" className={`mb-3 text-sm ${STRONG}`}>
          {data.count} unmatched scope(s): {data.without_seller} without a seller, {data.without_registration} without a registration.
        </p>
      )}
      {data && items.length === 0 && <p className={`text-sm ${MUTED}`}>Every scope has its seller and registration.</p>}
      <ul className="space-y-3">
        {items.map((item) => <ScopeRow key={item.id} item={item} onDone={load} />)}
      </ul>
    </section>
  );
}

export default UnmatchedScopesPanel;
