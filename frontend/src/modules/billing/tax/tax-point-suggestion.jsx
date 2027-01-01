import { useId, useState } from "react";
import FullLabelSelect from "../../../components/FullLabelSelect";

import { Button } from "../../../components/billing-ui";
import { governedTaxApi } from "../../../service/billingService";
import { formatDisplayCurrency, formatDisplayDate } from "../../../utils/billing-helpers";

/* UK subscription drafts (setting UK_CONTINUOUS_TAX_POINT, off by default): the suggested tax date, with the reason for each part.
 * The server works everything out. Nothing is saved until a person presses the button; typing another date always works too. */

const money = (v) => formatDisplayCurrency(v, "—", "GBP");
const startAnswers = (point) => Object.fromEntries((point.payments || []).map((p) => {
  const a = (point.answers || []).find((x) => x.payment_id === p.payment_id);
  return [p.payment_id, a ? { line_id: a.line_id ?? "", amount: String(a.amount), use: Number(a.amount) > 0 ? "yes" : "no" } : { line_id: "", amount: "", use: "" }];
}));

export default function TaxPointSuggestion({ invoiceId, point, onConfirmed }) {
  const id = useId();
  const [checked, setChecked] = useState(null);                 // the answer of the last check, instead of `point`
  const [from, setFrom] = useState(point);
  const [answers, setAnswers] = useState(() => startAnswers(point));
  const [dirty, setDirty] = useState(false);
  const [busy, setBusy] = useState(null);
  const [error, setError] = useState(null);
  if (from !== point) { setFrom(point); setChecked(null); setAnswers(startAnswers(point)); setDirty(false); }
  const now = checked || point;

  if (now.state === "confirmed") {
    return (
      <div data-testid="tax-point-confirmed" className="space-y-2 rounded-xl border border-slate-200 p-3 text-sm">
        <p className="font-medium text-slate-900">Confirmed tax date: {formatDisplayDate(now.tax_date)}</p>
        <Slices slices={now.slices} />
      </div>
    );
  }

  const payments = now.payments || [];
  const lines = now.lines || [];
  const set = (pid, patch) => { setDirty(true); setAnswers((a) => ({ ...a, [pid]: { ...a[pid], ...patch } })); };
  const unanswered = payments.some((p) => { const a = answers[p.payment_id]; return !a?.use || (a.use === "yes" && !(Number(a.amount) > 0)); });
  const body = () => payments.map((p) => {
    const a = answers[p.payment_id];
    return a.use === "yes" ? { payment_id: p.payment_id, line_id: Number(a.line_id || lines[0]?.line_id), amount: a.amount } : { payment_id: p.payment_id, line_id: null, amount: "0" };
  });
  const run = async (what, call) => {
    setBusy(what); setError(null);
    try { await call(); } catch (e) { setError(e?.message || "It could not be saved. Try again."); } finally { setBusy(null); }
  };
  const check = () => run("check", async () => { setChecked((await governedTaxApi.checkTaxPoint(invoiceId, body())).tax_point); setDirty(false); });
  const confirm = () => run("confirm", async () => { await governedTaxApi.confirmTaxPoint(invoiceId, now.basis, body()); await onConfirmed?.(); });

  return (
    <section aria-labelledby={`${id}-h`} data-testid="tax-point-suggestion" className="space-y-3 rounded-xl border border-blue-200 bg-blue-50 p-4 text-sm text-blue-950">
      <div>
        <h5 id={`${id}-h`} className="font-semibold">{now.again ? "Confirm the tax date again" : "Suggested tax date"}</h5>
        <p className="mt-0.5 text-xs">{now.again ? "The invoice or a payment changed after the date was confirmed. " : ""}Based on Zoiko&apos;s own rules, which are still waiting for Tax approval. You decide: confirm it, or type another date below.</p>
      </div>
      {payments.length > 0 && (
        <fieldset className="space-y-2">
          <legend className="font-medium">Was any of this paid for this invoice?</legend>
          {payments.map((p) => {
            const a = answers[p.payment_id] || {};
            const key = `${id}-${p.payment_id}`;
            return (
              <div key={p.payment_id} role="group" aria-label={`Payment ${p.number}`} className="flex flex-wrap items-center gap-x-4 gap-y-2 rounded-lg bg-white p-2">
                <span className="min-w-0 flex-1 basis-48">{p.number}: received {formatDisplayDate(p.received)}, {formatDisplayCurrency(p.free, "—", p.currency || "GBP")} free</span>
                <label className="inline-flex min-h-9 items-center gap-1.5"><input type="radio" name={key} checked={a.use === "no"} onChange={() => set(p.payment_id, { use: "no" })} /> No</label>
                <label className="inline-flex min-h-9 items-center gap-1.5"><input type="radio" name={key} checked={a.use === "yes"} onChange={() => set(p.payment_id, { use: "yes" })} /> Yes</label>
                {a.use === "yes" && (<>
                  <label className="inline-flex items-center gap-1.5">Amount £
                    <input inputMode="decimal" value={a.amount} onChange={(e) => set(p.payment_id, { amount: e.target.value.trim() })}
                      className="w-24 rounded-lg border border-slate-400 bg-white px-2 py-1.5" /></label>
                  {lines.length > 1 && (
                    <label className="inline-flex items-center gap-1.5">Line
                      <FullLabelSelect value={a.line_id || lines[0].line_id} onChange={(e) => set(p.payment_id, { line_id: e.target.value })} className="max-w-48 rounded-lg border border-slate-400 bg-white px-2 py-1.5">
                        {lines.map((l) => <option key={l.line_id} value={l.line_id}>{l.line_number}. {l.description}</option>)}
                      </FullLabelSelect></label>
                  )}
                </>)}
              </div>
            );
          })}
          {dirty && <Button variant="secondary" size="sm" disabled={unanswered} loading={busy === "check"} onClick={check}>Check the dates</Button>}
        </fieldset>
      )}
      {!dirty && now.slices?.length > 0 && <Slices slices={now.slices} />}
      {!dirty && now.reasons?.length > 0 && (
        <div role="status">
          <p className="font-medium">No date can be suggested yet</p>
          <ul className="list-disc pl-5">{now.reasons.map((r) => <li key={r.code + r.message}>{r.message}</li>)}</ul>
        </div>
      )}
      {error && <p role="alert" className="font-medium text-red-800">{error}</p>}
      {now.can_confirm && !dirty && (
        <Button variant="primary" loading={busy === "confirm"} onClick={confirm}>Confirm {formatDisplayDate(now.tax_date)} as the tax date</Button>
      )}
    </section>
  );
}

function Slices({ slices }) {
  return (
    <ul className="space-y-1.5" aria-label="Parts and their dates">
      {slices.map((s, i) => (
        <li key={i} className="rounded-lg bg-white p-2 text-slate-900">
          <span className="font-medium">Line {s.line_number}: {formatDisplayDate(s.tax_point)}</span>
          <span className="tabular-nums"> · {money(s.gross)} with VAT, of which VAT {money(s.vat)} at {Number(s.rate)}%</span>
          <span className="block text-xs text-slate-600">{s.reason}</span>
        </li>
      ))}
    </ul>
  );
}
