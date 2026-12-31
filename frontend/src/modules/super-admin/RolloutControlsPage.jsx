import { reasonReady } from "../../utils/reasonRules";
import { forgetReason } from "../../service/reasonNote";
import ReasonOnDemand from "../../components/ReasonOnDemand";
import SmartReason from "../../components/SmartReason";
import React, { useCallback, useEffect, useId, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { ScrollRow } from "../../components/scroll-row";
import { RoleAlignmentSummary } from "./RoleAlignmentSummary";
import { SimpleSwitches, WaitingChanges } from "./RolloutSimple";
import { actionsChanged } from "../../service/myActionsService";
import { RefreshCw, ShieldAlert } from "lucide-react";
import {
  confirmRolloutChange, getRolloutConsole, rejectRolloutChange, rolloutBackToAudit, setRolloutFlag, withdrawRolloutChange,
} from "../../service/commercialService";
import { PageHeader, Button } from "../../components/billing-ui";
import { ErrorState, Spinner } from "../../components/billing-shared";
import { useStepUp } from "../tax-control-center/shared";

// Rollout controls (17 Dec 2026): the mode of every role, approval, period, threshold and switch flag, globally or for
// one tenant, without a restart. A move to ENFORCE (or ON) is a request that a second platform administrator confirms.
// "Back to audit" is immediate (no second person). Release signatory and auditor see everything and change nothing.
// Counts only; no document data.
const MODE_LABEL = {
  off: "Off", audit: "Audit (count only)", enforce: "Enforce", on: "On", inherit: "Follow the global mode",
};
const SOURCE_LABEL = { tenant: "tenant override", global: "set here", env: "from the server environment", default: "default" };
const ENFORCING = ["enforce", "on"];

// Mode badge (colour is never the only cue: the word is always shown).
const BADGE = {
  off: "bg-slate-200 text-slate-800", audit: "bg-amber-100 text-amber-900", enforce: "bg-emerald-100 text-emerald-900", on: "bg-emerald-100 text-emerald-900",
};
export function ModeBadge({ mode }) {
  return <span data-testid="mode-badge" data-mode={mode} className={`inline-block rounded-full px-2 py-0.5 text-xs font-semibold ${BADGE[mode] || BADGE.off}`}>{MODE_LABEL[mode] || mode}</span>;
}

// Rules grouped by area. A rule not listed here lands in "Other", so a new rule is never hidden.
export const GROUPS = [
  { name: "Stripe", keys: ["stripe_connect.manage", "stripe_webhook.replay", "payout_reconciliation.manage"] },
  { name: "Tax", keys: ["provider_credentials.manage", "tax_registration.write", "tax_activation.propose", "legal_basis.propose", "tenant_regime_migration",
    "india_sac_digits_by_turnover", "india_einvoice_exports", "india_2027_einvoice_notice", "india_einvoice_inv01_v12"] },
  { name: "Customers & products", keys: ["customer.hard_delete", "product.bulk_delete", "invoice.bulk_delete_drafts"] },
  { name: "Finance Approver", keys: ["tax_activation.checker", "debit_note.approval", "tax_adjustment.approval", "export_setup.approval", "approval_threshold.apply"] },
  { name: "Billing", keys: ["billing.discount_before_tax", "billing.contract_subscription_lines"] },
];
export function groupFlags(flags) {
  const placed = new Set();
  const out = GROUPS.map((g) => {
    const items = g.keys.map((k) => flags.find((f) => f.key === k)).filter(Boolean);
    items.forEach((f) => placed.add(f.key));
    return { name: g.name, items };
  });
  out.push({ name: "Other", items: flags.filter((f) => !placed.has(f.key)) });
  return out.filter((g) => g.items.length > 0);
}

function Pending({ change, flag, me, canManage, stepUp, onDone, setNotice, setError }) {
  const [reason, setReason] = useState("");
  const mine = change.requested_by === me;
  const act = async (fn, text, why = reason) => {
    setError(null);
    try {
      const r = await stepUp.run((body) => fn(change.id, { reason: why.trim() || undefined, ...body }));
      if (r) { setNotice(text); onDone(); }
      return Boolean(r);
    } catch (err) { setError(err?.message || "The request could not be decided."); return false; }
  };
  return (
    <li className="rounded-lg border border-amber-300 bg-amber-50 p-3 text-sm text-amber-900" data-testid={`pending-${change.id}`}>
      <p>
        Waiting for a second administrator: move {flag.label} to <b>{MODE_LABEL[change.to] || change.to}</b>
        {change.organization_id ? ` for ${change.organization || `organization ${change.organization_id}`}` : " for all tenants"}.{change.requested_by_label ? ` Asked by ${change.requested_by_label}.` : ""} Reason: {change.reason}
      </p>
      {canManage && (mine ? (
        <div className="mt-2 flex flex-wrap items-center gap-2">
          <span className="text-xs">You asked for this; a different platform administrator must confirm it.</span>
          <Button variant="secondary" onClick={async () => { try { await withdrawRolloutChange(change.id); setNotice("Request withdrawn."); onDone(); } catch (e) { setError(e?.message); } }}>Withdraw</Button>
        </div>
      ) : (
        <div className="mt-2 flex flex-wrap items-center gap-2">
          <input aria-label={`Reason to confirm request ${change.id} (optional)`} value={reason} onChange={(e) => setReason(e.target.value)}
            placeholder="Reason to confirm (optional)" className="rounded-lg border border-slate-300 px-2 py-1 text-sm" />
          <Button onClick={() => act(confirmRolloutChange, "Confirmed. The change is in effect.")}>Confirm</Button>
          <ReasonOnDemand action="Reject" confirm="Confirm reject" keep="Keep the request" label="Why reject it"
            onConfirm={(why) => { forgetReason(); return act(rejectRolloutChange, "Request rejected.", why); }} />
          <div className="w-full"><SmartReason label="Suggested reason to confirm" ask={{ staff: true, action: "approve", type: "rollout", ids: [change.id] }} value={reason} onPick={setReason} /></div>
        </div>
      ))}
    </li>
  );
}

function FlagCard({ flag, days, orgs, canManage, me, onDone, setNotice, setError }) {
  const id = useId();
  const stepUp = useStepUp();
  const [scope, setScope] = useState("");                 // "" = all tenants
  const [mode, setMode] = useState("");
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const options = scope ? [...flag.modes, "inherit"] : flag.modes;
  const enforcing = ENFORCING.includes(mode);
  const run = async (fn, body, text) => {
    setBusy(true); setError(null);
    try {
      const r = await stepUp.run((step) => fn(flag.key, { ...body, ...step }));
      if (r) { setNotice(r.state === "pending_confirmation" ? "Request sent. A second platform administrator must confirm it." : text); setReason(""); onDone(); }
    } catch (err) { setError(err?.message || "The change could not be made."); } finally { setBusy(false); }
  };
  const target = scope ? { organization_id: Number(scope) } : {};
  return (
    <li className="rounded-xl border border-slate-200 bg-white p-4" data-testid={`flag-${flag.key}`}>
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div>
          <h3 className="text-sm font-bold text-slate-900">{flag.label}</h3>
          <p className="text-xs text-slate-600"><code>{flag.key}</code> · {flag.kind}</p>
        </div>
        <div className="text-right text-sm">
          <ModeBadge mode={flag.mode} />
          <span className="ml-1 text-xs text-slate-600">({SOURCE_LABEL[flag.source] || flag.source})</span>
          <p className="mt-0.5 text-xs text-slate-600" title={flag.count_note}>Would have blocked (last {days} days): {flag.would_count}</p>
        </div>
      </div>
      {flag.tenants.length > 0 && (
        <table className="mt-2 w-full text-xs">
          <caption className="sr-only">Tenant overrides for {flag.label}</caption>
          <thead><tr className="text-left text-slate-600"><th className="py-1 pr-2">Tenant</th><th className="py-1 pr-2">Mode</th><th className="py-1 pr-2">Would have blocked (last {days} days)</th><th className="py-1">Reason</th></tr></thead>
          <tbody>{flag.tenants.map((t) => (
            <tr key={t.organization_id} className="border-t border-slate-100">
              <td className="py-1 pr-2">{t.organization} <span className="text-slate-500">({t.organization_code})</span></td>
              <td className="py-1 pr-2 font-medium">{MODE_LABEL[t.mode] || t.mode}</td><td className="py-1 pr-2">{t.would_count}</td><td className="py-1">{t.reason}</td>
            </tr>))}</tbody>
        </table>
      )}
      {flag.pending.length > 0 && (
        <ul className="mt-2 space-y-2">{flag.pending.map((c) => <Pending key={c.id} change={c} flag={flag} me={me} canManage={canManage}
          stepUp={stepUp} onDone={onDone} setNotice={setNotice} setError={setError} />)}</ul>
      )}
      {canManage && (
        <form className="mt-3 grid gap-2 sm:grid-cols-[12rem_12rem_1fr_auto] sm:items-end"
          onSubmit={(e) => { e.preventDefault(); run(setRolloutFlag, { ...target, mode, reason: reason.trim() }, `${flag.label} is now ${MODE_LABEL[mode] || mode}.`); }}>
          <div>
            <label htmlFor={`${id}-scope`} className="block text-xs font-medium text-slate-800">Applies to</label>
            <select id={`${id}-scope`} value={scope} onChange={(e) => { setScope(e.target.value); setMode(""); }} className="w-full rounded-lg border border-slate-300 px-2 py-1.5 text-sm">
              <option value="">All tenants</option>
              {orgs.map((o) => <option key={o.id} value={o.id}>{o.name} ({o.code})</option>)}
            </select>
          </div>
          <div>
            <label htmlFor={`${id}-mode`} className="block text-xs font-medium text-slate-800">New mode</label>
            <select id={`${id}-mode`} value={mode} onChange={(e) => setMode(e.target.value)} className="w-full rounded-lg border border-slate-300 px-2 py-1.5 text-sm">
              <option value="">Choose…</option>
              {options.map((m) => <option key={m} value={m}>{MODE_LABEL[m] || m}</option>)}
            </select>
          </div>
          <div>
            <label htmlFor={`${id}-reason`} className="block text-xs font-medium text-slate-800">Reason (audited)</label>
            <input id={`${id}-reason`} value={reason} onChange={(e) => setReason(e.target.value)} maxLength={2000} className="w-full rounded-lg border border-slate-300 px-2 py-1.5 text-sm" />
            <SmartReason ask={mode && mode !== "inherit" ? { staff: true, action: "request", type: "rollout", ids: scope ? [Number(scope)] : [], flag: flag.key, mode } : null} value={reason} onPick={setReason} />
          </div>
          <Button type="submit" disabled={busy || !mode || !reasonReady(reason)}>{enforcing ? "Ask for a second confirmation" : "Change mode"}</Button>
        </form>
      )}
      {canManage && (flag.mode !== "off" || flag.tenants.length > 0) && (
        <div className="mt-2">
          <Button variant="secondary" disabled={busy || !reasonReady(reason)}
            onClick={() => run(rolloutBackToAudit, { ...target, reason: reason.trim() }, "Back to audit. It is in effect now.")}
            aria-label={`Back to audit now: ${flag.label}`}>
            <ShieldAlert size={14} /> Back to {flag.modes.includes("audit") ? "audit" : "off"} now (no second person)
          </Button>
          <span className="ml-2 text-xs text-slate-600">Uses the reason above and your authenticator code.</span>
        </div>
      )}
      {stepUp.modal}
    </li>
  );
}

const INTRO = "Off = today's behaviour. Audit = nothing blocked, we only count what would be blocked. Enforce = the rule blocks or holds. Changes need a reason; Enforce needs a second admin.";

const ADVANCED = "/super-admin/rollout-controls?view=advanced";
const SIMPLE_INTRO = "Turn a feature on for the organizations that are ready. Nothing changes until a second platform administrator confirms.";

/** One page, three tabs (the tab is the address): Simple = /super-admin/rollout-controls, Advanced = the same with
 *  ?view=advanced (every rule and mode), Summary = /super-admin/role-alignment. What waits is on top of each (item 220). */
export default function RolloutControlsPage({ tab: given }) {
  const [params] = useSearchParams();
  const tab = given || (params.get("view") === "advanced" ? "rules" : "simple");
  return (
    <div className="space-y-5">
      <PageHeader title="Rollout controls"
        subtitle="What is switched on, for whom, and what waits for a second administrator." />
      <ScrollRow activeKey={tab} className="border-b border-slate-200">
        <nav aria-label="Rollout controls sections" className="flex min-w-max gap-1">
          {[["simple", "Simple", "/super-admin/rollout-controls"], ["rules", "Advanced", ADVANCED], ["summary", "Summary", "/super-admin/role-alignment"]].map(([key, label, to]) => (
            <Link key={key} to={to} aria-current={tab === key ? "page" : undefined} data-testid={`tab-${key}`}
              className={`whitespace-nowrap border-b-2 px-4 py-2.5 text-sm font-semibold ${tab === key ? "border-blue-700 text-blue-900" : "border-transparent text-slate-700 hover:text-slate-950"}`}>
              {label}
            </Link>
          ))}
        </nav>
      </ScrollRow>
      {tab === "summary" ? <><SummaryWaiting /><RoleAlignmentSummary /></> : <RolloutRules key={tab} simple={tab === "simple"} />}
    </div>
  );
}

/** What waits, on the Summary tab too. If it can't be read, the summary itself is still shown. */
function SummaryWaiting() {
  const [data, setData] = useState(null);
  const [notice, setNotice] = useState(null);
  const [error, setError] = useState(null);
  const load = useCallback(() => getRolloutConsole().then(setData).catch(() => {}), []);
  useEffect(() => { load(); }, [load]);
  return (
    <>
      {notice && <p role="status" className="rounded-lg bg-emerald-50 p-3 text-sm font-medium text-emerald-900">{notice}</p>}
      {error && <p role="alert" className="rounded-lg bg-red-50 p-3 text-sm text-red-900">{error}</p>}
      {data && <WaitingChanges data={data} onDone={() => { load(); actionsChanged(); }} setNotice={setNotice} setError={setError} />}
    </>
  );
}

function RolloutRules({ simple }) {
  const [days, setDays] = useState(30);
  const [data, setData] = useState(null);
  const [error, setError] = useState(null);
  const [notice, setNotice] = useState(null);
  const [loading, setLoading] = useState(true);

  const load = useCallback(async () => {
    setLoading(true);
    try { setData(await getRolloutConsole(days)); setError(null); }
    catch (err) { setError(err?.detail || err?.message || "Could not load the rollout controls."); }
    finally { setLoading(false); }
  }, [days]);
  useEffect(() => { load(); }, [load]);

  const canManage = Boolean(data?.can_manage);
  const done = () => { load(); actionsChanged(); };
  return (
    <div className="space-y-5">
      <p data-testid="rollout-intro" className="rounded-lg border border-slate-200 bg-slate-50 p-3 text-sm text-slate-800">{simple ? SIMPLE_INTRO : INTRO}</p>
      {!simple && <div className="flex flex-wrap items-center gap-3">
        <label className="text-sm text-slate-700" htmlFor="ro-days">Counts for</label>
        <select id="ro-days" value={days} onChange={(e) => setDays(Number(e.target.value))} className="rounded-lg border border-slate-300 bg-white px-2 py-1 text-sm">
          {[7, 30, 90].map((d) => <option key={d} value={d}>Last {d} days</option>)}
        </select>
        <Button variant="secondary" onClick={load}><RefreshCw size={14} /> Refresh</Button>
      </div>}
      {data && !canManage && <p role="note" className="rounded-lg bg-slate-100 p-3 text-sm text-slate-800">You can see everything here. Only a platform administrator changes them.</p>}
      {notice && <p role="status" className="rounded-lg bg-emerald-50 p-3 text-sm font-medium text-emerald-900">{notice}</p>}
      {error && <ErrorState message={error} onRetry={load} />}
      {loading && !data && <Spinner />}
      {data && <WaitingChanges data={data} onDone={done} setNotice={setNotice} setError={setError} />}
      {data && simple && (
        <SimpleSwitches data={data} onDone={done} setNotice={setNotice} setError={setError}
          advancedLink={<Link to={ADVANCED} className="font-medium text-blue-800 underline">Advanced</Link>} />
      )}
      {data && !simple && (
        <>
          {groupFlags(data.flags).map((g) => (
            <section key={g.name} aria-labelledby={`grp-${g.name.replace(/\W+/g, "-")}`} data-testid={`group-${g.name}`}>
              <h2 id={`grp-${g.name.replace(/\W+/g, "-")}`} className="mb-2 text-base font-bold text-slate-900">{g.name}</h2>
              <ul className="space-y-3" aria-label={`${g.name} rules`}>
                {g.items.map((f) => <FlagCard key={f.key} flag={f} days={days} orgs={data.organizations || []} canManage={canManage} me={data.me}
                  onDone={done} setNotice={setNotice} setError={setError} />)}
              </ul>
            </section>
          ))}
          <section aria-label="Certification flags" className="rounded-xl border border-slate-200 bg-white p-4">
            <h2 className="text-sm font-bold text-slate-900">Certification flags (changed on their own screen)</h2>
            <ul className="mt-2 text-sm text-slate-800">
              {data.certification.map((c) => <li key={c.key}>{c.label}: <b>{MODE_LABEL[c.mode] || c.mode}</b> ({SOURCE_LABEL[c.source] || c.source})</li>)}
            </ul>
            <Link to="/super-admin/certification-modes" className="mt-2 inline-block text-sm font-medium text-blue-800 underline">Open Certification modes</Link>
          </section>
        </>
      )}
    </div>
  );
}
