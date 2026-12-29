import { useCallback, useEffect, useState } from "react";
import { Button } from "../../components/billing-ui";
import { platformRolesOf } from "../../config/roles";
import { MAKER_REASON, canApproveTaxRegistry, canWriteTaxRegistry } from "./access";
import { shortClassLabel } from "./gates";
import { decideMarketPause, listMarketPauses, requestMarketPause } from "./taxRegistryService";
import { DECISION_REASON_MIN, InlineError, MUTED, PANEL, ReasonModal, STRONG, formatDateTime, usePeopleNames, useStepUp } from "./shared";

const STATE_TEXT = {
  OPEN: "Open. New invoices can be issued.",
  PAUSED: "Paused. New invoices are held until it is resumed.",
  PARTLY_PAUSED: "Partly paused. Some sale types are still open.",
  SUSPENDED: "Every sale type was suspended separately. Open them one by one below.",
  NOT_OPEN: "Not open yet.",
};

/** Item 111: pause or resume every sale type of a country in one request. A Tax Reviewer asks, a different Tax Publisher decides.
 *  One card for each country that is open, paused or waiting for a decision. */
export default function MarketPauseCard({ user, onChanged }) {
  const [countries, setCountries] = useState([]);
  const [error, setError] = useState(null);
  const load = useCallback(() => listMarketPauses().then((r) => { setCountries(r?.items || []); setError(null); })
    .catch((e) => setError(e?.message || "Couldn't load which countries are open or paused.")), []);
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
  const [error, setError] = useState(null);
  const [busy, setBusy] = useState(false);
  const [asking, setAsking] = useState(null); // pause | resume | approve | reject
  const stepUp = useStepUp();
  const nameOf = usePeopleNames();
  const roles = platformRolesOf(user);
  const { country, label, name } = state;
  const waiting = state.waiting;
  const verb = waiting?.action === "resume" ? "Resume" : "Pause";
  const mine = waiting && user?.id === waiting.requested_by;
  const submit = async (reason) => {
    const action = asking;
    setAsking(null); setBusy(true); setError(null);
    try {
      const next = action === "pause" || action === "resume" ? await requestMarketPause(country, { action, reason })
        : action === "approve" ? await stepUp.run((body) => decideMarketPause(country, { approve: true, reason, ...body }))
          : await decideMarketPause(country, { approve: false, reason });
      if (next) { setState(next); onChanged?.(); }
    } catch (e) { setError(e?.message || "The action failed."); } finally { setBusy(false); }
  };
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
          <h2 id={`pause-${country}-title`} className={`text-lg font-bold ${STRONG}`}>{name}</h2>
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
          {waiting && canApproveTaxRegistry(roles) && mine && <p className={`text-sm ${MUTED}`}>{MAKER_REASON}</p>}
          {state.scheduled?.length > 0 && (
            <p className="mt-1 text-sm text-amber-900 dark:text-amber-200">
              A scheduled {label} version (#{state.scheduled.join(", #")}) will take effect at its own time, also during a pause. Cancel it below if it must not.
            </p>
          )}
        </div>
        <div className="flex flex-wrap gap-2">
          {!waiting && canWriteTaxRegistry(roles) && ["OPEN", "PARTLY_PAUSED"].includes(state.state) && (
            <Button variant="danger" size="sm" disabled={busy} onClick={() => setAsking("pause")}>Pause {name}</Button>)}
          {!waiting && canWriteTaxRegistry(roles) && ["PAUSED", "PARTLY_PAUSED"].includes(state.state) && (
            <Button variant="primary" size="sm" disabled={busy} onClick={() => setAsking("resume")}>Resume {name}</Button>)}
          {waiting && canApproveTaxRegistry(roles) && (
            <>
              <Button variant="primary" size="sm" disabled={busy || mine} onClick={() => setAsking("approve")}>Approve: {verb.toLowerCase()} {name}</Button>
              <Button size="sm" disabled={busy || mine} onClick={() => setAsking("reject")}>Reject</Button>
            </>
          )}
        </div>
      </div>
      <InlineError message={error} />
      <ReasonModal open={Boolean(asking)} busy={false} error={null} minLength={DECISION_REASON_MIN} title={modal[0]} description={modal[1]}
                   submitLabel={{ approve: "Approve", reject: "Reject" }[asking] || "Send for approval"}
                   onCancel={() => setAsking(null)} onSubmit={submit} />
      {stepUp.modal}
    </section>
  );
}
