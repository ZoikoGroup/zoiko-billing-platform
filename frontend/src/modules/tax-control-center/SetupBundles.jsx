import MoveSteps from "./MoveSteps";
import { dryRunText } from "../tax-governance/dryRun";
import { useEffect, useId, useRef, useState } from "react";

import { Button } from "../../components/billing-ui";
import { shortDate } from "../../utils/dateText";
import { shortClassLabel } from "./gates";
import { DECISION_REASON_MIN, InlineError, MUTED, ReasonModal, STRONG, formatDateTime } from "./shared";

/* Tenant approvals, one decision per country setup (item 231) and what policy approved (item 232), 29 Dec 2026. One screen
 * and one reason for a company's sale types and its move; the server checks, stores and audits every part on its own, and
 * refuses the parts this person may not decide whatever is ticked here. */

const MARK = { ok: "Ready", info: "Note", warning: "Check", blocker: "Blocked", waiting: "Decided here" };
const MARK_STYLE = { ok: "text-emerald-800", info: "text-slate-700", warning: "text-amber-900", blocker: "text-red-800", waiting: "text-slate-700" };

/** Brings the item a link names into view. */
export function useFocused(on) {
  const ref = useRef(null);
  useEffect(() => { if (on) { ref.current?.scrollIntoView?.({ block: "start" }); ref.current?.focus?.({ preventScroll: true }); } }, [on]);
  return ref;
}
const CARD = "rounded-xl border bg-white p-4 text-sm focus:outline-none dark:bg-slate-900";
const ring = (on) => (on ? "border-brand-600 ring-2 ring-brand-600" : "border-slate-300 dark:border-slate-700");

function Part({ part, ticked, onTick, details }) {
  const id = useId();
  const [open, setOpen] = useState(false);
  return (
    <li className="py-2" data-testid={`part-${part.key}`}>
      <div className="flex flex-wrap items-start gap-x-3 gap-y-1">
        <input id={id} type="checkbox" className="mt-1 h-4 w-4 shrink-0" checked={ticked} disabled={!part.can_decide} onChange={(e) => onTick(e.target.checked)} />
        <div className="min-w-0 flex-1 basis-52">
          <label htmlFor={id} className={`font-semibold ${STRONG}`}>{part.label}</label>
          <p className={`text-xs ${MUTED}`}>From {shortDate(part.effective_from) || part.effective_from}</p>
          {!part.can_decide && <p className="text-xs text-amber-900 dark:text-amber-200">{part.reason_if_not}{part.who_can_decide?.length ? ` Who can: ${part.who_can_decide.join(", ")}.` : ""}</p>}
          {(part.problems || []).map((p) => <p key={p} className="text-xs font-medium text-red-800 dark:text-red-300">{p}</p>)}
        </div>
        {details && <button type="button" aria-expanded={open} onClick={() => setOpen((v) => !v)} className="text-xs font-semibold text-sky-700 underline underline-offset-2 dark:text-sky-300">{open ? "Hide details" : "Show details"}<span className="sr-only"> of {part.label}</span></button>}
      </div>
      {open && details}
    </li>
  );
}

/** One suggestion for the ticked requests (item 328): the move's facts name the sale types too, so they stand for both. */
function bundleHelp(chosen) {
  const move = chosen.find((p) => p.kind === "regime_migration");
  const rows = move ? [move] : chosen;
  return rows.length ? { staff: true, action: "approve", type: rows[0].kind, ids: rows.map((p) => p.id) } : null;
}

export function SetupBundle({ bundle, focused, busy, onDecide, detailsOf }) {
  const ref = useFocused(focused);
  const open = bundle.parts.filter((p) => p.can_decide);
  const [off, setOff] = useState([]);                           // what was unticked: a part is on until somebody takes it off
  const [asking, setAsking] = useState(null);
  const chosen = open.filter((p) => !off.includes(p.key));
  const all = chosen.length === bundle.parts.length;
  const count = all ? `all ${chosen.length}` : `${chosen.length} of ${bundle.parts.length}`;
  const d = bundle.dry_run?.summary || bundle.dry_run;
  const reg = bundle.registration;
  const titleId = useId();
  return (
    <li ref={ref} tabIndex={-1} aria-labelledby={titleId} data-testid={`bundle-${bundle.id}`} className={`${CARD} ${ring(focused)}`}>
      <h3 id={titleId} className={`text-base font-bold ${STRONG}`}>{bundle.title}</h3>
      <p className={MUTED}>{bundle.organization_name}. Asked by {bundle.proposed_by_label || "an unknown account"}{bundle.proposed_at ? `, ${formatDateTime(bundle.proposed_at)}` : ""}.</p>
      {bundle.move_reason && <p className={MUTED}>Reason for the move: {bundle.move_reason}</p>}
      {bundle.move_chain?.length > 0 && <MoveSteps steps={bundle.move_chain} label="Who did each step of the move" />}
      <ul className="mt-2 divide-y divide-slate-200 border-y border-slate-200 dark:divide-slate-700 dark:border-slate-700" aria-label="Requests in this setup">
        {bundle.parts.map((p) => <Part key={p.key} part={p} ticked={p.can_decide && !off.includes(p.key)} details={detailsOf?.(p)}
          onTick={(on) => setOff((o) => (on ? o.filter((k) => k !== p.key) : [...o, p.key]))} />)}
      </ul>
      <div className="mt-3 grid gap-3 md:grid-cols-2">
        <section>
          <h4 className={`text-xs font-bold uppercase tracking-wide ${STRONG}`}>Readiness checklist</h4>
          <ul className="mt-1 space-y-0.5 text-xs">
            {reg && <li><span className="font-semibold">Registration: </span>{reg.registration_number}, from {shortDate(reg.valid_from) || reg.valid_from}</li>}
            {(bundle.checklist || []).map((r) => (
              <li key={r.key}><span className={`font-semibold ${MARK_STYLE[r.status] || MARK_STYLE.info} dark:text-slate-100`}>{MARK[r.status] || r.status}: </span>{r.label}{r.count ? ` (${r.count})` : ""}</li>
            ))}
          </ul>
        </section>
        <section>
          <h4 className={`text-xs font-bold uppercase tracking-wide ${STRONG}`}>Dry run on recent invoices</h4>
          <p className="mt-1 text-xs">{d ? dryRunText(d, `${d.checked} checked, ${d.differ} would differ, ${d.not_determined} not determined.`) : "Shown when the move is part of the setup."}</p>
        </section>
      </div>
      {bundle.note && <p className={`mt-2 text-xs ${MUTED}`}>{bundle.note}</p>}
      <div className="mt-3 flex flex-wrap items-center gap-2">
        <Button variant="primary" size="sm" disabled={!chosen.length || busy} loading={busy === "approve"} onClick={() => setAsking("approve")}>Approve {chosen.length ? count : "…"}</Button>
        <Button size="sm" disabled={!chosen.length || busy} loading={busy === "reject"} onClick={() => setAsking("reject")}>Reject {chosen.length ? count : "…"}</Button>
        {!chosen.length && <span className={`text-xs ${MUTED}`}>{open.length ? "Tick at least one request." : open.length === 0 && bundle.parts[0]?.reason_if_not}</span>}
      </div>
      {asking && <ReasonModal open item={bundle.title} title={`${asking === "reject" ? "Reject" : "Approve"} ${count}`} submitLabel={asking === "reject" ? "Reject" : "Approve"}
        busy={false} error={null} minLength={DECISION_REASON_MIN} onCancel={() => setAsking(null)} help={asking === "approve" ? bundleHelp(chosen) : null}
        description={`One reason for ${chosen.length === 1 ? "this request" : `these ${chosen.length} requests`}. Each one is recorded separately. What you did not tick keeps waiting.`}
        onSubmit={(reason) => { const approve = asking === "approve"; setAsking(null); onDecide(bundle, chosen, approve, reason); }}>
        <ul className="list-disc pl-5 text-sm">{chosen.map((p) => <li key={p.key}>{p.label}</li>)}</ul>
      </ReasonModal>}
    </li>
  );
}

function PolicyRow({ item, focused, onReverse }) {
  const ref = useFocused(focused);
  const m = item.market || {};
  return (
    <li ref={ref} tabIndex={-1} data-testid={`policy-${item.id}`} className={`${CARD} ${ring(focused)}`}>
      <p className={`font-semibold ${STRONG}`}>#{item.id} · {item.organization_name} · {item.seller_entity?.legal_name}</p>
      <p className={MUTED}>{[`${m.jurisdiction_code || ""} ${m.tax_type || ""}`.trim(), m.transaction_class && shortClassLabel(m.transaction_class)].filter(Boolean).join(" · ")}. From {shortDate(m.effective_from) || m.effective_from}.</p>
      <p className={MUTED}>{item.decision_reason || "Approved by policy."}</p>
      {item.not_you ? <p className="mt-1 text-xs text-amber-900 dark:text-amber-200">You can't reverse this one: {item.not_you}</p>
        : <Button size="sm" className="mt-2" onClick={() => onReverse(item)}>Reverse<span className="sr-only"> the approval of #{item.id}</span></Button>}
    </li>
  );
}

/** What policy approved, so a person sees every one and can take it back. Not shown while there is none. */
export function PolicyApprovals({ items, focus, onReverse, error }) {
  const [asking, setAsking] = useState(null);
  if (!items.length) return null;
  return (
    <section aria-labelledby="by-policy" className="mt-6">
      <h2 id="by-policy" className={`text-base font-bold ${STRONG}`}>Approved by policy ({items.length})</h2>
      <p className={`mb-2 text-sm ${MUTED}`}>Standard requests that passed every check. After a reversal, new invoices of that sale type are held until a person approves a new request.</p>
      <InlineError message={error} />
      <ul className="space-y-3">{items.map((i) => <PolicyRow key={i.id} item={i} focused={String(i.id) === String(focus)} onReverse={setAsking} />)}</ul>
      <ReasonModal open={Boolean(asking)} help={asking ? { staff: true, action: "request", type: "policy_reversal", ids: [asking.id] } : null} item={asking ? `#${asking.id} · ${asking.organization_name}` : null} title="Reverse this approval" submitLabel="Reverse" busy={false} error={null}
        minLength={DECISION_REASON_MIN} description="The organization's admins see your reason. Issued invoices never change." onCancel={() => setAsking(null)}
        onSubmit={(reason) => { const i = asking; setAsking(null); onReverse(i, reason); }} />
    </section>
  );
}
