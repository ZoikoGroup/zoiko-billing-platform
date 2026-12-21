import React, { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { Banknote, Scale } from "lucide-react";
import { listReconciliationMismatches } from "../../service/stripeReconciliationService";
import { PageHeader } from "../../components/billing-ui";
import { ErrorState, Spinner, EmptyState } from "../../components/billing-shared";
import PanelSection from "./PanelSection";

const CODE_TEXT = {
  AMOUNT_MISMATCH: "Amount differs from the Billing payment",
  FEE_MISMATCH: "Fee differs from the fee recorded in Billing",
  PAYMENT_NOT_FOUND: "No Billing payment found for this Stripe charge",
  DUPLICATE_SOURCE: "The same charge appears twice in the payout",
  PAYOUT_TOTAL_MISMATCH: "Payout total differs from its transactions",
  CURRENCY_MISMATCH: "Transaction currency differs from the payout",
  PAYOUT_FAILED: "Stripe reported the payout as failed: review it",
  PAYOUT_CANCELED: "Stripe cancelled the payout: review it",
};

/** Mismatches only. Counts, ids and amounts; nothing here changes data or moves money. */
export default function PayoutReconciliationPage() {
  const [data, setData] = useState(null);
  const [error, setError] = useState("");

  const load = useCallback(async () => {
    try {
      setData(await listReconciliationMismatches());
      setError("");
    } catch (e) {
      setError(e?.message || "Could not load the reconciliation.");
    }
  }, []);
  useEffect(() => { load(); }, [load]);

  if (error && data === null) return <ErrorState message={error} onRetry={load} />;
  if (data === null) return <Spinner />;
  return (
    <div className="space-y-6">
      <PageHeader title="Payout reconciliation" description="Stripe payouts and fees that do not agree with your Billing payments. Nothing is changed or moved automatically." icon={Scale} />
      {data.items.length === 0 ? (
        <EmptyState icon={Scale} title="No mismatches" message="Every reconciled payout agrees with Billing." />
      ) : (
        <div className="space-y-4">
          <p role="status" className="text-sm font-medium text-slate-700">{data.count} payout{data.count === 1 ? "" : "s"} to review.</p>
          {data.items.map((p) => (
            <PanelSection key={p.payout_id} aria-label={`Payout ${p.payout_id}`} title={p.payout_id} titleClassName="font-mono text-slate-800" icon={Banknote}
              description={`Payout ${p.payout_amount} ${p.currency} (${p.status}); fees ${p.fees}; net of transactions ${p.net}.`}>
              <ul className="mt-4 divide-y divide-slate-100 border-t border-slate-100 text-sm text-slate-700 *:py-2.5 *:last:pb-0">
                {p.mismatches.map((m, i) => (
                  <li key={`${m.code}-${m.balance_transaction_id || i}`}>
                    <span className="font-semibold">{CODE_TEXT[m.code] || m.code}</span>
                    {m.billing_amount ? <> (Billing {m.billing_amount}, Stripe {m.stripe_amount})</> : null}
                    {m.billing_fee ? <> (Billing fee {m.billing_fee}, Stripe fee {m.stripe_fee})</> : null}
                    {m.payment_id ? <> {" "}<Link className="font-medium text-brand-700 hover:underline" to={`/billing/payments/${m.payment_id}`}>Payment</Link></> : null}
                    {(m.invoices || []).map((inv) => (
                      <React.Fragment key={inv.invoice_id}> {" "}<Link className="font-medium text-brand-700 hover:underline" to={`/billing/invoices/${inv.invoice_id}`}>Invoice {inv.invoice_number}</Link></React.Fragment>
                    ))}
                  </li>
                ))}
              </ul>
            </PanelSection>
          ))}
        </div>
      )}
    </div>
  );
}
