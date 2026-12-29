import { useEffect, useId, useState } from "react";
import { Wallet } from "lucide-react";

import FullLabelSelect from "../../../components/FullLabelSelect";
import { Button, Modal, Skeleton } from "../../../components/billing-ui";
import { creditNoteApi, invoiceApi } from "../../../service/billingService";
import { amountDecimalsError, amountInputProps } from "../../../utils/currency";
import { extractArray, formatDisplayCurrency } from "../../../utils/billing-helpers";

const inputClass = "mt-1 block min-h-11 w-full rounded-xl border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 focus:border-brand-300 focus:outline-none focus:ring-2 focus:ring-brand/30";

/** Take an issued credit off one of this customer's open invoices in the same currency. The server checks every rule again. */
export default function ApplyCreditModal({ note, onClose, onApplied }) {
  const id = useId();
  const [invoices, setInvoices] = useState(null);
  const [invoiceId, setInvoiceId] = useState("");
  const [amount, setAmount] = useState(String(note.remaining_amount ?? ""));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const money = (v) => formatDisplayCurrency(v, "—", note.currency);

  useEffect(() => {
    let live = true;
    invoiceApi.list({ customer_id: note.customer_id, currency: note.currency, status: "sent,partially_paid,overdue", per_page: 100 })
      .then((d) => {
        if (!live) return;
        const open = extractArray(d).filter((i) => i.currency === note.currency && Number(i.balance_due ?? i.total_amount) > 0);
        setInvoices(open);
        if (open.some((i) => i.id === note.invoice_id)) setInvoiceId(String(note.invoice_id));
      })
      .catch((e) => { if (live) { setInvoices([]); setError(e?.message || "The customer's invoices could not be loaded."); } });
    return () => { live = false; };
  }, [note.customer_id, note.currency, note.invoice_id]);

  const apply = async () => {
    const n = Number(amount);
    if (!(n > 0)) { setError("Amount must be greater than 0"); return; }
    const decimals = amountDecimalsError(amount, note.currency, "Amount");
    if (decimals) { setError(decimals); return; }
    if (n > Number(note.remaining_amount || 0)) { setError(`Amount cannot exceed the remaining credit balance of ${money(note.remaining_amount)}`); return; }
    setBusy(true); setError(null);
    try {
      await creditNoteApi.applyToInvoice(note.id, { invoice_id: Number(invoiceId), amount: n });
      onApplied(invoices.find((i) => String(i.id) === invoiceId), n);
    } catch (e) { setError(e?.detail || e?.message || "The credit could not be applied."); setBusy(false); }
  };
  const why = !invoices ? "Loading the invoices." : !invoices.length ? "This customer has no open invoice in this currency." : !invoiceId ? "Choose an invoice." : null;
  return (
    <Modal open onClose={busy ? undefined : onClose} title={`Apply ${note.credit_note_number}`} icon={Wallet} description={`${money(note.remaining_amount)} is left to apply.`}
      footer={<><span id={`${id}-w`} data-testid="disabled-reason" className="mr-auto text-xs font-medium text-slate-700 max-sm:!min-h-0 max-sm:basis-full">{why}</span>
        <Button variant="secondary" onClick={onClose} disabled={busy}>Cancel</Button>
        <Button variant="primary" loading={busy} disabled={Boolean(why)} title={why || undefined} aria-describedby={`${id}-w`} onClick={apply}>{busy ? "Working…" : "Apply"}</Button></>}>
      <div className="space-y-4">
        {error && <p role="alert" className="rounded-lg border border-red-200 bg-red-50 p-3 text-sm text-red-800">{error}</p>}
        {!invoices ? <Skeleton className="h-11 w-full" /> : (
          <div>
            <label htmlFor={`${id}-i`} className="block text-sm font-medium text-slate-800">Invoice</label>
            <FullLabelSelect id={`${id}-i`} value={invoiceId} onChange={(e) => setInvoiceId(e.target.value)} className={inputClass}>
              <option value="">{invoices.length ? "Choose an invoice" : "No open invoice"}</option>
              {invoices.map((i) => <option key={i.id} value={i.id}>{`${i.invoice_number} · balance ${money(i.balance_due ?? i.total_amount)}`}</option>)}
            </FullLabelSelect>
          </div>
        )}
        <div>
          <label htmlFor={`${id}-a`} className="block text-sm font-medium text-slate-800">Amount</label>
          <input id={`${id}-a`} type="number" max={note.remaining_amount || undefined} {...amountInputProps(note.currency)} value={amount} onChange={(e) => setAmount(e.target.value)} className={inputClass} />
        </div>
      </div>
    </Modal>
  );
}
