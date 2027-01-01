import { forgetReason } from "../../service/reasonNote";
import ReasonOnDemand from "../../components/ReasonOnDemand";
import SmartReason from "../../components/SmartReason";
import { useEffect, useId, useRef, useState } from "react";
import { useSearchParams } from "react-router-dom";
import {
  confirmRolloutChange, declineRolloutAsk, rejectRolloutChange, setRolloutFlag, withdrawRolloutChange,
} from "../../service/commercialService";
import { Button } from "../../components/billing-ui";
import { formatShortDateTime, useStepUp } from "../tax-control-center/shared";

/* Rollout controls, the Simple tab and the list of what waits (items 220 and 233, 29 Dec 2026). The same requests as the
 * Advanced tab: a switch that starts to hold or change something still waits for a second platform administrator. */

const ON = ["enforce", "on"];
export const REASON_MIN = 10;

/** The switches people change, in plain words and by purpose. Everything else is under Advanced. */
export const SIMPLE_GROUPS = [
  { name: "Moving companies to automatic tax", items: [
    ["tenant_regime_migration", "Moving a company to automatic tax", "The organization can ask to move a company from typed rates to automatic tax. The move still needs its own approvals."]] },
  { name: "Approval by policy", items: [
    ["tax_policy_approval.GB", "Approve standard sale types by policy: United Kingdom", "A standard request that passes every check is approved without a person. The move to automatic tax always needs people."],
    ["tax_policy_approval.AU", "Approve standard sale types by policy: Australia", "A standard request that passes every check is approved without a person. The move to automatic tax always needs people."]] },
  { name: "What waits for the Finance Approver", items: [
    ["tax_activation.checker", "Sale type requests", "They wait for the organization's Finance Approver before Zoiko sees them."],
    ["debit_note.approval", "Debit notes", "They wait until the organization's Finance Approver agrees."],
    ["tax_adjustment.approval", "Tax adjustments", "They wait until the organization's Finance Approver agrees."],
    ["export_setup.approval", "Accounting export setup and corrections", "They wait until the organization's Finance Approver agrees."],
    ["approval_threshold.apply", "Small documents skip approval", "A document below the organization's approved limit needs no approval."]] },
  { name: "Invoices and subscriptions", items: [
    ["billing.discount_before_tax", "Discounts lower the taxed amount", "Tax is worked out after a discount on the whole document."],
    ["billing.contract_subscription_lines", "Subscriptions use the contract's lines", "A subscription made from a contract bills the contract's own products, and never twice."]] },
  { name: "India", items: [
    ["india_sac_digits_by_turnover", "Shorter service codes for small sellers", "A seller up to Rs 5 crore may use a 4-digit service code. Never on e-invoices."],
    ["india_einvoice_exports", "Exports need an e-invoice", "Such an invoice is held, because its extra fields have no source yet."],
    ["india_2027_einvoice_notice", "Notice about e-invoices from 1 January 2027", "Shows the notice. It changes nothing."]] },
];
const PLAIN = Object.fromEntries(SIMPLE_GROUPS.flatMap((g) => g.items.map(([key, title]) => [key, title])));
const plain = (change) => PLAIN[change.flag] || change.label || change.flag;

/** Who a switch is on for: everyone (perhaps except some), these organizations, or nobody. */
export function onFor(flag) {
  const isOn = (t) => ON.includes(t.mode);
  const names = (rows) => rows.map((t) => t.organization);
  if (ON.includes(flag.mode)) {
    const except = names((flag.tenants || []).filter((t) => !isOn(t)));
    return { who: "everyone", text: except.length ? `Everyone except ${except.join(", ")}` : "Everyone", names: except };
  }
  const some = names((flag.tenants || []).filter(isOn));
  return some.length ? { who: "some", text: some.join(", "), names: some } : { who: "nobody", text: "Nobody", names: [] };
}

const WHO_STYLE = { everyone: "bg-emerald-100 text-emerald-900", some: "bg-blue-100 text-blue-950", nobody: "bg-slate-200 text-slate-800" };
const WHO_WORD = { everyone: "On for", some: "On for", nobody: "On for" };

function useLinked(kind, id) {
  const [params] = useSearchParams();
  const ref = useRef(null);
  const here = params.get(kind) === String(id);
  useEffect(() => { if (here) { ref.current?.scrollIntoView?.({ block: "center" }); ref.current?.focus?.({ preventScroll: true }); } }, [here]);
  return { ref, here };
}

const INPUT = "w-full rounded-lg border border-slate-300 bg-white px-2 py-1.5 text-sm text-slate-900";

/** One change waiting for a second administrator: who asked, for whom, why, and who may confirm it. */
function WaitingChange({ change, me, canManage, onDone, setNotice, setError }) {
  const stepUp = useStepUp();
  const { ref, here } = useLinked("change", change.id);
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const mine = change.requested_by === me;
  const who = change.who_can_confirm || [];
  const run = async (fn, text) => {
    setBusy(true); setError(null);
    try { const done = Boolean(await stepUp.run(fn)); if (done) { setNotice(text); onDone(); } return done; } catch (err) { setError(err?.message || "The request could not be decided."); return false; } finally { setBusy(false); }
  };
  return (
    <li ref={ref} tabIndex={-1} data-testid={`waiting-${change.id}`}
      className={`rounded-lg border border-amber-300 bg-amber-50 p-3 text-sm text-amber-950 focus:outline-none ${here ? "ring-2 ring-amber-600" : ""}`}>
      <p className="font-semibold">{ON.includes(change.to) ? "Turn on" : `Change to ${change.to}`}: {plain(change)}</p>
      <p>For {change.organization_id ? change.organization || `organization ${change.organization_id}` : "everyone"}. Asked by {mine ? "you" : change.requested_by_label || "an administrator"}{change.requested_at ? `, ${formatShortDateTime(change.requested_at)}` : ""}.</p>
      <p className="break-words">Reason: {change.reason}</p>
      <p className="mt-1">{who.length ? <>Waiting for a different platform administrator: <span className="font-medium break-words">{who.join(", ")}</span></>
        : "Nobody else is a platform administrator, so nobody can confirm this yet. Give a second person that role first."}</p>
      {canManage && (mine ? (
        <Button size="sm" className="mt-2" disabled={busy} onClick={() => run(() => withdrawRolloutChange(change.id), "Request withdrawn.")}>Withdraw my request</Button>
      ) : (
        <div className="mt-2 flex flex-wrap items-center gap-2">
          <input aria-label={`Reason to confirm ${plain(change)} (optional)`} value={reason} onChange={(e) => setReason(e.target.value)} placeholder="Reason to confirm (optional)" className={`${INPUT} sm:w-72`} />
          <Button size="sm" variant="primary" disabled={busy} onClick={() => run((step) => confirmRolloutChange(change.id, { reason: reason.trim() || undefined, ...step }), "Confirmed. The change is in effect.")}>Confirm</Button>
          <ReasonOnDemand action="Reject" confirm="Confirm reject" keep="Keep the request" label="Why reject it" disabled={busy}
            onConfirm={(why) => run((step) => { forgetReason(); return rejectRolloutChange(change.id, { reason: why, ...step }); }, "Request rejected.")} />
          <div className="w-full"><SmartReason label="Suggested reason to confirm" ask={{ staff: true, action: "approve", type: "rollout", ids: [change.id] }} value={reason} onPick={setReason} /></div>
        </div>
      ))}
      {stepUp.modal}
    </li>
  );
}

/** An organization asked Zoiko to open something (item 225). Turning it on is the usual change, with its second person. */
function Asked({ ask, flag, data, canManage, onDone, setNotice, setError }) {
  const { ref, here } = useLinked("ask", ask.id);
  const [turning, setTurning] = useState(here);
  const [declining, setDeclining] = useState(false);
  const [reason, setReason] = useState("");
  const decline = async () => {
    setError(null);
    try { await declineRolloutAsk(ask.id, reason.trim()); setNotice("Declined. The organization sees your reason."); onDone(); } catch (err) { setError(err?.message || "The request could not be declined."); }
  };
  return (
    <li ref={ref} tabIndex={-1} data-testid={`asked-${ask.id}`} className={`rounded-lg border border-blue-200 bg-blue-50 p-3 text-sm text-blue-950 focus:outline-none ${here ? "ring-2 ring-blue-600" : ""}`}>
      <p className="font-semibold">{ask.organization || `Organization ${ask.organization_id}`} asks for: {plain(ask)}</p>
      <p className="break-words">Asked by {ask.requested_by_label || "its Org Admin"}{ask.requested_at ? `, ${formatShortDateTime(ask.requested_at)}` : ""}. {ask.reason}</p>
      {canManage && !turning && !declining && (
        <div className="mt-2 flex flex-wrap gap-2">
          <Button size="sm" variant="primary" onClick={() => setTurning(true)}>Turn on for {ask.organization || "this organization"}</Button>
          <Button size="sm" onClick={() => setDeclining(true)}>Decline</Button>
        </div>
      )}
      {canManage && turning && flag && (
        <TurnOnForm flag={flag} data={data} initialOrgs={[ask.organization_id]} initialReason={ask.reason} onCancel={() => setTurning(false)} onDone={onDone} setNotice={setNotice} setError={setError} />
      )}
      {declining && (
        <form className="mt-2 flex flex-wrap items-center gap-2" onSubmit={(e) => { e.preventDefault(); decline(); }}>
          <input aria-label="Reason for declining (the organization sees it)" value={reason} onChange={(e) => setReason(e.target.value)} placeholder="Reason (the organization sees it)" className={`${INPUT} sm:w-80`} />
          <Button size="sm" type="submit" disabled={reason.trim().length < REASON_MIN}>Decline the request</Button>
          <Button size="sm" onClick={() => setDeclining(false)}>Cancel</Button>
        </form>
      )}
    </li>
  );
}

/** Item 220: everything that waits, on top of every tab. */
export function WaitingChanges({ data, onDone, setNotice, setError }) {
  const pending = data?.pending || [], asked = data?.asked || [];
  if (!pending.length && !asked.length) return null;
  const common = { data, canManage: Boolean(data.can_manage), onDone, setNotice, setError };
  return (
    <section aria-label="Waiting for a decision" data-testid="rollout-waiting" className="space-y-2">
      <h2 className="text-base font-bold text-slate-900">Waiting for a decision ({pending.length + asked.length})</h2>
      <ul className="space-y-2">
        {pending.map((c) => <WaitingChange key={c.id} change={c} me={data.me} {...common} />)}
        {asked.map((a) => <Asked key={a.id} ask={a} flag={data.flags.find((f) => f.key === a.flag)} {...common} />)}
      </ul>
    </section>
  );
}

export function TurnOnForm({ flag, data, initialOrgs = [], initialReason = "", onCancel, onDone, setNotice, setError }) {
  const id = useId();
  const stepUp = useStepUp();
  const [everyone, setEveryone] = useState(false);
  const [chosen, setChosen] = useState(initialOrgs);
  const [search, setSearch] = useState("");
  const [reason, setReason] = useState(initialReason);
  const [busy, setBusy] = useState(false);
  const orgs = data.organizations || [];
  const alreadyOn = new Set((flag.tenants || []).filter((t) => ON.includes(t.mode)).map((t) => t.organization_id));
  const q = search.trim().toLowerCase();
  const shown = orgs.filter((o) => chosen.includes(o.id) || !q || `${o.name} ${o.code}`.toLowerCase().includes(q)).slice(0, 50);
  const mode = flag.modes.includes("on") ? "on" : "enforce";
  const seconds = data.second_admins || [];
  const name = (oid) => orgs.find((o) => o.id === oid)?.name || `organization ${oid}`;
  const submit = async (e) => {
    e.preventDefault();
    setBusy(true); setError(null);
    const target = everyone ? {} : chosen.length === 1 ? { organization_id: chosen[0] } : { organization_ids: chosen };
    try {
      const r = await stepUp.run((step) => setRolloutFlag(flag.key, { ...target, mode, reason: reason.trim(), ...step }));
      if (!r) return;
      const kept = (r.items || []).filter((i) => i.state === "unchanged");
      setNotice(`${r.state === "pending_confirmation" ? `Request sent. Waiting for a different platform administrator${seconds.length ? `: ${seconds.join(", ")}` : ""}.` : r.state === "unchanged" ? "Nothing changed." : "It is on now."}${
        kept.map((i) => ` ${name(i.organization_id)}: ${i.message}`).join("")}`);
      onCancel(); onDone();
    } catch (err) { setError(err?.message || "The change could not be made."); } finally { setBusy(false); }
  };
  const why = !everyone && !chosen.length ? "Choose at least one organization." : reason.trim().length < REASON_MIN ? `Type a reason of at least ${REASON_MIN} characters.` : null;
  return (
    <form onSubmit={submit} aria-label={`Turn on: ${PLAIN[flag.key] || flag.label}`} className="mt-3 space-y-3 rounded-lg border border-slate-200 bg-slate-50 p-3 text-sm text-slate-900">
      <fieldset>
        <legend className="font-medium">Turn on for</legend>
        <div className="mt-1 flex flex-wrap gap-4">
          <label className="inline-flex min-h-8 items-center gap-2"><input type="radio" name={`${id}-scope`} checked={!everyone} onChange={() => setEveryone(false)} /> Chosen organizations</label>
          <label className="inline-flex min-h-8 items-center gap-2"><input type="radio" name={`${id}-scope`} checked={everyone} onChange={() => setEveryone(true)} /> Everyone</label>
        </div>
      </fieldset>
      {!everyone && (
        <div>
          <label htmlFor={`${id}-find`} className="block font-medium">Find an organization</label>
          <input id={`${id}-find`} type="search" value={search} onChange={(e) => setSearch(e.target.value)} className={`${INPUT} sm:max-w-sm`} />
          <ul aria-label="Organizations" className="mt-2 max-h-44 overflow-y-auto rounded-lg border border-slate-200 bg-white p-2">
            {shown.map((o) => (
              <li key={o.id}>
                <label className="flex min-h-8 items-center gap-2">
                  <input type="checkbox" disabled={alreadyOn.has(o.id)} checked={alreadyOn.has(o.id) || chosen.includes(o.id)}
                    onChange={(e) => setChosen((c) => (e.target.checked ? [...c, o.id] : c.filter((x) => x !== o.id)))} />
                  <span className="min-w-0 break-words">{o.name} <span className="text-slate-600">({o.code}){alreadyOn.has(o.id) ? " · already on" : ""}</span></span>
                </label>
              </li>
            ))}
            {!shown.length && <li className="text-slate-600">No organization matches.</li>}
          </ul>
        </div>
      )}
      <div>
        <label htmlFor={`${id}-reason`} className="block font-medium">Reason (kept in the audit log)</label>
        <input id={`${id}-reason`} value={reason} onChange={(e) => setReason(e.target.value)} maxLength={2000} className={INPUT} />
        <SmartReason ask={everyone || chosen.length ? { staff: true, action: "request", type: "rollout", ids: everyone ? [] : chosen, flag: flag.key, mode } : null} value={reason} onPick={setReason} />
      </div>
      <p data-testid="second-person" className="rounded-lg bg-amber-50 px-3 py-2 text-amber-950">
        {seconds.length ? <>A different platform administrator must confirm this before anything changes: <span className="font-medium break-words">{seconds.join(", ")}</span>.</>
          : "A different platform administrator must confirm this, and there is none yet. Give a second person that role first."}
      </p>
      <div className="flex flex-wrap items-center gap-2">
        <Button type="submit" variant="primary" disabled={busy || Boolean(why)} aria-describedby={why ? `${id}-why` : undefined}>Ask for the second confirmation</Button>
        <Button onClick={onCancel}>Cancel</Button>
        {why && <span id={`${id}-why`} className="text-xs text-slate-700">{why}</span>}
      </div>
      {stepUp.modal}
    </form>
  );
}

function Switch({ flag, title, help, data, canManage, onDone, setNotice, setError }) {
  const [open, setOpen] = useState(false);
  const { who, text } = onFor(flag);
  const waiting = (data.pending || flag.pending || []).filter((c) => !c.flag || c.flag === flag.key).length;
  return (
    <li data-testid={`switch-${flag.key}`} className="rounded-xl border border-slate-200 bg-white p-4 text-sm">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0 flex-1 basis-64">
          <h3 className="font-bold text-slate-900">{title}</h3>
          <p className="text-slate-700">{help}</p>
          <p className="mt-2"><span className="text-slate-600">{WHO_WORD[who]}: </span><span data-testid="on-for" data-who={who} className={`inline-block break-words rounded-md px-2 py-0.5 font-semibold ${WHO_STYLE[who]}`}>{text}</span></p>
          {flag.mode === "audit" && <p className="mt-1 text-xs text-slate-700">For the others it only counts what would be held. Nothing is held.</p>}
          {waiting > 0 && <p className="mt-1 text-xs font-medium text-amber-900">{waiting} change{waiting === 1 ? " waits" : "s wait"} for a second administrator, at the top of this page.</p>}
        </div>
        {canManage && !open && !(who === "everyone" && text === "Everyone") && <Button size="sm" onClick={() => setOpen(true)}>Turn on for…<span className="sr-only"> {title}</span></Button>}
      </div>
      {open && <TurnOnForm flag={flag} data={data} onCancel={() => setOpen(false)} onDone={onDone} setNotice={setNotice} setError={setError} />}
    </li>
  );
}

export function SimpleSwitches({ data, advancedLink, ...rest }) {
  const canManage = Boolean(data.can_manage);
  return (
    <>
      {SIMPLE_GROUPS.map((g) => {
        const rows = g.items.map(([key, title, help]) => ({ flag: data.flags.find((f) => f.key === key), title, help })).filter((r) => r.flag);
        const gid = `simple-${g.name.replace(/\W+/g, "-")}`;
        return rows.length ? (
          <section key={g.name} aria-labelledby={gid}>
            <h2 id={gid} className="mb-2 text-base font-bold text-slate-900">{g.name}</h2>
            <ul className="space-y-3">{rows.map((r) => <Switch key={r.flag.key} {...r} data={data} canManage={canManage} {...rest} />)}</ul>
          </section>
        ) : null;
      })}
      <p className="text-sm text-slate-700">To turn something off, only count, or change a technical switch, open {advancedLink}.</p>
    </>
  );
}
