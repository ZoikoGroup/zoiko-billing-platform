import DateInput from "../../components/DateInput";
import React, { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { Scale } from "lucide-react";
import { getReconciliationOverview } from "../../service/stripeReconciliationService";
import { PageHeader } from "../../components/billing-ui";
import { ErrorState, Spinner, EmptyState } from "../../components/billing-shared";
import { formatMoney } from "../tax-governance/money";
import PanelSection from "./PanelSection";
import { parseInstant } from "../../utils/billing-helpers";
import { getStoredUser } from "../../api/client";
import { mayFollowLink } from "../../config/roles";

const CODE_TEXT = {
  AMOUNT_MISMATCH: "Amount differs from the Billing payment",
  FEE_MISMATCH: "Fee differs from the fee recorded in Billing",
  PAYMENT_NOT_FOUND: "No Billing payment found for this Stripe charge",
  DUPLICATE_SOURCE: "The same charge appears twice in the payout",
  PAYOUT_TOTAL_MISMATCH: "Payout total differs from its transactions",
  CURRENCY_MISMATCH: "Transaction currency differs from the payout",
  PAYOUT_FAILED: "Stripe reported the payout as failed: review it",
  PAYOUT_CANCELED: "Stripe cancelled the payout: review it",
  REFUND_NOT_FOUND: "No Billing refund found for this Stripe refund",
  REFUND_AMOUNT_MISMATCH: "Refund amount differs from the Billing refund",
  DISPUTE_NOT_FOUND: "No dispute recorded in Billing for this Stripe dispute",
};

const fmtDate = (iso) => (iso ? parseInstant(iso).toLocaleDateString("en-GB", { day: "2-digit", month: "short", year: "numeric" }) : "—");
const fmtDateTime = (iso) => (iso ? parseInstant(iso).toLocaleString("en-GB", { day: "2-digit", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit" }) : null);

/** The sentence at the top. It never says "no mismatches" unless payouts were actually checked. */
export function headline(data) {
  const upTo = fmtDate(data.checked_up_to);
  switch (data.state) {
    case "NOT_CONNECTED": return { tone: "warn", text: "Stripe isn't connected.", link: { to: "/organization-admin/stripe-onboarding", label: "Connect Stripe" } };
    case "NO_PAYOUTS": return { tone: "info", text: "No payouts yet. Once Stripe pays out card payments, they appear here." };
    case "NOT_RUN": return { tone: "info", text: "Reconciliation hasn't run yet. Nothing has been checked, so there is no result to show." };
    case "NONE_IN_RANGE": return { tone: "info", text: "No checked payouts in this date range." };
    case "MISMATCHES": return { tone: "bad", text: `${data.mismatch_count} mismatch${data.mismatch_count === 1 ? "" : "es"} in ${data.checked} payout${data.checked === 1 ? "" : "s"} checked up to ${upTo}.` };
    case "ALL_MATCH": return { tone: "good", text: `${data.checked} payout${data.checked === 1 ? "" : "s"} checked up to ${upTo}: all match.` };
    default: return { tone: "info", text: "" };
  }
}
const TONE = { good: "border-emerald-200 bg-emerald-50 text-emerald-900", bad: "border-red-200 bg-red-50 text-red-800", warn: "border-amber-200 bg-amber-50 text-amber-900", info: "border-slate-200 bg-slate-50 text-slate-800" };
const STATE_TEXT = { MATCHED: "Matches", MISMATCH: "Mismatch" };

/** Read-only. Counts, ids and amounts; nothing here changes data or moves money. */
export default function PayoutReconciliationPage() {
  const [data, setData] = useState(null);
  const [error, setError] = useState("");
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const [open, setOpen] = useState(null);

  const load = useCallback(async () => {
    try {
      const params = {};
      if (from) params.from = `${from}T00:00:00`;
      if (to) params.to = `${to}T23:59:59`;
      setData(await getReconciliationOverview(params));
      setError("");
    } catch (e) {
      setError(e?.message || "Could not load the reconciliation.");
    }
  }, [from, to]);
  useEffect(() => { load(); }, [load]);

  if (error && data === null) return <ErrorState message={error} onRetry={load} />;
  if (data === null) return <Spinner />;
  const h = headline(data);
  const checkedAt = fmtDateTime(data.last_checked_at);
  const showTable = data.payouts.length > 0 || data.state === "NONE_IN_RANGE";
  const showFilter = data.payouts.length > 0 || !["NOT_CONNECTED", "NO_PAYOUTS", "NOT_RUN"].includes(data.state);
  return (
    <div className="space-y-6">
      <PageHeader title="Payout reconciliation" description="Stripe payouts and fees against your Billing payments. Nothing is changed or moved automatically." icon={Scale} />
      <div role="status" data-testid="reconciliation-headline" className={`rounded-xl border px-4 py-3 text-sm font-medium ${TONE[h.tone]}`}>
        {h.text}{" "}
        {h.link && mayFollowLink(getStoredUser()?.role, h.link.to) ? <Link className="font-semibold text-brand-700 underline" to={h.link.to}>{h.link.label}</Link> : null}
        {checkedAt ? <span className="mt-1 block text-xs font-normal text-slate-700" data-testid="last-checked">Last checked {checkedAt}</span> : null}
      </div>

      {showFilter ? (
        <form className="flex flex-wrap items-end gap-3" onSubmit={(e) => e.preventDefault()} aria-label="Date filter">
          <label className="text-xs font-medium text-slate-800">From
            <DateInput compact value={from} onChange={(e) => setFrom(e.target.value)} className="mt-1 block rounded-lg border border-slate-300 px-2 py-1.5 text-sm" /></label>
          <label className="text-xs font-medium text-slate-800">To
            <DateInput compact value={to} onChange={(e) => setTo(e.target.value)} className="mt-1 block rounded-lg border border-slate-300 px-2 py-1.5 text-sm" /></label>
          {(from || to) ? <button type="button" onClick={() => { setFrom(""); setTo(""); }} className="rounded-lg border border-slate-300 px-3 py-1.5 text-sm font-medium text-slate-800 hover:bg-slate-50">Clear dates</button> : null}
        </form>
      ) : null}

      {showTable && data.payouts.length === 0 ? (
        <EmptyState icon={Scale} title="No payouts in this range" message="Change or clear the dates to see other payouts." />
      ) : null}

      {data.payouts.length > 0 ? (
        <PanelSection title="Payouts" icon={Scale} aria-label="Payouts">
          <div className="mt-4 overflow-x-auto">
            <table className="w-full min-w-[720px] text-left text-sm text-slate-800">
              <caption className="sr-only">Stripe payouts checked against Billing, newest first</caption>
              <thead className="border-b border-slate-200 text-xs uppercase tracking-wide text-slate-700">
                <tr>
                  <th scope="col" className="py-2 pr-3 font-semibold">Date</th>
                  <th scope="col" className="py-2 pr-3 font-semibold">Payout</th>
                  <th scope="col" className="py-2 pr-3 text-right font-semibold">Amount</th>
                  <th scope="col" className="py-2 pr-3 text-right font-semibold">Fees</th>
                  <th scope="col" className="py-2 pr-3 text-right font-semibold">Expected</th>
                  <th scope="col" className="py-2 pr-3 text-right font-semibold">Actual</th>
                  <th scope="col" className="py-2 font-semibold">Status</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {data.payouts.map((p) => {
                  const bad = p.state === "MISMATCH";
                  return (
                    <React.Fragment key={p.payout_id}>
                      <tr>
                        <td className="py-2.5 pr-3">{fmtDate(p.date)}</td>
                        <td className="py-2.5 pr-3 font-mono text-xs">{p.payout_id}</td>
                        <td className="py-2.5 pr-3 text-right">{formatMoney(p.amount, p.currency)}</td>
                        <td className="py-2.5 pr-3 text-right">{formatMoney(p.fees, p.currency)}</td>
                        <td className="py-2.5 pr-3 text-right">{formatMoney(p.expected, p.currency)}</td>
                        <td className="py-2.5 pr-3 text-right">{formatMoney(p.actual, p.currency)}</td>
                        <td className="py-2.5">
                          {bad ? (
                            <button type="button" aria-expanded={open === p.payout_id} onClick={() => setOpen(open === p.payout_id ? null : p.payout_id)}
                              className="rounded-md bg-red-50 px-2 py-1 text-xs font-semibold text-red-800 hover:bg-red-100">
                              Mismatch ({p.mismatches.length}) {open === p.payout_id ? "– hide" : "– details"}
                            </button>
                          ) : <span className="rounded-md bg-emerald-50 px-2 py-1 text-xs font-semibold text-emerald-800">{STATE_TEXT[p.state] || p.state}</span>}
                          <span className="ml-2 text-xs text-slate-700">{p.payout_status}</span>
                        </td>
                      </tr>
                      {bad && open === p.payout_id ? (
                        <tr data-testid={`detail-${p.payout_id}`}>
                          <td colSpan={7} className="bg-slate-50 px-3 py-3">
                            <p className="text-sm font-semibold text-slate-900">Difference: {formatMoney(p.difference, p.currency)} (expected {formatMoney(p.expected, p.currency)}, Stripe paid {formatMoney(p.actual, p.currency)})</p>
                            <ul className="mt-2 divide-y divide-slate-200 text-sm text-slate-800 *:py-2">
                              {p.mismatches.map((m, i) => (
                                <li key={`${m.code}-${m.balance_transaction_id || i}`}>
                                  <span className="font-semibold">{CODE_TEXT[m.code] || m.code}</span>
                                  {m.billing_amount ? <> (Billing {m.billing_amount}, Stripe {m.stripe_amount})</> : null}
                                  {m.billing_fee ? <> (Billing fee {m.billing_fee}, Stripe fee {m.stripe_fee})</> : null}
                                  {m.payment_id ? <> {" "}<Link className="font-medium text-brand-700 underline" to={`/billing/payments/${m.payment_id}`}>Payment</Link></> : null}
                                  {(m.invoices || []).map((inv) => (
                                    <React.Fragment key={inv.invoice_id}> {" "}<Link className="font-medium text-brand-700 underline" to={`/billing/invoices/${inv.invoice_id}`}>Invoice {inv.invoice_number}</Link></React.Fragment>
                                  ))}
                                </li>
                              ))}
                            </ul>
                          </td>
                        </tr>
                      ) : null}
                    </React.Fragment>
                  );
                })}
              </tbody>
            </table>
          </div>
        </PanelSection>
      ) : null}
    </div>
  );
}
