import { useCallback, useEffect, useId, useState } from "react";

import { shortDate } from "../../utils/dateText";
import { GATES, shortClassLabel } from "./gates";
import {
  ActionBar, DECISION_REASON_MIN, InlineError, MUTED, PANEL, ReasonModal, STRONG, TaxStatusBadge, formatDateTime, humanize, useStepUp,
} from "./shared";
import MigrationConfirmationCard from "./MigrationConfirmationCard";
import { decideTenantProposal, getTenantEvidenceReference, listTenantApprovals, openTenantEvidenceDocument } from "./taxComplianceService";

/* Tenant approvals (P0-9): Zoiko's Tenant Tax Approver decides a tenant's tax
 * activation, regime change or legal basis from a REDACTED view: organization name, seller
 * legal name and country, the market, registration status and dates (number
 * masked), who proposed it and when, who made the market and which staff may decide (staff only). No invoices, customers, tax IDs,
 * certificates or amounts. The backend refuses the proposer, the market's
 * author or publisher, and every other role; Approve and Reject need a reason of at least 10 characters and MFA.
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

const GATE_ORDER = GATES.map((g) => g.key);
const GATE_WORDS = [["PASSED", "passed"], ["FAILED", "failed"], ["NOT_STARTED", "not started"], ["NOT_APPLICABLE", "not applicable"]];

/** "7 gates: 6 passed, 1 not applicable". */
export function gatesSummary(rows) {
  const parts = GATE_WORDS.map(([status, word]) => [rows.filter((g) => g.status === status).length, word]).filter(([n]) => n > 0);
  return `${rows.length} gate${rows.length === 1 ? "" : "s"}: ${parts.map(([n, word]) => `${n} ${word}`).join(", ")}`;
}

function gateRows(item) {
  const details = item.market_gate_details || Object.fromEntries(Object.entries(item.market_gates || {}).map(([k, status]) => [k, { status }]));
  const at = (key) => { const i = GATE_ORDER.indexOf(key); return i < 0 ? GATE_ORDER.length : i; };
  return Object.entries(details).sort(([a], [b]) => at(a) - at(b)).map(([key, g]) => ({
    key, label: GATES.find((x) => x.key === key)?.label || humanize(key), status: String(g?.status || "NOT_STARTED").toUpperCase(),
    evidence: g?.evidence_ref || g?.notes || null,
  }));
}

/** One line, and the gates themselves on request (28 Dec 2026, item 56). */
function Gates({ item }) {
  const [open, setOpen] = useState(false);
  const listId = useId();
  const rows = gateRows(item);
  if (!rows.length) return null;
  return (
    <div className="mt-1">
      <p className="flex flex-wrap items-center gap-x-2">
        <span data-testid="gates-summary">{gatesSummary(rows)}</span>
        <button type="button" onClick={() => setOpen((v) => !v)} aria-expanded={open} aria-controls={listId}
                className="font-semibold text-sky-700 underline underline-offset-2 dark:text-sky-300">
          {open ? "Hide gates" : "Show gates"}
        </button>
      </p>
      {open && (
        <ul id={listId} aria-label="Market gates" className="mt-2 divide-y divide-slate-100 rounded-lg border border-slate-200 dark:divide-slate-800 dark:border-slate-700">
          {rows.map((g) => (
            <li key={g.key} className="flex flex-wrap items-center justify-between gap-x-3 gap-y-1 px-3 py-2">
              <span className="min-w-0">
                <span className={`block font-medium ${STRONG}`}>{g.label}</span>
                <span className="block wrap-anywhere">{g.evidence || "No evidence reference"}</span>
              </span>
              <TaxStatusBadge status={g.status} />
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

const day = (iso) => shortDate(iso) || iso || "—";
const period = (from, to) => `from ${day(from)}${to ? ` to ${day(to)}` : ""}`;

function Section({ title, children }) {
  return (
    <section className="min-w-0 rounded-lg border border-slate-200 p-3 dark:border-slate-700">
      <h4 className={`text-xs font-bold uppercase tracking-wide ${STRONG}`}>{title}</h4>
      <div className={`mt-1.5 space-y-1 text-xs ${MUTED}`}>{children}</div>
    </section>
  );
}

function Fact({ label, children }) {
  return <p className="wrap-anywhere"><span className="font-semibold">{label}: </span><span>{children}</span></p>;
}

/** The market in a few words: "GB VAT · Digital services to businesses". */
const marketName = (m) => [`${m.jurisdiction_code || ""} ${m.tax_type || ""}`.trim(), m.transaction_class ? shortClassLabel(m.transaction_class) : null].filter(Boolean).join(" · ");

function whoCanDecide(item) {
  const who = item.who_can_decide;
  if (!who) return null;
  const rule = item.kind === "activation" && item.market
    ? `${who.role}s who did not draft, submit or publish the ${marketName(item.market)} market` : `${who.role}s who did not make this request`;
  return { rule, emails: who.emails || [], role: who.role };
}

function Facts({ item }) {
  const { market, registration: reg, market_people: people } = item;
  const who = whoCanDecide(item);
  return (
    <div className="mt-2 grid gap-2 lg:grid-cols-2">
      <Section title="Organization and seller">
        <p className={`text-sm font-semibold ${STRONG}`}>{item.organization_name}</p>
        <Fact label="Seller">{item.seller_entity?.legal_name} ({item.seller_entity?.country_code || "—"})</Fact>
        {item.kind === "regime_change" && (
          <Fact label="Tax regime">{humanize(item.from_regime)} to {humanize(item.to_regime)}{item.reason ? ` · ${item.reason}` : ""}</Fact>
        )}
        {item.kind === "einvoice_obligation" && (
          <>
            <Fact label="E-invoice obligation">{(item.document_types || []).map(humanize).join(", ")} {period(item.effective_from, item.effective_to)}</Fact>
            <Fact label="Turnover evidence">{item.evidence_attached ? "reference attached" : "none"}</Fact>
          </>
        )}
      </Section>

      {market && (
        <Section title="Market">
          <p className={`text-sm font-semibold ${STRONG}`}>{marketName(market)}</p>
          {item.kind === "legal_basis" ? (
            <>
              <Fact label="Valid">{period(market.effective_from, market.effective_to)}</Fact>
              <Fact label="Basis stated">{item.legal_basis}</Fact>
              <Fact label="Supporting document">{item.evidence_attached ? "attached" : "none attached"}</Fact>
              {item.replaces_id ? <Fact label="Replaces">legal basis #{item.replaces_id}</Fact> : null}
            </>
          ) : (
            <>
              <Fact label="Asked for">{humanize(market.mode)} {period(market.effective_from, market.effective_to)}</Fact>
              <Fact label="Market published">{item.market_published ? "yes" : "no"}</Fact>
              {people && (
                <p data-testid="market-people" className="wrap-anywhere">
                  Market drafted by {people.drafted_by || "an unknown account"}
                  {people.submitted_by && people.submitted_by !== people.drafted_by ? `, submitted by ${people.submitted_by}` : ""}
                  , published by {people.published_by || "an unknown account"}.
                </p>
              )}
              <Gates item={item} />
            </>
          )}
        </Section>
      )}

      {(reg || item.registrations?.length > 0) && (
        <Section title="Registration">
          {reg && <Fact label="Used for this request">{reg.registration_number} · {humanize(reg.status)} · {humanize(reg.verification_status)} · {period(reg.valid_from, reg.valid_to)}</Fact>}
          {item.registrations?.length > 0 && (
            <div data-testid="activation-registrations">
              <p className="font-semibold">All registrations of this seller in this market</p>
              <ul className="mt-0.5 space-y-0.5">
                {item.registrations.map((r, i) => (
                  <li key={`${r.registration_number}-${i}`} className="wrap-anywhere">
                    {r.registration_number} · {humanize(r.status)} · {period(r.valid_from, r.valid_to)}
                    {" "}· <span className="font-medium">Approved by: {r.approved_by?.label}</span>
                  </li>
                ))}
              </ul>
            </div>
          )}
        </Section>
      )}

      <Section title="Approvals">
        <p className="wrap-anywhere">
          <span className="font-semibold">Proposed by </span>{item.proposed_by_label || "an unknown account"} · {formatDateTime(item.proposed_at)}
        </p>
        {who && (
          <div data-testid="who-can-decide" className="wrap-anywhere">
            <span className="font-semibold">Who can decide: </span>
            {who.emails.length ? <>{who.rule}: <span className={`font-medium ${STRONG}`}>{who.emails.join(", ")}</span></>
              : <span className="text-amber-900 dark:text-amber-200">None: give someone the {who.role} role. It must be a person who did not {item.kind === "activation" ? "draft, submit or publish this market, or " : ""}make this request.</span>}
          </div>
        )}
        {item.not_you && <p data-testid="not-you" className={`font-semibold ${STRONG}`}>Not you: {item.not_you}.</p>}
      </Section>
    </div>
  );
}

const DECISION = {
  approve: { title: "Approve", submit: "Approve", text: "Approving needs MFA and takes effect at once. The organization's admins see your reason." },
  reject: { title: "Reject", submit: "Reject", text: "Rejecting needs MFA. The organization's admins see your reason and can fix the proposal and propose again." },
};

export default function TenantApprovalsScreen() {
  const [items, setItems] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [notice, setNotice] = useState(null);
  const [busy, setBusy] = useState(null);
  const [deciding, setDeciding] = useState(null);       // { item, decision }: the confirm step, which asks for the reason (item 67)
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
      const result = await stepUp.run((body) => decideTenantProposal(item, approve, { ...body, reason }));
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
              <h3 className={`font-semibold ${STRONG}`}>{humanize(item.kind)} #{item.id}</h3>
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
                {/* One reason for both buttons, not the same line twice. */}
                <ActionBar busyKey={busy} actions={[
                  { key: `approve-${item.kind}-${item.id}`, label: "Approve", variant: "primary",
                    reason: item.can_decide ? null : `Approve and Reject unavailable: ${item.reason_if_not || "you can't decide this request."}`,
                    onClick: () => setDeciding({ item, decision: "approve" }) },
                  { key: `reject-${item.kind}-${item.id}`, label: "Reject", disabled: !item.can_decide,
                    onClick: () => setDeciding({ item, decision: "reject" }) },
                ]} />
              </div>
            </li>
          ))}
        </ul>
      )}
      {deciding && (
        <ReasonModal open busy={false} error={null} minLength={DECISION_REASON_MIN} submitLabel={DECISION[deciding.decision].submit}
                     title={`${DECISION[deciding.decision].title}: ${humanize(deciding.item.kind)} #${deciding.item.id}`}
                     description={DECISION[deciding.decision].text} onCancel={() => setDeciding(null)}
                     onSubmit={(reason) => { const { item, decision } = deciding; setDeciding(null); decide(item, decision === "approve", reason); }}>
          <p data-testid="dialog-item" className={`text-sm font-semibold ${STRONG}`}>
            #{deciding.item.id} · {deciding.item.organization_name}{deciding.item.market ? ` · ${marketName(deciding.item.market)}` : ""}
          </p>
        </ReasonModal>
      )}
      {stepUp.modal}
    </section>
  );
}
