import { useState } from "react";
import { approveTogether } from "../../service/myWorkService";
import RequestCard, { tickable } from "./RequestCard";
import TogetherDialog from "./TogetherDialog";

const KIND = { credit_note: "credit notes", refund: "refunds", write_off: "write-offs", debit_note: "debit notes", tax_adjustment: "tax adjustments" };

/** The requests this person decides, as cards. Two or more routine ones of one kind can be ticked and approved with one reason
 *  (item 299); a flagged one has no tick, because it needs its own look. */
export default function RequestList({ items, now, onReview, onDecide, onDone, testId, together = false }) {
  const [ticked, setTicked] = useState([]);
  const [asking, setAsking] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const chosen = items.filter((i) => ticked.includes(i.key) && tickable(i));
  const kind = chosen[0]?.type;
  const several = Object.fromEntries(Object.keys(KIND).map((t) => [t, items.filter((i) => i.type === t && tickable(i)).length > 1]));
  const tickFor = (item) => {
    if (!together || !several[item.type]) return null;                      // nothing to approve it together with
    if (!tickable(item)) return { checked: false, why: "check this one on its own" };
    return { checked: ticked.includes(item.key), why: kind && kind !== item.type ? `finish the ${KIND[kind]} you ticked first` : null,
      onChange: () => setTicked((t) => (t.includes(item.key) ? t.filter((k) => k !== item.key) : [...t, item.key])) };
  };
  const submit = async (reason) => {
    setBusy(true); setError(null);
    try {
      const { results } = await approveTogether(chosen, reason);
      const refused = results.filter((r) => r.state !== "approved");
      const approved = results.length - refused.length;
      setAsking(false); setTicked([]);
      onDone({ approved, refused });
    } catch (err) { setError(err?.message || "The requests could not be approved."); } finally { setBusy(false); }
  };
  return (
    <>
      <ul className="space-y-3" data-testid={testId}>{items.map((i) => <RequestCard key={i.key} item={i} now={now} onReview={onReview} onDecide={onDecide} tick={tickFor(i)} />)}</ul>
      {chosen.length ? (
        <div role="region" aria-label="Ticked requests" data-testid="together-bar"
          className="sticky bottom-3 z-10 mt-3 flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-blue-200 bg-blue-50 p-3 shadow-lg">
          <p className="text-sm font-semibold text-blue-950">{chosen.length} {chosen.length === 1 ? KIND[kind].replace(/s$/, "") : KIND[kind]} ticked</p>
          <div className="flex flex-1 flex-wrap justify-end gap-2">
            <button type="button" onClick={() => setTicked([])} className="min-h-11 rounded-lg px-3 text-sm font-semibold text-blue-900 underline focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-600">Untick all</button>
            <button type="button" disabled={chosen.length < 2} onClick={() => { setError(null); setAsking(true); }} title={chosen.length < 2 ? "Tick at least two" : undefined}
              className="min-h-11 rounded-lg bg-blue-700 px-4 text-sm font-semibold text-white hover:bg-blue-800 disabled:opacity-50 focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-600 focus-visible:ring-offset-2">Approve together</button>
          </div>
        </div>
      ) : null}
      {asking ? <TogetherDialog items={chosen} busy={busy} error={error} onCancel={() => setAsking(false)} onSubmit={submit} /> : null}
    </>
  );
}

/** What to say after approving together: how many went through, and each one that did not with its reason. */
export function TogetherResult({ approved, refused }) {
  return (
    <>
      {approved} approved.{refused.length ? <> {refused.length} not approved: {refused.map((r) => `${r.title} (${r.message})`).join("; ")}</> : null}
    </>
  );
}
