import { useCallback, useEffect, useState } from "react";

import { ActionBar, InlineError, MUTED, PANEL, ReasonModal, STRONG, formatDateTime, humanize, useStepUp } from "./shared";
import MigrationConfirmationCard from "./MigrationConfirmationCard";
import { decideTenantProposal, getTenantEvidenceReference, listTenantApprovals, openTenantEvidenceDocument } from "./taxComplianceService";

/* Tenant approvals (P0-9): Zoiko's Tenant Tax Approver decides a tenant's tax
 * activation, regime change or legal basis from a REDACTED view: organization name, seller
 * legal name and country, the market, registration status and dates (number
 * masked), who proposed it and when. No invoices, customers, tax IDs,
 * certificates or amounts. The backend refuses the proposer, the market's
 * author or publisher, and every other role; Approve and Reject need MFA.
 * D-R2-b: "View evidence" shows the evidence reference and supporting document of a
 * PENDING proposal, view-only; every view is audited and nothing is available after the decision. */

const HAS_EVIDENCE = ["legal_basis", "activation", "einvoice_obligation"];

function EvidenceView({ item, onClose }) {
  const [data, setData] = useState(null);
  const [error, setError] = useState(null);
  useEffect(() => {
    let alive = true;
    getTenantEvidenceReference(item)
      .then((d) => { if (alive) setData(d); })
      .catch((err) => { if (alive) setError(err?.message || "The evidence is not available."); });
    return () => { alive = false; };
  }, [item]);
  const open = async (source) => {
    setError(null);
    try { await openTenantEvidenceDocument(item, source); } catch (err) { setError(err?.message || "The document is not available."); }
  };
  return (
    <div role="region" aria-label={`Evidence for ${humanize(item.kind)} #${item.id}`}
         className="mt-2 rounded-lg border border-slate-200 p-3 text-xs dark:border-slate-700">
      <p className={`font-semibold ${STRONG}`}>Evidence (view only, this view is recorded in the audit log)</p>
      <InlineError message={error} />
      {!data && !error && <p className={MUTED}>Loading.</p>}
      {data && data.sources.length === 0 && <p className={MUTED}>No evidence is attached to this proposal.</p>}
      {data && data.sources.map((s) => (
        <p key={s.source} className={MUTED}>
          <span className="font-semibold">{humanize(s.source)}: </span>{s.evidence_ref || "no reference"}
          {s.document_attached && (
            <button type="button" onClick={() => open(s.source)}
                    className="ml-2 underline text-sky-700 dark:text-sky-300">Open supporting document</button>
          )}
        </p>
      ))}
      <button type="button" onClick={onClose} className="mt-1 underline">Hide evidence</button>
    </div>
  );
}

function Facts({ item }) {
  const market = item.market;
  const reg = item.registration;
  return (
    <dl className={`mt-1 grid gap-x-6 gap-y-0.5 text-xs sm:grid-cols-2 ${MUTED}`}>
      <div><dt className="inline font-semibold">Organization: </dt><dd className="inline">{item.organization_name}</dd></div>
      <div><dt className="inline font-semibold">Seller entity: </dt>
        <dd className="inline">{item.seller_entity?.legal_name} ({item.seller_entity?.country_code || "—"})</dd></div>
      {item.kind === "legal_basis" && (
        <>
          <div className="sm:col-span-2"><dt className="inline font-semibold">Legal basis: </dt>
            <dd className="inline">{market?.jurisdiction_code} · {market?.tax_type} · valid from {market?.effective_from}
              {market?.effective_to ? ` to ${market.effective_to}` : " (open-ended)"}</dd></div>
          <div className="sm:col-span-2"><dt className="inline font-semibold">Basis stated: </dt>
            <dd className="inline">{item.legal_basis}</dd></div>
          <div><dt className="inline font-semibold">Supporting document: </dt>
            <dd className="inline">{item.evidence_attached ? "attached" : "none attached"}</dd></div>
          {item.replaces_id && (
            <div><dt className="inline font-semibold">Replaces: </dt><dd className="inline">legal basis #{item.replaces_id}</dd></div>
          )}
        </>
      )}
      {item.kind === "einvoice_obligation" && (
        <>
          <div className="sm:col-span-2"><dt className="inline font-semibold">E-invoice obligation: </dt>
            <dd className="inline">{(item.document_types || []).map(humanize).join(", ")} from {item.effective_from}
              {item.effective_to ? ` to ${item.effective_to}` : " (open-ended)"}</dd></div>
          <div><dt className="inline font-semibold">Turnover evidence: </dt>
            <dd className="inline">{item.evidence_attached ? "reference attached" : "none"}</dd></div>
        </>
      )}
      {item.kind !== "legal_basis" && market && (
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
      {item.kind === "activation" && item.registrations?.length > 0 && (
        <div className="sm:col-span-2" data-testid="activation-registrations">
          <dt className="font-semibold">Registrations for this seller and market</dt>
          <dd>
            <ul className="mt-0.5 space-y-0.5">
              {item.registrations.map((r, i) => (
                <li key={`${r.registration_number}-${i}`}>
                  {r.registration_number} · {humanize(r.status)} · valid {r.valid_from}{r.valid_to ? ` to ${r.valid_to}` : " (open-ended)"}
                  {" "}· <span className="font-medium">Approved by: {r.approved_by?.label}</span>
                </li>
              ))}
            </ul>
          </dd>
        </div>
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
  const [viewing, setViewing] = useState(null);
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
        Tax activations, regime changes, legal bases and e-invoice obligations proposed by organizations. You see only what is needed to decide; approving
        or rejecting needs MFA and is recorded in the audit log with your reason.
      </p>
      <MigrationConfirmationCard />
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
              {HAS_EVIDENCE.includes(item.kind) && (
                <button type="button" className="mt-1 text-xs underline text-sky-700 dark:text-sky-300"
                        aria-expanded={viewing === `${item.kind}-${item.id}`}
                        onClick={() => setViewing(viewing === `${item.kind}-${item.id}` ? null : `${item.kind}-${item.id}`)}>
                  View evidence
                </button>
              )}
              {viewing === `${item.kind}-${item.id}` && <EvidenceView item={item} onClose={() => setViewing(null)} />}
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
