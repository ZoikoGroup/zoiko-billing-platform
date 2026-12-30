import SmartReason from "../../../components/SmartReason";
import { useCallback, useEffect, useId, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { CheckCircle2, FileMinus } from "lucide-react";

import { Button, FORM_CONTROL_CLASS, Modal, Skeleton } from "../../../components/billing-ui";
import { governedTaxApi } from "../../../service/billingService";
import { formatDisplayCurrency } from "../../../utils/billing-helpers";
import { AlreadyCredited, FactList, noteHint, reasonHint, reasonRows } from "../invoicing/credit-note-ui";
import { ReasonMismatch, ReasonTemplates } from "../invoicing/reason-help";

/* Governed credit note (ZB-TAX-ARCH-001 Phase 5d, pilot step 3.4).
 * A credit for a SENT governed invoice is reversed from the invoice's
 * committed tax snapshot: the original components, rates and rounding,
 * never today's rates. The totals on screen are the server's own preview (the
 * same calculation, nothing written). Choose, say why, review in plain words,
 * then submit for approval (redesigned 29 Dec 2026, item 139). Opened by the Credit Notes page when the chosen
 * invoice has an approved tax result (items 91 to 93); nobody picks this form. */

const titleize = (v) => String(v || "").replace(/_/g, " ").toLowerCase().replace(/^\w/, (c) => c.toUpperCase());
const STUCK = ["REVIEW_REQUIRED", "UNCERTAIN", "FAILED"];
const ADJUST_LABEL = {
  PENDING: "Adjusting at the provider…", UNCERTAIN: "Checking the provider…", REMOTE_COMMITTED: "Adjusted at the provider, finishing…",
  DONE: "Adjusted at the provider", REVIEW_REQUIRED: "Provider adjustment needs review", FAILED: "Provider refused the adjustment",
  CANCELLED: "Provider adjustment cancelled", VOIDED: "Provider adjustment voided",
};

/** fraction of a line to credit for `qty` units: exact remainder when it completes the line. */
export function fractionFor(line, qty) {
  const quantity = Number(line.quantity);
  const remaining = Number(line.remaining_fraction);
  if (!(qty > 0) || !(quantity > 0)) return null;
  const f = qty / quantity;
  if (f >= remaining - 1e-9) return String(line.remaining_fraction);
  return f.toFixed(10);
}

export function AdjustStatus({ adjust }) {
  if (!adjust) return null;
  return (
    <span className="text-xs">
      <span className={STUCK.includes(adjust.state) ? "text-red-800 font-semibold" : "text-slate-700"}>
        {ADJUST_LABEL[adjust.state] || titleize(adjust.state)}
      </span>
      {adjust.last_error ? <span className="text-slate-600"> · {adjust.last_error}</span> : null}
      {STUCK.includes(adjust.state) && (
        <> · <Link to="/billing/tax/governance/transactions" className="underline text-brand-700">Open stuck transactions</Link></>
      )}
    </span>
  );
}

const REASON_MIN = 10;
const NOTE_MAX = 1000;
/** "Consulting" of a component is its label: "UK VAT 20%". One word for the whole note: "VAT", "GST", or "tax" when there are several. */
const plainTax = (label) => { const s = String(label || "tax"); const m = s.match(/\b(VAT|CGST|SGST|IGST|UTGST|GST)\b/i); return m ? m[1].toUpperCase() : s; };
export function taxWords(lines = []) {
  const parts = lines.flatMap((l) => l.components || []).filter((c) => Number(c.credited_tax ?? c.tax_amount ?? 0) !== 0 || Number(c.rate_percent) > 0);
  const names = [...new Set(parts.map((c) => plainTax(c.label || c.component_code)))];
  const rates = [...new Set(parts.map((c) => Number(c.rate_percent)))];
  return { name: names.length === 1 ? names[0] : "tax", rates: rates.length && names.length === 1 ? rates.map((r) => `${r}%`).join(" and ") : null };
}

function Hint({ id, text, count, max }) {
  return (
    <p id={id} className="mt-1 flex flex-wrap justify-between gap-x-3 text-xs text-slate-600">
      <span>{text}</span><span className="tabular-nums">{count}{max ? ` / ${max}` : ""}</span>
    </p>
  );
}

export default function GovernedCreditNoteModal({ invoiceId, open, onClose, onCreated, taxLine, reasonPrinted, country }) {
  const base = useId();
  const [data, setData] = useState(null);
  const [mode, setMode] = useState("full");
  const [qty, setQty] = useState({});
  const [reason, setReason] = useState("");
  const [customerNote, setCustomerNote] = useState("");
  const [preview, setPreview] = useState(null);           // { key, result }: the server's own calculation, nothing written
  const [previewError, setPreviewError] = useState(null);
  const [reviewing, setReviewing] = useState(false);
  const [created, setCreated] = useState(null);
  const [busy, setBusy] = useState(null);
  const [error, setError] = useState(null);
  const headingRef = useRef(null);
  const busyRef = useRef(false);
  const cur = data?.currency;
  const money = (v) => formatDisplayCurrency(v, "—", cur);

  const load = useCallback(async () => {
    try { setData(await governedTaxApi.creditable(invoiceId)); setError(null); } catch (err) { setError(err?.message || "The invoice could not be loaded. Try again."); }
  }, [invoiceId]);
  useEffect(() => {
    if (!open) return;
    setPreview(null); setPreviewError(null); setCreated(null); setError(null); setReason(""); setCustomerNote(""); setQty({}); setMode("full"); setReviewing(false);
    load();
  }, [open, load]);

  const openLines = (data?.lines || []).filter((l) => Number(l.remaining_fraction) > 0);
  const leftOf = (l) => Number(l.quantity) * Number(l.remaining_fraction);
  const tooMany = (l) => Number(qty[l.invoice_item_id]) > leftOf(l) + 1e-9;
  const lines = mode === "full"
    ? openLines.map((l) => ({ invoice_item_id: l.invoice_item_id, fraction: String(l.remaining_fraction) }))
    : openLines.map((l) => ({ invoice_item_id: l.invoice_item_id, fraction: fractionFor(l, Number(qty[l.invoice_item_id])) })).filter((l) => l.fraction);
  const key = JSON.stringify(lines);
  const valid = lines.length > 0 && !(mode === "partial" && openLines.some(tooMany));

  // The totals follow what is chosen: always the server's own figures, never worked out here.
  useEffect(() => {
    if (!open || !data || created || !valid) { setPreview(null); setPreviewError(null); return undefined; }
    let live = true;
    const t = setTimeout(() => {
      governedTaxApi.previewCredit(invoiceId, { lines: JSON.parse(key) })
        .then((result) => { if (live) { setPreview({ key, result }); setPreviewError(null); } })
        .catch((err) => { if (live) { setPreview(null); setPreviewError(err?.message || "The totals could not be worked out. Try again."); } });
    }, mode === "full" ? 0 : 350);
    return () => { live = false; clearTimeout(t); };
  }, [open, data, created, valid, key, mode, invoiceId]);
  const totals = preview?.key === key ? preview.result : null;

  useEffect(() => { if (reviewing || created) headingRef.current?.focus(); }, [reviewing, created]);

  const why = !data ? "Loading the invoice." : openLines.some((l) => mode === "partial" && tooMany(l)) ? "One quantity is more than what is left to credit."
    : !lines.length ? "Choose at least one line and a quantity." : reason.trim().length < REASON_MIN ? `Type a reason of at least ${REASON_MIN} characters.`
      : previewError ? "The totals could not be worked out." : !totals ? "Working out the totals…" : null;

  const submit = async () => {
    if (busyRef.current) return;                             // a second click while the first is on its way does nothing
    busyRef.current = true;
    setBusy("confirm"); setError(null);
    try {
      const note = await governedTaxApi.createCredit(invoiceId, {
        lines: JSON.parse(key), reason: reason.trim(), credit_note_type: mode === "full" ? "full_credit" : "partial_credit",
        ...(customerNote.trim() ? { customer_note: customerNote.trim() } : {}),
      });
      setCreated(note);
      onCreated?.(note);
      await load();
    } catch (err) { setError(err?.message || "The credit note could not be submitted. Nothing was created."); }
    finally { busyRef.current = false; setBusy(null); }
  };

  const notes = (data?.credit_notes || []).filter((n) => n.status !== "VOIDED");
  const credited = notes.reduce((sum, n) => sum + Number(n.total_amount || 0), 0);
  const left = data?.total_amount != null ? Math.max(0, Number(data.total_amount) - credited) : null;
  const number = data?.invoice_number;
  const words = taxWords(totals?.lines);
  const printed = Boolean(reasonPrinted) && !(totals && !Number(totals.tax_amount));     // no tax taken back: not an adjustment note
  const plain = totals && (Number(totals.tax_amount)
    ? `${money(totals.tax_amount)} ${words.name} will be taken back from ${number}${words.rates ? ` at ${words.rates}` : ""}, exactly as charged.`
    : `No tax was charged on these lines of ${number}, so none is taken back.`);
  const createdAdjust = created && data?.credit_notes?.find((n) => n.id === created.credit_note_id)?.adjust;
  const approved = String(created?.status || "").toUpperCase() === "APPROVED";

  const footer = created ? <Button variant="primary" onClick={onClose}>Done</Button> : data && !openLines.length ? <Button onClick={onClose}>Close</Button> : data ? (
    <>
      <p id={`${base}-why`} data-testid="disabled-reason" className="mr-auto min-w-0 text-left text-xs font-medium text-slate-700 max-sm:!min-h-0 max-sm:!flex-none max-sm:basis-full">{reviewing ? null : why}</p>
      <Button variant="secondary" disabled={Boolean(busy)} onClick={reviewing ? () => setReviewing(false) : onClose}>{reviewing ? "Back" : "Cancel"}</Button>
      {reviewing
        ? <Button variant="primary" loading={busy === "confirm"} disabled={!totals} onClick={submit}>{busy === "confirm" ? "Working…" : "Submit for approval"}</Button>
        : <Button variant="primary" disabled={Boolean(why)} title={why || undefined} aria-describedby={`${base}-why`} onClick={() => { setError(null); setReviewing(true); }}>Review credit note</Button>}
    </>
  ) : null;

  return (
    <Modal open={open} onClose={busy ? undefined : onClose} title="Create credit note" icon={FileMinus} size="lg" footer={footer}
           description={taxLine || "The tax is taken back from this invoice exactly as it was charged, never at today's rates."}>
      <div className="space-y-5">
        {error && (
          <div role="alert" className="flex flex-wrap items-center gap-3 rounded-lg border border-red-200 bg-red-50 p-3 text-sm text-red-800">
            <span>{error}</span>{!data ? <Button size="sm" variant="secondary" onClick={load}>Try again</Button> : null}
          </div>
        )}
        {!data && !error && (
          <div role="status" aria-label="Loading the invoice" className="space-y-3"><Skeleton className="h-16 w-full" /><Skeleton className="h-24 w-full" /><Skeleton className="h-16 w-full" /></div>
        )}

        {data && !created && (
          <section aria-label="Invoice" data-testid="credit-invoice" className="rounded-xl border border-slate-200 bg-slate-50 p-4">
            <div className="flex flex-wrap items-baseline justify-between gap-x-6 gap-y-1">
              <p className="min-w-0 text-sm text-slate-700 wrap-anywhere"><Link to={`/billing/invoices/${invoiceId}`} className="font-semibold text-slate-900 underline">{number}</Link>{data.customer_name ? ` · ${data.customer_name}` : ""}</p>
              {left != null && <p className="text-sm text-slate-700">Left to credit: <strong className="text-base text-slate-900 tabular-nums">{money(left)}</strong>{credited > 0 ? <span className="text-slate-600"> of {money(data.total_amount)}</span> : null}</p>}
            </div>
            <AlreadyCredited notes={notes} currency={cur} className="mt-2" />
            {notes.filter((n) => n.adjust).map((n) => <p key={n.id} className="mt-1 text-xs">{n.credit_note_number}: <AdjustStatus adjust={n.adjust} /></p>)}
            {data.provider_committed && <p className="mt-2 text-xs text-slate-700">This invoice was committed at the tax provider: the credit also adjusts the provider transaction.</p>}
          </section>
        )}

        {data && !created && !openLines.length && (
          <p role="status" className="rounded-xl border border-violet-200 bg-violet-50 p-4 text-sm font-medium text-violet-900">Everything on this invoice is already credited, so there is nothing left to credit.</p>
        )}

        {data && !created && openLines.length > 0 && !reviewing && (
          <>
            <fieldset>
              <legend className="mb-2 text-sm font-semibold text-slate-900">What to credit</legend>
              <div className="grid gap-2 sm:grid-cols-2">
                {[["full", "Full credit", "Everything not yet credited"], ["partial", "Partial credit", "Choose lines and quantities"]].map(([v, title, text]) => (
                  <label key={v} className={`flex min-h-12 cursor-pointer items-start gap-3 rounded-xl border p-3 focus-within:ring-2 focus-within:ring-brand/40 ${mode === v ? "border-brand-600 bg-brand-50/60" : "border-slate-200 hover:bg-slate-50"}`}>
                    <input type="radio" name={`${base}-mode`} className="mt-1" checked={mode === v} onChange={() => setMode(v)} />
                    <span className="text-sm"><span className="block font-semibold text-slate-900">{title}</span><span className="text-slate-600">{text}</span></span>
                  </label>
                ))}
              </div>
            </fieldset>

            {mode === "partial" && (
              <ul aria-label="Lines to credit" className="divide-y divide-slate-100 rounded-xl border border-slate-200">
                {openLines.map((l) => {
                  const over = tooMany(l), max = Math.round(leftOf(l) * 100) / 100, qid = `${base}-q-${l.invoice_item_id}`;
                  return (
                    <li key={l.invoice_item_id} className="flex flex-wrap items-center justify-between gap-3 p-3">
                      <div className="min-w-0 text-sm">
                        <p className="font-medium text-slate-900 wrap-anywhere">{l.description}</p>
                        <p className="text-xs text-slate-600">{max} of {Number(l.quantity)} left to credit · {money(l.net)} net</p>
                      </div>
                      <div>
                        <label className="sr-only" htmlFor={qid}>Quantity to credit for {l.description}</label>
                        <input id={qid} type="number" min="0" step="any" max={max} placeholder="0" aria-invalid={over || undefined} aria-describedby={over ? `${qid}-e` : undefined}
                               className={`${FORM_CONTROL_CLASS} w-28`} value={qty[l.invoice_item_id] ?? ""} onChange={(e) => setQty((q) => ({ ...q, [l.invoice_item_id]: e.target.value }))} />
                        {over ? <p id={`${qid}-e`} role="alert" className="mt-1 text-xs font-medium text-red-700">Only {max} left to credit.</p> : null}
                      </div>
                    </li>
                  );
                })}
              </ul>
            )}

            <Totals totals={totals} name={words.name} money={money} error={previewError} waiting={valid && !totals && !previewError} />

            <div>
              <label htmlFor={`${base}-r`} className="block text-sm font-semibold text-slate-900">{printed ? "Reason (required)" : "Reason (internal, required)"}</label>
              <textarea id={`${base}-r`} rows={2} maxLength={2000} className={`${FORM_CONTROL_CLASS} mt-1`} value={reason} aria-required="true" aria-describedby={`${base}-rh`} onChange={(e) => setReason(e.target.value)} />
              <Hint id={`${base}-rh`} text={`At least ${REASON_MIN} characters. ${reasonHint(printed, customerNote)}`} count={reason.trim().length} />
              <ReasonTemplates country={country} number={number} value={reason} onPick={setReason} />
              <SmartReason ask={{ action: "request", type: "credit_note" }} value={reason} onPick={setReason} />
              <ReasonMismatch reason={reason} full={mode === "full"} />
            </div>
            <div>
              <label htmlFor={`${base}-n`} className="block text-sm font-semibold text-slate-900">Note to customer (optional)</label>
              <textarea id={`${base}-n`} rows={2} maxLength={NOTE_MAX} className={`${FORM_CONTROL_CLASS} mt-1`} value={customerNote} aria-describedby={`${base}-nh`} onChange={(e) => setCustomerNote(e.target.value)} />
              <Hint id={`${base}-nh`} text={noteHint(printed)} count={customerNote.length} max={NOTE_MAX} />
            </div>
          </>
        )}

        {reviewing && !created && totals && (
          <section aria-label="Review" data-testid="credit-review" className="space-y-4">
            <h3 ref={headingRef} tabIndex={-1} className="text-base font-semibold text-slate-900 focus:outline-none">Check it before you submit</h3>
            <p className="rounded-xl border border-blue-200 bg-blue-50 p-4 text-sm font-medium text-blue-950">{plain}</p>
            <ReasonMismatch reason={reason} full={mode === "full"} />
            <Totals totals={totals} name={words.name} money={money} />
            <ul className="space-y-1 text-sm text-slate-800" aria-label="Lines credited">
              {totals.lines.map((l) => <li key={l.invoice_item_id} className="flex justify-between gap-4"><span className="min-w-0 wrap-anywhere">{l.description}</span><span className="shrink-0 tabular-nums">{money(l.credited_net)} net</span></li>)}
            </ul>
            <FactList rows={[["Credit", mode === "full" ? "Full: everything not yet credited" : "Partial"], ...reasonRows(printed, reason.trim(), customerNote.trim()),
              ["What happens next", "A Finance Approver checks it. Nothing changes on the invoice until it is approved and issued."]]} />
          </section>
        )}

        {created && (
          <div role="status" data-testid="credit-created" className="space-y-3 rounded-xl border border-emerald-200 bg-emerald-50 p-4">
            <h3 ref={headingRef} tabIndex={-1} className="flex items-center gap-2 text-base font-semibold text-emerald-950 focus:outline-none"><CheckCircle2 size={18} aria-hidden="true" /> {created.credit_note_number} {approved ? "is approved" : "was submitted for approval"}</h3>
            <p className="text-sm text-emerald-950">
              {formatDisplayCurrency(created.total_amount, "—", cur)}{Number(created.tax_amount) ? `, including ${formatDisplayCurrency(created.tax_amount, "—", cur)} ${words.name}` : ""}.{" "}
              {approved ? "Next: issue it to the customer." : "Your Finance Approver decides it, and you are told the result."}
            </p>
            <p className="flex flex-wrap gap-x-5 gap-y-1 text-sm">
              <Link to={`/billing/credit-notes/${created.credit_note_id}`} className="inline-flex min-h-6 items-center font-semibold text-brand-700 underline max-md:min-h-11">Open {created.credit_note_number}</Link>
              <Link to={`/billing/invoices/${invoiceId}`} className="inline-flex min-h-6 items-center font-semibold text-brand-700 underline max-md:min-h-11">Open {number}</Link>
            </p>
            {data?.provider_committed && (
              <div className="flex flex-wrap items-center gap-2">
                <AdjustStatus adjust={createdAdjust} />
                <Button size="sm" variant="secondary" onClick={load}>Refresh status</Button>
              </div>
            )}
          </div>
        )}
      </div>
    </Modal>
  );
}

/** Net, tax and total of the credit: read-only, from the invoice's own tax record. */
function Totals({ totals, name, money, error, waiting }) {
  if (error) return <p role="alert" className="rounded-lg border border-red-200 bg-red-50 p-3 text-sm text-red-800">{error}</p>;
  const cell = (v) => (totals ? money(v) : waiting ? <Skeleton className="h-5 w-16" /> : "—");
  return (
    <dl aria-live="polite" aria-label="Credit total" data-testid="credit-totals" className="grid grid-cols-3 gap-2 rounded-xl border border-slate-200 p-3 text-sm sm:gap-4 sm:p-4">
      {[["Net", totals?.subtotal], [name === "tax" ? "Tax" : name, totals?.tax_amount], ["Total credit", totals?.total_amount]].map(([label, v], i) => (
        <div key={i} className="min-w-0"><dt className="text-xs text-slate-600">{label}</dt><dd className={`mt-0.5 tabular-nums wrap-anywhere ${i === 2 ? "text-base font-bold text-slate-900" : "font-semibold text-slate-900"}`}>{cell(v)}</dd></div>
      ))}
    </dl>
  );
}
