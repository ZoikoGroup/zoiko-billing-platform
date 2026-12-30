import { forgetReason } from "../../service/reasonNote";
import SmartReason from "../../components/SmartReason";
import { useId, useState } from "react";

import { Button, FORM_CONTROL_CLASS, Field, Modal } from "../../components/billing-ui";
import { DECISION_REASON_MIN, InlineError, MUTED, STRONG, countryName, useStepUp } from "./shared";
import { plainError } from "./guide";
import { decideMarkets } from "./taxRegistryService";
import { actionsChanged } from "../../service/myActionsService";

/* Item 223 (29 Dec 2026): several markets of one country, decided on one screen with one reason and one authenticator code.
 * The server checks, records and audits each market on its own; one that is refused doesn't stop the others. Every market
 * shows its own gates here, so nothing is decided from a list without its content. */

const WORDS = { approve: ["Approve", "Approved"], reject: ["Reject", "Rejected"], publish: ["Publish", "Published"] };

/** Two or more markets of the same country and tax this person may decide: [{key, title, items}]. */
export function marketGroups(items, { country, tax = () => "" }) {
  const groups = new Map();
  for (const i of items) {
    const key = `${country(i)}|${tax(i)}`;
    if (!groups.has(key)) groups.set(key, { key, country: country(i), items: [] });
    groups.get(key).items.push(i);
  }
  return [...groups.values()].filter((g) => g.items.length > 1);
}

export function MarketBatch({ group, actions, labelOf, contentOf, waitingWord = "wait for you", onDone }) {
  const id = useId();
  const stepUp = useStepUp();
  const [open, setOpen] = useState(false);
  const [off, setOff] = useState([]);
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(null);
  const [error, setError] = useState(null);
  const [refused, setRefused] = useState([]);
  const place = countryName(group.country) || group.country;
  const chosen = group.items.filter((i) => !off.includes(i.id));
  const short = reason.trim().length < DECISION_REASON_MIN;
  const start = () => { setOff([]); setReason(""); setError(null); setRefused([]); setOpen(true); };
  const run = async (action) => {
    setBusy(action); setError(null);
    if (action === "reject") forgetReason();                // a rejection is the person's own words
    try {
      const out = await stepUp.run((body) => decideMarkets(action, { ids: chosen.map((i) => i.id), reason: reason.trim(), ...body }));
      if (!out) return;
      const bad = out.items.filter((i) => i.result === "error");
      const good = out.items.length - bad.length;
      actionsChanged();
      setRefused(bad);
      if (!bad.length) setOpen(false);
      onDone(good ? `${WORDS[action][1]} ${good} of ${out.items.length} markets of ${place}.${action === "approve" ? " Next: publish them." : ""}` : null);
    } catch (err) { setError(plainError(err, "The decision failed.")); } finally { setBusy(null); }
  };
  return (
    <div data-testid={`batch-${group.country}`} className="mb-3 flex flex-wrap items-center justify-between gap-3 rounded-xl border border-blue-200 bg-blue-50 p-3 text-sm dark:border-blue-800 dark:bg-blue-950">
      <p className={`min-w-0 flex-1 basis-60 ${STRONG}`}><strong>{group.items.length} markets of {place}</strong> {waitingWord}. You can decide them on one screen.</p>
      <Button size="sm" variant="primary" onClick={start}>{actions.map((a) => WORDS[a][0]).join(" or ").replace("or R", "or r")} together<span className="sr-only">: markets of {place}</span></Button>
      {open && (
        <Modal open onClose={() => !busy && setOpen(false)} size="lg" title={`${group.items.length} markets of ${place}`} ariaLabel={`Markets of ${place}`}
          description="Check each market. One reason goes to all the ticked ones, and each one is recorded separately."
          footer={<>
            <Button onClick={() => setOpen(false)} disabled={Boolean(busy)}>Close</Button>
            {[...actions].reverse().map((a) => (
              <Button key={a} variant={a === "reject" ? "danger" : "primary"} loading={busy === a} disabled={Boolean(busy) || !chosen.length || short} aria-describedby={short || !chosen.length ? `${id}-why` : undefined}
                onClick={() => run(a)}>{WORDS[a][0]} {chosen.length === group.items.length ? `all ${chosen.length}` : `${chosen.length} of ${group.items.length}`}</Button>
            ))}
          </>}>
          <div className="relative space-y-4 text-sm">
            <InlineError message={error} />
            {refused.length > 0 && (
              <ul role="alert" className="space-y-1 rounded-lg bg-red-50 p-3 text-red-900">{refused.map((r) => <li key={r.id}><strong>{r.label}:</strong> {r.message}</li>)}</ul>
            )}
            <ul aria-label="Markets" className="space-y-3">
              {group.items.map((i) => (
                <li key={i.id} data-testid={`batch-item-${i.id}`} className="rounded-xl border border-slate-200 p-3 dark:border-slate-700">
                  <label className={`flex items-start gap-2 font-semibold ${STRONG}`}>
                    <input type="checkbox" className="mt-0.5 h-4 w-4 shrink-0" checked={!off.includes(i.id)} onChange={(e) => setOff((o) => (e.target.checked ? o.filter((x) => x !== i.id) : [...o, i.id]))} />
                    <span className="min-w-0 break-words">{labelOf(i)}</span>
                  </label>
                  <div className="mt-2">{contentOf(i)}</div>
                </li>
              ))}
            </ul>
            <Field label="Reason" htmlFor={`${id}-r`} required hint={`Kept with every ticked market (at least ${DECISION_REASON_MIN} characters).`}>
              <textarea id={`${id}-r`} autoComplete="off" rows={2} className={FORM_CONTROL_CLASS} value={reason} onChange={(e) => setReason(e.target.value)} />
              <SmartReason label={`Suggested reason to ${actions.includes("publish") ? "publish" : "approve"}`} value={reason} onPick={setReason}
                ask={chosen.length ? { staff: true, action: actions.includes("publish") ? "publish" : "approve", type: "market_availability", ids: chosen.map((i) => i.id) } : null} />
            </Field>
            {(short || !chosen.length) && <p id={`${id}-why`} className={`text-xs ${MUTED}`}>{chosen.length ? `Type a reason of at least ${DECISION_REASON_MIN} characters.` : "Tick at least one market."}</p>}
          </div>
        </Modal>
      )}
      {stepUp.modal}
    </div>
  );
}
