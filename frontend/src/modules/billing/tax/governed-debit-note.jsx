import { reasonReady } from "../../../utils/reasonRules";
import SmartReason from "../../../components/SmartReason";
import { useCallback, useEffect, useId, useState } from "react";
import { FilePlus2 } from "lucide-react";

import { Button, Field, FORM_CONTROL_CLASS, Modal } from "../../../components/billing-ui";
import { governedTaxApi } from "../../../service/billingService";
import { formatDisplayCurrency } from "../../../utils/billing-helpers";
import { ReasonTemplates } from "../invoicing/reason-help";

/* Governed debit note (P1-6, R2-12). An additional charge for an ISSUED governed invoice: the tax is computed by the
 * server from the original invoice's committed snapshot (same components, rates and rounding), never today's rates.
 * The screen previews exactly what the server would issue (nothing written), then confirms. The note is created
 * ISSUED with its number from the seller's debit-note series. */

const AMOUNT = /^\d+(\.\d{1,3})?$/;

export default function GovernedDebitNoteModal({ invoiceId, open, onClose, onCreated, taxLine, country }) {
  const base = useId();
  const errorId = `${base}-error`;
  const [data, setData] = useState(null);
  const [net, setNet] = useState({});
  const [reason, setReason] = useState("");
  const [preview, setPreview] = useState(null);
  const [created, setCreated] = useState(null);
  const [busy, setBusy] = useState(null);
  const [error, setError] = useState(null);
  const cur = data?.currency;
  const money = (v) => formatDisplayCurrency(v, "—", cur);

  const load = useCallback(async () => {
    try { setData(await governedTaxApi.creditable(invoiceId)); } catch (err) { setError(err?.message || "Couldn't load the invoice's tax snapshot."); }
  }, [invoiceId]);
  useEffect(() => {
    if (!open) return;
    setPreview(null); setCreated(null); setError(null); setReason(""); setNet({});
    load();
  }, [open, load]);

  const requested = () => (data?.lines || [])
    .filter((l) => String(net[l.invoice_item_id] ?? "").trim() !== "")
    .map((l) => ({ invoice_item_id: l.invoice_item_id, net_amount: String(net[l.invoice_item_id]).trim() }));
  const problem = () => {
    const lines = requested();
    if (!lines.length) return "Enter an amount for at least one line.";
    if (lines.some((l) => !AMOUNT.test(l.net_amount) || Number(l.net_amount) <= 0)) return "Each amount must be greater than 0, with up to 3 decimal places.";
    if (!reasonReady(reason)) return "Give a reason for the debit note (at least 10 characters).";
    return null;
  };
  const run = async (key, fn) => {
    setBusy(key); setError(null);
    try { await fn(); } catch (err) { setError(err?.message || "The request failed."); } finally { setBusy(null); }
  };
  const doPreview = () => {
    const p = problem();
    if (p) { setError(p); return; }
    run("preview", async () => setPreview(await governedTaxApi.previewDebit(invoiceId, { lines: requested(), reason: reason.trim() })));
  };
  const doConfirm = () => run("confirm", async () => {
    const note = await governedTaxApi.createDebit(invoiceId, { lines: requested(), reason: reason.trim() });
    setCreated(note);
    onCreated?.(note);
  });

  return (
    <Modal open={open} onClose={busy ? undefined : onClose} title="Create debit note" icon={FilePlus2} size="lg"
           description={taxLine || "An additional charge on this invoice. The tax uses the invoice's original rates and rounding, never today's rates."}>
      <div className="space-y-4">
        {error && <p role="alert" id={errorId} className="text-sm text-red-800">{error}</p>}
        {!data && !error && <p className="text-sm text-slate-600">Loading…</p>}

        {data && !created && (
          <>
            <table className="min-w-full text-left text-sm">
              <caption className="sr-only">Invoice lines to debit</caption>
              <thead><tr className="text-xs uppercase text-slate-600">
                <th scope="col" className="py-1 pr-3">Line</th><th scope="col" className="py-1 pr-3">Invoiced net</th>
                <th scope="col" className="py-1">Additional net amount</th>
              </tr></thead>
              <tbody>
                {data.lines.map((l) => (
                  <tr key={l.invoice_item_id} className="border-t border-slate-100 align-top">
                    <td className="py-1.5 pr-3">{l.line_number}. {l.description || "Line"}</td>
                    <td className="py-1.5 pr-3">{money(l.net)}</td>
                    <td className="py-1.5">
                      <input aria-label={`Additional net amount for line ${l.line_number}`} inputMode="decimal"
                             aria-invalid={error ? true : undefined} aria-describedby={error ? errorId : undefined}
                             className={FORM_CONTROL_CLASS} value={net[l.invoice_item_id] ?? ""}
                             onChange={(e) => { setNet((n) => ({ ...n, [l.invoice_item_id]: e.target.value })); setPreview(null); }} />
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
            <Field label="Reason" htmlFor={`${base}-reason`} required>
              <input id={`${base}-reason`} className={FORM_CONTROL_CLASS} value={reason}
                     aria-invalid={error ? true : undefined} aria-describedby={error ? errorId : undefined}
                     onChange={(e) => { setReason(e.target.value); setPreview(null); }} />
              <ReasonTemplates debit country={country} number={data.invoice_number} value={reason} onPick={(t) => { setReason(t); setPreview(null); }} />
              <SmartReason ask={{ action: "request", type: "debit_note" }} value={reason} onPick={(t) => { setReason(t); setPreview(null); }} />
            </Field>

            {preview && (
              <div role="status" className="rounded-2xl border border-slate-200 bg-slate-50 p-4 text-sm" aria-label="Debit note preview">
                <p className="font-semibold text-slate-900">Preview (nothing is saved yet)</p>
                <ul className="mt-1 space-y-1">
                  {preview.lines.map((l) => (
                    <li key={l.invoice_item_id}>
                      Line {l.line_number}: {money(l.net_amount)} net
                      {l.components.map((c) => `, ${c.component_code.replace(/^IN-/, "")} ${Number(c.rate_percent)}% ${money(c.tax_amount)}`).join("")}
                    </li>
                  ))}
                </ul>
                <p className="mt-2">Net {money(preview.subtotal)} · Tax {money(preview.tax_amount)} · <strong>Total {money(preview.total_amount)}</strong></p>
              </div>
            )}
            <div className="flex flex-wrap justify-end gap-2">
              <Button variant="secondary" onClick={onClose} disabled={Boolean(busy)}>Cancel</Button>
              <Button variant="secondary" loading={busy === "preview"} onClick={doPreview}>Preview</Button>
              <Button variant="primary" disabled={!preview} loading={busy === "confirm"} onClick={doConfirm}>Issue debit note</Button>
            </div>
          </>
        )}

        {created && (
          <div role="status" className="space-y-2 text-sm">
            {created.debit_note_number ? (<>
              <p className="font-semibold text-slate-900">Debit note {created.debit_note_number} issued.</p>
              <p>Total {formatDisplayCurrency(created.total_amount, "—", created.currency)}.</p>
            </>) : <p className="font-semibold text-slate-900">Waiting for approval. A Finance Approver decides it, then the debit note gets its number and is issued.</p>}
            <div className="flex justify-end"><Button variant="primary" onClick={onClose}>Close</Button></div>
          </div>
        )}
      </div>
    </Modal>
  );
}
