import { useCallback, useEffect, useState } from "react";

import { ActionBar, InlineError, MUTED, PANEL, ReasonModal, STRONG, formatDateTime, humanize, useStepUp } from "./shared";
import { decideTenantProposal, listTenantApprovals } from "./taxComplianceService";

/* Tenant approvals (P0-9): Zoiko's Tenant Tax Approver decides a tenant's tax
 * activation or regime change from a REDACTED view: organization name, seller
 * legal name and country, the market, registration status and dates (number
 * masked), who proposed it and when. No invoices, customers, tax IDs,
 * certificates or amounts. The backend refuses the proposer, the market's
 * author or publisher, and every other role; Approve and Reject need MFA. */

function Facts({ item }) {
  const market = item.market;
  const reg = item.registration;
  return (
    <dl className={`mt-1 grid gap-x-6 gap-y-0.5 text-xs sm:grid-cols-2 ${MUTED}`}>
      <div><dt className="inline font-semibold">Organization: </dt><dd className="inline">{item.organization_name}</dd></div>
      <div><dt className="inline font-semibold">Seller entity: </dt>
        <dd className="inline">{item.seller_entity?.legal_name} ({item.seller_entity?.country_code || "—"})</dd></div>
      {market && (
        <div className="sm:col-span-2"><dt className="inline font-semibold">Market: </dt>
          <dd className="inline">
            {market.jurisdiction_code} · {market.tax_type} · {humanize(market.transaction_class)} · {humanize(market.mode)} from {market.effective_from}
            {market.effective_to ? ` to ${market.effective_to}` : ""}
          </dd></div>
      )}
      {item.kind === "regime_change" && (
        <div className="sm:col-span-2"><dt className="inline font-semibold">Regime: </dt>
          <dd className="inline">{humanize(item.from_regime)} to {humanize(item.to_regime)}{item.reason ? ` · ${item.reason}` : ""}</dd></div>
      )}
      {reg && (
        <div className="sm:col-span-2"><dt className="inline font-semibold">Registration: </dt>
          <dd className="inline">
            {reg.registration_number} · {humanize(reg.status)} · {humanize(reg.verification_status)} · valid {reg.valid_from}
            {reg.valid_to ? ` to ${reg.valid_to}` : " (open-ended)"}
          </dd></div>
      )}
      {item.kind === "activation" && (
        <div className="sm:col-span-2"><dt className="inline font-semibold">Market published: </dt>
          <dd className="inline">
            {item.market_published ? "yes" : "no"}
            {item.market_gates ? ` · gates: ${Object.entries(item.market_gates).map(([g, s]) => `${humanize(g)} ${humanize(s)}`).join(", ")}` : ""}
          </dd></div>
      )}
      <div className="sm:col-span-2"><dt className="inline font-semibold">Proposed: </dt>
        <dd className="inline">user #{item.proposed_by} · {formatDateTime(item.proposed_at)}</dd></div>
    </dl>
  );
}

export default function TenantApprovalsScreen() {
  const [items, setItems] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [notice, setNotice] = useState(null);
  const [busy, setBusy] = useState(null);
  const [rejecting, setRejecting] = useState(null);
  const stepUp = useStepUp();

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const data = await listTenantApprovals();
      setItems(data?.items || []);
      setError(null);
    } catch (err) {
      setError(err?.message || "Could not load the approvals.");
    } finally {
      setLoading(false);
    }
  }, []);
  useEffect(() => { load(); }, [load]);

  const decide = async (item, approve, reason) => {
    const key = `${item.kind}-${item.id}-${approve ? "a" : "r"}`;
    setBusy(key);
    setError(null);
    setNotice(null);
    try {
      const result = await stepUp.run((body) => decideTenantProposal(item, approve, { ...body, ...(reason ? { reason } : {}) }));
      if (result) {
        setNotice(`${approve ? "Approved" : "Rejected"} ${humanize(item.kind).toLowerCase()} #${item.id} for ${item.organization_name}.`);
        load();
      }
    } catch (err) {
      setError(err?.message || "The decision failed.");
    } finally {
      setBusy(null);
    }
  };

  return (
    <section className={PANEL} aria-labelledby="tenant-approvals-title">
      <h2 id="tenant-approvals-title" className={`text-lg font-bold ${STRONG}`}>Tenant approvals</h2>
      <p className={`mb-4 text-sm ${MUTED}`}>
        Tax activations and regime changes proposed by organizations. You see only what is needed to decide; approving
        or rejecting needs MFA and is recorded in the audit log with your reason.
      </p>
      <InlineError message={error} />
      {notice && <p role="status" className="mb-3 text-sm font-medium text-emerald-800 dark:text-emerald-200">{notice}</p>}
      {!loading && items.length === 0 ? (
        <p className={`py-6 text-center text-sm ${MUTED}`}>No tenant proposals are waiting for approval.</p>
      ) : (
        <ul className="divide-y divide-slate-100 dark:divide-slate-800">
          {items.map((item) => (
            <li key={`${item.kind}-${item.id}`} className="py-3">
              <p className={`font-semibold ${STRONG}`}>{humanize(item.kind)} #{item.id}</p>
              <Facts item={item} />
              <div className="mt-2">
                <ActionBar busyKey={busy} actions={[
                  { key: `approve-${item.kind}-${item.id}`, label: "Approve", variant: "primary", reason: item.can_decide ? null : item.reason_if_not,
                    onClick: () => decide(item, true) },
                  { key: `reject-${item.kind}-${item.id}`, label: "Reject", reason: item.can_decide ? null : item.reason_if_not,
                    onClick: () => setRejecting(item) },
                ]} />
              </div>
            </li>
          ))}
        </ul>
      )}
      <ReasonModal open={Boolean(rejecting)} title="Reject this proposal" submitLabel="Reject" busy={false} error={null}
                   description="The organization's admins see your reason and can fix the proposal and propose again."
                   onCancel={() => setRejecting(null)}
                   onSubmit={(reason) => { const item = rejecting; setRejecting(null); decide(item, false, reason); }} />
      {stepUp.modal}
    </section>
  );
}
