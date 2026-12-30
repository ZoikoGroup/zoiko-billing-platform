import { useCallback, useEffect, useState } from "react";
import { Button } from "../../components/billing-ui";
import { platformRolesOf } from "../../config/roles";
import { canApproveTaxRegistry, canWriteTaxRegistry } from "./access";
import { shortClassLabel } from "./gates";
import { decideMarketPause, listMarketPauses, requestMarketPause } from "./taxRegistryService";
import { DECISION_REASON_MIN, InlineError, MUTED, PANEL, ReasonModal, STRONG, TaxStatusBadge, formatDateTime, usePeopleNames, useStepUp, useSuccessToast } from "./shared";
import { ACTION_HELP, ButtonHelp, REJECT_START, WhoCan, plainError, useActions } from "./guide";

const STATE_TEXT = {
  OPEN: "Open. New invoices can be issued.",
  PAUSED: "Paused. New invoices are held until it is resumed.",
  PARTLY_PAUSED: "Partly paused. Some sale types are still open.",
  SUSPENDED: "Every sale type was suspended separately. Open them one by one below.",
  NOT_OPEN: "Not open yet.",
};
/** What the request covers: the waiting versions once there are any, else every open sale type (item 180). */
const itemOf = (state, waiting) => [waiting?.versions?.length ? waiting.versions.map((id) => `#${id}`).join(", ") : null, state.name,
  (state.sale_types || []).map((t) => shortClassLabel(t.transaction_class)).join(", ")].filter(Boolean).join(" · ");
const BADGE = { OPEN: "ACTIVE", PAUSED: "PAUSED", PARTLY_PAUSED: "PAUSED", SUSPENDED: "SUSPENDED" };
const DONE = {
  pause: "Sent. Next: a Tax Publisher who didn't ask for it approves the pause. Nothing has stopped yet.",
  resume: "Sent. Next: a Tax Publisher who didn't ask for it approves it. Nothing has opened yet.",
  approve: "Approved. It is in effect now.", reject: "Rejected. Nothing changed. The person who asked sees your reason.",
};

/** Item 111: pause or resume every sale type of a country in one request. A Tax Reviewer asks, a different Tax Publisher decides.
 *  One card for each country that is open, paused or waiting for a decision. */
export default function MarketPauseCard({ user, onChanged }) {
  const [countries, setCountries] = useState([]);
  const [error, setError] = useState(null);
  const load = useCallback(() => listMarketPauses().then((r) => { setCountries(r?.items || []); setError(null); })
    .catch((e) => setError(plainError(e, "Couldn't load which countries are open or paused."))), []);
  useEffect(() => { load(); }, [load]);
  return (
    <>
      <InlineError message={error} />
      {countries.map((c) => <CountryPause key={c.country} initial={c} user={user} onChanged={onChanged} />)}
    </>
  );
}

function CountryPause({ initial, user, onChanged }) {
  const [state, setState] = useState(initial);
  const toast = useSuccessToast();
  const actions = useActions({ onDone: (next) => { setState(next); onChanged?.(); }, toast, done: (key) => DONE[key] });
  const asking = actions.asking; // pause | resume | approve | reject
  const busy = Boolean(actions.busy);
  const stepUp = useStepUp();
  const nameOf = usePeopleNames();
  const roles = platformRolesOf(user);
  const { country, label, name } = state;
  const waiting = state.waiting;
  const verb = waiting?.action === "resume" ? "Resume" : "Pause";
  const mine = waiting && user?.id === waiting.requested_by;
  const submit = (reason) => {
    const action = asking;
    actions.stopAsking();
    actions.act(action, () => (action === "pause" || action === "resume" ? requestMarketPause(country, { action, reason })
      : action === "approve" ? stepUp.run((body) => decideMarketPause(country, { approve: true, reason, ...body }))
        : decideMarketPause(country, { approve: false, reason })), reason);
  };
  const canAsk = !waiting && canWriteTaxRegistry(roles);
  const canPause = canAsk && ["OPEN", "PARTLY_PAUSED"].includes(state.state);
  const canResume = canAsk && ["PAUSED", "PARTLY_PAUSED"].includes(state.state);
  const canDecide = waiting && canApproveTaxRegistry(roles);
  const help = [
    canPause && [`Pause ${name}`, ACTION_HELP.pause.pause], canResume && [`Resume ${name}`, ACTION_HELP.pause.resume],
    canDecide && ["Reject", ACTION_HELP.pause.reject], canDecide && [`Approve: ${verb.toLowerCase()} ${name}`, ACTION_HELP.pause.approve],
  ].filter(Boolean);
  const modal = {
    pause: [`Pause ${name}`, `Asks a different person to suspend all ${label} sale types at once. Issued invoices, PDFs and credit notes keep working.`],
    resume: [`Resume ${name}`, "Asks a different person to open again the sale types that this pause closed. Any that were suspended separately stay suspended."],
    approve: [`Approve: ${verb.toLowerCase()} ${name}`, `This takes effect at once for every company that charges ${name}. Approving needs MFA.`],
    reject: [`Reject: ${verb.toLowerCase()} ${name}`, "Nothing changes. The person who asked sees your reason."],
  }[asking] || ["", ""];

  return (
    <section className={PANEL} aria-labelledby={`pause-${country}-title`}>
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-2">
            <h2 id={`pause-${country}-title`} className={`text-lg font-bold ${STRONG}`}>{name}</h2>
            {BADGE[state.state] && <TaxStatusBadge status={BADGE[state.state]} />}
          </div>
          <p className={`text-sm ${STRONG}`} aria-live="polite">{STATE_TEXT[state.state]}</p>
          {state.paused_reason && state.state !== "OPEN" && (
            <p className={`text-sm ${MUTED}`}>Paused {formatDateTime(state.paused_at)}: {state.paused_reason}</p>
          )}
          {state.state !== "SUSPENDED" && state.suspended_separately?.length > 0 && (
            <p className={`text-sm ${MUTED}`}>
              Suspended separately, and not reopened by Resume: {state.suspended_separately.map((s) =>
                shortClassLabel(s.transaction_class) + (s.jurisdiction === country ? "" : ` (${s.jurisdiction})`)).join(", ")}.
            </p>
          )}
          {waiting && (
            <p className={`mt-1 text-sm ${STRONG}`}>
              {verb} requested by {nameOf(waiting.requested_by)} on {formatDateTime(waiting.requested_at)}: {waiting.reason}
            </p>
          )}
          {waiting && (
            <div className="mt-1 space-y-1">
              <p className={`text-sm ${STRONG}`}><span className="font-semibold">Next:</span> approve or reject this request.</p>
              <WhoCan role="checker" version={{ maker_user_id: waiting.requested_by }} user={user} />
            </div>
          )}
          {state.scheduled?.length > 0 && (
            <p className="mt-1 text-sm text-amber-900 dark:text-amber-200">
              A scheduled {label} version (#{state.scheduled.join(", #")}) will take effect at its own time, also during a pause. Cancel it below if it must not.
            </p>
          )}
        </div>
        <div className="space-y-2 max-sm:w-full sm:max-w-sm">
          <div className="flex flex-wrap gap-2 sm:justify-end max-sm:[&>*]:min-h-11 max-sm:[&>*]:flex-1">
            {canPause && <Button variant="danger" size="sm" disabled={busy} title={ACTION_HELP.pause.pause} onClick={() => actions.ask("pause")}>Pause {name}</Button>}
            {canResume && <Button variant="primary" size="sm" disabled={busy} title={ACTION_HELP.pause.resume} onClick={() => actions.ask("resume")}>Resume {name}</Button>}
            {canDecide && (
              <>
                <Button size="sm" disabled={busy || mine} title={ACTION_HELP.pause.reject} onClick={() => actions.ask("reject", { text: REJECT_START, mustAdd: true })}>Reject</Button>
                <Button variant="primary" size="sm" disabled={busy || mine} title={ACTION_HELP.pause.approve} onClick={() => actions.ask("approve")}>Approve: {verb.toLowerCase()} {name}</Button>
              </>
            )}
          </div>
          <ButtonHelp items={help} />
        </div>
      </div>
      <InlineError message={actions.error} />
      <ReasonModal {...actions.dialog} item={itemOf(state, waiting)} busy={false} minLength={DECISION_REASON_MIN} title={modal[0]}
                   help={asking && asking !== "reject" ? { staff: true, action: asking === "approve" ? "approve" : "request", type: "market_pause", flag: country, mode: asking === "approve" ? undefined : asking } : null} description={modal[1]}
                   submitLabel={{ approve: "Approve", reject: "Reject" }[asking] || "Send for approval"}
                   onCancel={actions.stopAsking} onSubmit={submit} />
      {stepUp.modal}
      {toast.element}
    </section>
  );
}
