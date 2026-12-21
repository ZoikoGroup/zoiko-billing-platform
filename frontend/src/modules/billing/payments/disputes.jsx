import { useEffect, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";

import { api } from "../../../service/api";
import { formatDisplayCurrency, formatDisplayDate } from "../../../utils/billing-helpers";

/* Disputes (card chargebacks) raised on this organization's payments: read only. Org Admin and Finance Approver view;
 * a Billing Admin reads. Nothing here changes a dispute or anything at Stripe. The dispute fee is not stored by the
 * webhook, so it shows "Not recorded". */

const BASE = "/billing/disputes";
const LABEL = {
  warning_needs_response: "Early warning, response needed", warning_under_review: "Early warning, under review",
  warning_closed: "Early warning closed", needs_response: "Needs response", under_review: "Under review", won: "Won", lost: "Lost",
};
const label = (s) => LABEL[s] || String(s || "").replace(/_/g, " ");

function useLoad(path) {
  const [state, setState] = useState({ data: null, error: null, loading: true });
  useEffect(() => {
    let alive = true;
    api.get(path)
      .then((data) => alive && setState({ data, error: null, loading: false }))
      .catch((err) => alive && setState({ data: null, error: err?.message || "Could not load disputes.", loading: false }));
    return () => { alive = false; };
  }, [path]);
  return state;
}

const Fee = ({ d }) => (d.fee_recorded ? formatDisplayCurrency(d.fee, d.currency) : "Not recorded");

export function DisputesList() {
  const navigate = useNavigate();
  const [page, setPage] = useState(1);
  const { data, error, loading } = useLoad(`${BASE}?page=${page}&per_page=20`);
  const items = data?.items || [];
  const pages = Math.max(1, Math.ceil((data?.total || 0) / 20));
  return (
    <div className="space-y-4 p-4">
      <h1 className="text-xl font-bold text-slate-900">Disputes</h1>
      <p className="text-sm text-slate-600">Chargebacks raised on your payments. Read only: respond to a dispute in your Stripe dashboard.</p>
      {error && <p role="alert" className="text-sm text-red-700">{error}</p>}
      {loading ? <p className="text-sm text-slate-600">Loading.</p> : items.length === 0 ? (
        <p className="py-8 text-center text-sm text-slate-600">No disputes.</p>
      ) : (
        <div className="overflow-x-auto">
          <table className="w-full text-left text-sm">
            <caption className="sr-only">Disputes</caption>
            <thead><tr className="text-slate-600">
              <th scope="col" className="p-2">Provider dispute ID</th><th scope="col" className="p-2">Status</th>
              <th scope="col" className="p-2">Amount</th><th scope="col" className="p-2">Payment</th>
              <th scope="col" className="p-2">Evidence due</th><th scope="col" className="p-2"><span className="sr-only">Open</span></th>
            </tr></thead>
            <tbody>
              {items.map((d) => (
                <tr key={d.id} className="border-t border-slate-100">
                  <td className="p-2 font-mono text-xs">{d.provider_dispute_id}</td>
                  <td className="p-2">{label(d.status)}</td>
                  <td className="p-2">{formatDisplayCurrency(d.amount, d.currency)}</td>
                  <td className="p-2">{d.payment ? d.payment.payment_number : "None linked"}</td>
                  <td className="p-2">{d.evidence_due_by ? formatDisplayDate(d.evidence_due_by) : "None"}</td>
                  <td className="p-2"><button type="button" className="underline text-brand-700" onClick={() => navigate(`/billing/disputes/${d.id}`)}
                    aria-label={`Open dispute ${d.provider_dispute_id}`}>Open</button></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {pages > 1 && (
        <div className="flex items-center gap-3 text-sm">
          <button type="button" disabled={page <= 1} onClick={() => setPage(page - 1)} className="underline disabled:opacity-50">Previous</button>
          <span>Page {page} of {pages}</span>
          <button type="button" disabled={page >= pages} onClick={() => setPage(page + 1)} className="underline disabled:opacity-50">Next</button>
        </div>
      )}
    </div>
  );
}

export function DisputeDetail() {
  const { id } = useParams();
  const { data: d, error, loading } = useLoad(`${BASE}/${id}`);
  if (loading) return <p className="p-4 text-sm text-slate-600">Loading.</p>;
  if (error || !d) return <p role="alert" className="p-4 text-sm text-red-700">{error || "This dispute was not found."}</p>;
  const rows = [
    ["Provider dispute ID", d.provider_dispute_id], ["Status", label(d.status)],
    ["Amount", formatDisplayCurrency(d.amount, d.currency)], ["Reason", d.reason ? label(d.reason) : "Not given"],
    ["Evidence due", d.evidence_due_by ? formatDisplayDate(d.evidence_due_by) : "None"],
    ["Opened", d.opened_at ? formatDisplayDate(d.opened_at) : "Unknown"], ["Fee", <Fee key="fee" d={d} />],
    ["Outcome", d.outcome ? label(d.outcome) : "Not decided"], ["Closed", d.closed_at ? formatDisplayDate(d.closed_at) : "Open"],
  ];
  return (
    <div className="space-y-4 p-4">
      <Link to="/billing/disputes" className="text-sm underline">Back to disputes</Link>
      <h1 className="text-xl font-bold text-slate-900">Dispute {d.provider_dispute_id}</h1>
      <dl className="grid gap-x-8 gap-y-1 text-sm sm:grid-cols-2">
        {rows.map(([k, v]) => <div key={k}><dt className="inline font-semibold text-slate-700">{k}: </dt><dd className="inline text-slate-800">{v}</dd></div>)}
        <div><dt className="inline font-semibold text-slate-700">Linked payment: </dt>
          <dd className="inline">{d.payment ? <Link className="underline" to={`/billing/payments/${d.payment.id}`}>{d.payment.payment_number}</Link> : "None linked"}</dd></div>
        <div><dt className="inline font-semibold text-slate-700">Linked invoice: </dt>
          <dd className="inline">{d.invoices.length ? d.invoices.map((i, n) => (
            <span key={i.id}>{n ? ", " : ""}<Link className="underline" to={`/billing/invoices/${i.id}`}>{i.invoice_number}</Link></span>
          )) : "None linked"}</dd></div>
      </dl>
      <p className="text-xs text-slate-600">Read only. Respond to this dispute in your Stripe dashboard.</p>
    </div>
  );
}
