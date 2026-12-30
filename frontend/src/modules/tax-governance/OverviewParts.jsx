import { useCallback, useEffect, useId, useState } from "react";
import { Link } from "react-router-dom";
import { AlertTriangle, ArrowRight, CheckCircle2, HelpCircle, Info, ShieldCheck } from "lucide-react";

import { Button, EmptyState, Modal, StatCard, StatusPill } from "../../components/billing-ui";
import { StepTrack } from "../../components/saas-ui";
import { getApproverStatus } from "../../service/userManagementService";
import { placeName } from "../../utils/addressHelp";
import { regimeIs } from "./regime";
import { pendingChange, setupSteps, trackSteps } from "./SetupStepper";
import { introFor } from "../approvals/ApprovalsPage";
import { firstSentence } from "../approvals/approvalsUi";
import { getFailedCalculationsReport, getHeldInvoicesReport, getLiabilityReport, listFinanceApprovals } from "./governanceService";
import { formatMoney } from "./money";
import { canReadTaxReports } from "./ReportsScreen";

/* Pieces of the redesigned Tax overview (24 Dec 2026). UI only: every figure below comes from an existing tenant tax API, and a
 * figure with no source is not drawn. Nothing here writes. */

const BASE = "/billing/tax/governance";
const LINK = "font-semibold text-blue-800 underline underline-offset-2 hover:text-blue-900 dark:text-blue-300";

// ── "How tax works" ─────────────────────────────────────────────────────

export function HowTaxWorks({ open, onClose }) {
  return (
    <Modal open={open} onClose={onClose} title="How tax works" icon={Info} size="md">
      <div className="space-y-4 text-sm text-slate-700 dark:text-slate-200">
        <p>
          Each of your companies (seller entities) uses one way of working out tax. You can change a company from manual to governed
          tax once it is set up.
        </p>
        <dl className="space-y-3">
          <div>
            <dt className="font-semibold text-slate-900 dark:text-slate-50">Manual tax</dt>
            <dd>Invoices keep using your Tax Rates settings exactly as today. Nothing on these screens changes an invoice until a switch to Governed is proposed and approved by Zoiko's tax approver.</dd>
          </div>
          <div>
            <dt className="font-semibold text-slate-900 dark:text-slate-50">Governed tax</dt>
            <dd>Tax is worked out from your registrations and the activations Zoiko approves, with evidence kept for every invoice.</dd>
          </div>
        </dl>
        <p>
          Tax activations are approved by Zoiko. Other proposals are approved by your Finance Approver, or, if you have none, by another
          Org Admin (or by you after confirming, if you are the only admin).
        </p>
      </div>
    </Modal>
  );
}

export function HowTaxWorksButton({ onOpen }) {
  return (
    <Button variant="secondary" icon={HelpCircle} onClick={onOpen}>How tax works</Button>
  );
}

// ── regime pill ─────────────────────────────────────────────────────────

const REGIME_HELP = {
  governed: "Governed tax: tax is worked out from your registrations and the activations Zoiko approves.",
  manual: "Manual tax: invoices use the tax rates you enter yourself under Manual tax rates.",
};
export function RegimePill({ regime, id }) {
  const governed = regimeIs(regime, "GOVERNED");
  const manual = regimeIs(regime, "LEGACY_MANUAL");
  const text = governed ? "Governed tax" : manual ? "Manual tax" : String(regime || "Unknown").replace(/_/g, " ").toLowerCase().replace(/^./, (c) => c.toUpperCase());
  const help = governed ? REGIME_HELP.governed : manual ? REGIME_HELP.manual : undefined;
  return (
    <>
      <StatusPill tone={governed ? "blue" : "neutral"} title={help} aria-describedby={help ? id : undefined} data-testid="regime-pill">{text}</StatusPill>
      {help ? <span id={id} className="sr-only">{help}</span> : null}
      {manual ? <ManualTaxInfo /> : null}
    </>
  );
}

const MANUAL_TIP = "Legacy manual tax: invoices keep using your Tax Rates settings exactly as today. Nothing on these screens changes an invoice until a switch to Governed is proposed and approved by Zoiko's tax approver.";

/** Info icon next to the "Manual tax" pill: the legacy-manual explanation as a tooltip (hover, focus, or tap). */
export function ManualTaxInfo() {
  const [open, setOpen] = useState(false);
  const tipId = useId();
  return (
    <span className="relative inline-flex" onMouseEnter={() => setOpen(true)} onMouseLeave={() => setOpen(false)}>
      <button type="button" aria-label="About manual tax" aria-describedby={open ? tipId : undefined} aria-expanded={open} data-testid="manual-tax-info"
        onClick={() => setOpen((v) => !v)} onFocus={() => setOpen(true)} onBlur={() => setOpen(false)} onKeyDown={(e) => { if (e.key === "Escape") setOpen(false); }}
        className="inline-flex h-11 w-11 items-center justify-center rounded-full text-slate-600 hover:text-slate-900 focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-600 md:h-7 md:w-7">
        <Info size={15} aria-hidden="true" />
      </button>
      {open ? <span id={tipId} role="tooltip" data-testid="manual-tax-tip" className="absolute left-0 top-full z-20 mt-1 w-64 rounded-xl border border-slate-200 bg-white p-3 text-xs font-normal text-slate-800 shadow-sm">{MANUAL_TIP}</span> : null}
    </span>
  );
}

// ── KPI strip ───────────────────────────────────────────────────────────

const iso = (d) => d.toISOString().slice(0, 10);
const monthRange = () => { const now = new Date(); return [iso(new Date(Date.UTC(now.getUTCFullYear(), now.getUTCMonth(), 1))), iso(now)]; };

function useLoaded(load, enabled) {
  const [state, setState] = useState({ loading: enabled });
  const [tick, setTick] = useState(0);
  useEffect(() => {
    if (!enabled) return undefined;
    let cancelled = false;
    setState({ loading: true });
    Promise.resolve().then(load).then((data) => { if (!cancelled) setState({ data }); })
      .catch((err) => { if (!cancelled) setState({ error: err?.message || "Couldn't load." }); });
    return () => { cancelled = true; };
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [enabled, tick]);
  return [state, useCallback(() => setTick((t) => t + 1), [])];
}

/** Held invoices, open exceptions and tax collected come from the tax reports (org admins and finance approvers only); a role
 *  that cannot read them does not see those three cards. Held = draft invoices of a governed company with no tax determined. */
export function KpiStrip({ entities, entitiesLoading, user }) {
  const reports = canReadTaxReports(user?.role);
  const [exc, retryExc] = useLoaded(() => getFailedCalculationsReport(), reports);
  const [from, to] = monthRange();
  const [tax, retryTax] = useLoaded(() => getLiabilityReport(from, to), reports);
  const [held, retryHeld] = useLoaded(() => getHeldInvoicesReport(), reports);
  const governed = entities.filter((e) => regimeIs(e.tax_regime, "GOVERNED")).length;
  const cards = [];

  cards.push(
    <StatCard key="gov" testId="kpi-governed" label="Companies on governed tax" loading={entitiesLoading && entities.length === 0}
      value={`${governed} of ${entities.length}`} helper={entities.length === 0 ? "Add a company to get started" : governed === entities.length ? "All companies use governed tax" : "The rest use manual tax"} />,
  );
  if (reports) {
    const heldCount = held.data?.total ?? 0;
    cards.push(
      <StatCard key="held" testId="kpi-held" label="Held invoices" loading={held.loading} error={held.error} onRetry={retryHeld}
        value={heldCount} helper={heldCount ? "Draft invoices waiting for tax to be determined" : "No invoices waiting for tax"} />,
    );
    cards.push(
      <StatCard key="exc" testId="kpi-exceptions" label="Open exceptions" loading={exc.loading} error={exc.error} onRetry={retryExc}
        value={exc.data?.total ?? 0} helper={exc.data?.total ? "Tax calculations that could not complete" : "Nothing needs fixing"} />,
    );
    const by = Object.entries(tax.data?.by_currency || {});
    cards.push(
      <StatCard key="tax" testId="kpi-tax-collected" label="Tax collected this month" loading={tax.loading} error={tax.error} onRetry={retryTax}
        value={by.length === 0 ? "None yet" : by.map(([cur, t]) => formatMoney(t.tax_collected, cur)).join(" · ")}
        helper={by.length === 0 ? "No issued documents with tax this month" : "Owed to the tax authority, not revenue"} />,
    );
  }
  const cols = cards.length >= 4 ? "xl:grid-cols-4" : cards.length === 3 ? "xl:grid-cols-3" : "xl:grid-cols-2";
  return <div data-testid="kpi-strip" className={`grid grid-cols-1 gap-4 sm:grid-cols-2 ${cols}`}>{cards}</div>;
}

// ── company card ────────────────────────────────────────────────────────

const ACTION_LABEL = { "Complete entity details": "Complete details", "See activation status": "View request", "See the request": "View request" };

export function CompanyCard({ entity, name, incomplete, progress, eligibility }) {
  const steps = progress ? setupSteps(entity, { incomplete, progress }) : null;
  const done = steps ? steps.filter((s) => s.state === "done").length : 0;
  const nextStep = steps?.find((s) => s.state !== "done");
  const primary = steps?.find((s) => s.action);
  const country = String(entity.country_code ?? "").trim().toUpperCase();
  const hid = `regime-help-${entity.id}`;
  const pending = pendingChange(entity, progress);
  const sub = incomplete ? "Company details needed" : regimeIs(entity.tax_regime, "GOVERNED") ? "Invoices use governed tax" : "Invoices use your manual tax rates";
  return (
    <li className="rounded-2xl border border-slate-200 bg-white p-5 dark:border-slate-700 dark:bg-slate-900" data-testid={`company-${entity.id}`}>
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="flex min-w-0 items-center gap-3">
          <span aria-hidden="true" className="flex h-11 w-11 shrink-0 items-center justify-center rounded-xl bg-slate-100 text-sm font-bold text-slate-700 dark:bg-slate-800 dark:text-slate-200">{country && country !== "NA" ? country : "?"}</span>
          <div className="min-w-0">
            <h3 className="flex flex-wrap items-center gap-2 break-words text-[17px] font-semibold text-slate-900 dark:text-slate-50">
              <span>{name}</span>
              {entity.is_default ? <StatusPill tone="neutral" data-testid="default-pill">Default</StatusPill> : null}
            </h3>
            {country && country !== "NA" ? <p className="text-[13px] font-medium text-slate-700 dark:text-slate-200">{placeName(country, entity.subdivision_code)}</p> : null}
            <p className="text-[13px] text-slate-600 dark:text-slate-300">{sub}</p>
          </div>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <RegimePill regime={entity.tax_regime} id={hid} />
          {incomplete ? <StatusPill tone="amber" icon={AlertTriangle}>Details missing</StatusPill> : null}
        </div>
      </div>

      {steps ? (
        <div className="mt-4 space-y-4">
          <div>
            <div className="h-2 overflow-hidden rounded-full bg-slate-100" role="progressbar" aria-label={`Setup progress for ${name}`} aria-valuemin={0} aria-valuemax={steps.length} aria-valuenow={done} aria-valuetext={`${done} of ${steps.length} steps done`}>
              <div className="h-full rounded-full bg-emerald-600" style={{ width: `${(done / steps.length) * 100}%` }} />
            </div>
            <p className="mt-1 text-[13px] font-medium text-slate-700 dark:text-slate-200">{done} of {steps.length} steps done</p>
          </div>
          <StepTrack steps={trackSteps(steps)} orientation="horizontal" label={`Setup steps for ${name}`} />
          {pending ? (
            <div role="status" data-testid={`pending-${entity.id}`} className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-amber-200 bg-amber-50 p-3">
              <p className="text-sm font-medium text-amber-900">Governed tax is on · a new change is waiting for Zoiko</p>
              <Link to={pending.to} className="inline-flex min-h-11 items-center gap-1.5 rounded-lg bg-blue-700 px-4 text-sm font-semibold text-white hover:bg-blue-800 focus:outline-none focus-visible:ring-4 focus-visible:ring-blue-200">
                View request <ArrowRight size={15} aria-hidden="true" />
              </Link>
            </div>
          ) : null}
          {/* With a change waiting, the amber notice above already says governed tax is on: no second line saying it again. */}
          {nextStep || primary || !pending ? (
          <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl bg-slate-50 p-3 dark:bg-slate-800">
            <p className="min-w-0 text-sm text-slate-800 dark:text-slate-100" data-testid={`next-${entity.id}`}>
              {nextStep ? <><span className="font-semibold">Next:</span> {nextStep.state === "waiting" ? `Waiting for ${nextStep.who}.` : nextStep.state === "unknown" ? "We couldn't check this step yet." : nextStep.hint}</> : pending ? null : "Governed tax is on for this company."}
            </p>
            {primary ? (
              <Link to={primary.to} className="inline-flex min-h-11 items-center gap-1.5 rounded-lg bg-blue-700 px-4 text-sm font-semibold text-white hover:bg-blue-800 focus:outline-none focus-visible:ring-4 focus-visible:ring-blue-200">
                {ACTION_LABEL[primary.action] || primary.action} <ArrowRight size={15} aria-hidden="true" />
              </Link>
            ) : null}
          </div>
          ) : null}
        </div>
      ) : (
        <div className="mt-4 flex flex-wrap items-center justify-between gap-3">
          <p className="text-sm text-slate-700 dark:text-slate-300">Checking setup…</p>
          {incomplete ? <Link to={`${BASE}/entities`} className="inline-flex min-h-11 items-center gap-1.5 rounded-lg bg-blue-700 px-4 text-sm font-semibold text-white hover:bg-blue-800 focus:outline-none focus-visible:ring-4 focus-visible:ring-blue-200">Complete details <ArrowRight size={15} aria-hidden="true" /></Link> : null}
        </div>
      )}

      {eligibility && !eligibility.would_qualify && eligibility.unmet_conditions?.length ? (
        <details className="mt-3 text-sm">
          <summary className="cursor-pointer rounded font-semibold text-slate-800 focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-600 dark:text-slate-100">Technical details</summary>
          <p className="mt-1 text-slate-700 dark:text-slate-300">Technical reasons governed issuing is not on yet:</p>
          <ul className="mt-1 list-disc pl-5 text-amber-900 dark:text-amber-200">{eligibility.unmet_conditions.map((c) => <li key={c}>{c}</li>)}</ul>
        </details>
      ) : null}
      {eligibility?.would_qualify && regimeIs(entity.tax_regime, "LEGACY_MANUAL") ? (
        <p className="mt-3 text-sm text-emerald-800 dark:text-emerald-200">Ready for governed issuing: {eligibility.effective_activations.length} activation(s) in effect.</p>
      ) : null}
    </li>
  );
}

// ── right column ────────────────────────────────────────────────────────

function Side({ title, children, id }) {
  return (
    <section aria-labelledby={id} className="rounded-2xl border border-slate-200 bg-white p-4 dark:border-slate-700 dark:bg-slate-900">
      <h3 id={id} className="text-[15px] font-semibold text-slate-900 dark:text-slate-50">{title}</h3>
      <div className="mt-2">{children}</div>
    </section>
  );
}

export function AttentionColumn({ missingCount, user, onHowItWorks }) {
  const reports = canReadTaxReports(user?.role);
  const [exc] = useLoaded(() => getFailedCalculationsReport(), reports);
  const [held] = useLoaded(() => listFinanceApprovals({ state: "pending" }).then((d) => d?.items || []), true);
  const [approver] = useLoaded(() => getApproverStatus(), user?.role === "org_admin");
  const missing = missingCount;
  const items = [];
  if (missing) items.push({ key: "missing", text: `${missing} ${missing === 1 ? "company needs" : "companies need"} details completed`, action: "Complete details", to: `${BASE}/entities` });
  if (exc.data?.total) items.push({ key: "exc", text: `${exc.data.total} open ${exc.data.total === 1 ? "exception" : "exceptions"}`, action: "Review exceptions", to: "/billing/tax/exceptions" });
  if (held.data?.length) items.push({ key: "held", text: `${held.data.length} ${held.data.length === 1 ? "change" : "changes"} waiting for approval`, action: "Review approvals", to: "/billing/approvals" });
  // Same wording as Approvals / User Management: the server's message, or, when the organization has a Finance Approver (no
  // message), Approvals' own one-line intro. Shown whenever the status could be read, on every screen size.
  const known = Boolean(approver.data);
  const message = approver.data?.message || (known ? introFor(approver.data.approval_situation) : null);
  return (
    <div className="space-y-4">
      <Side title="Needs your attention" id="attn-title">
        {items.length === 0 ? (
          <EmptyState icon={CheckCircle2} title="You're all caught up">Nothing needs your attention right now.</EmptyState>
        ) : (
          <ul className="divide-y divide-slate-100 dark:divide-slate-800">
            {items.map((i) => (
              <li key={i.key}>
                <Link to={i.to} className="flex min-h-11 items-center justify-between gap-2 rounded py-2 text-sm font-medium text-slate-900 hover:text-blue-800 focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-600 dark:text-slate-100">
                  <span className="min-w-0">{i.text}</span>
                  <span className="inline-flex shrink-0 items-center gap-1 text-[13px] font-semibold text-blue-800 dark:text-blue-300">{i.action}<ArrowRight size={15} aria-hidden="true" /></span>
                </Link>
              </li>
            ))}
          </ul>
        )}
      </Side>
      {message ? (
        <Side title="Who approves what" id="who-title">
          <p className="text-sm text-slate-700 dark:text-slate-200" data-testid="approver-message">{firstSentence(message)}</p>
          <Link to="/billing/approvals#approval-setup" data-testid="approver-details" className={`mt-2 inline-flex min-h-11 items-center gap-1 text-sm md:min-h-0 ${LINK}`}>Details <ArrowRight size={14} aria-hidden="true" /></Link>
        </Side>
      ) : null}
      <Side title="Manual or governed?" id="explain-title">
        <p className="text-sm text-slate-700 dark:text-slate-200">Manual tax uses the rates you enter yourself. Governed tax follows your registrations, with Zoiko approving each activation.</p>
        <button type="button" onClick={onHowItWorks} className={`mt-2 inline-flex min-h-11 items-center gap-1 rounded text-sm focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-600 md:min-h-0 ${LINK}`}>
          <ShieldCheck size={15} aria-hidden="true" /> Learn more
        </button>
      </Side>
    </div>
  );
}
