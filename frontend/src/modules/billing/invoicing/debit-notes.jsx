import { useCallback, useEffect, useState } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";
import { FilePlus2 } from "lucide-react";

import FullLabelSelect from "../../../components/FullLabelSelect";
import GovernedDebitNoteModal from "../tax/governed-debit-note";
import { creditNoteApi, governedTaxApi, invoiceApi } from "../../../service/billingService";
import { extractArray, formatDisplayCurrency, formatDisplayDate } from "../../../utils/billing-helpers";
import { ErrorState, StatusBadge } from "../../../components/billing-shared";
import { Button, DataTable, Modal, PageHeader } from "../../../components/billing-ui";
import { useAuth } from "../../../context/AuthContext";

/* Debit notes (P1-6, R2-12): governed additional charges against issued invoices. Tenant screen: the same roles that
 * read tax documents (org admin, billing admin, finance approver); the server enforces it. Debit notes are made here
 * for an issued invoice (28 Dec 2026, item 92): "New debit note", or ?invoice_id= from the invoice page and the invoice list.
 * The app decides from the invoice; an invoice whose tax was typed by hand is told what to do instead. */

export const DEBIT_STATUS = [
  { value: "ISSUED", label: "Issued", color: "bg-blue-100 text-blue-700" },
  { value: "VOIDED", label: "Voided", color: "bg-red-100 text-red-700" },
];
const DEBIT_MAKER_ROLES = ["org_admin", "billing_admin"];      // the server enforces it
export const DEBIT_READER_ROLES = ["org_admin", "billing_admin", "finance_approver"];

export default function DebitNotesPage() {
  const navigate = useNavigate();
  const { role } = useAuth();
  const [items, setItems] = useState([]);
  const [next, setNext] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);

  const load = useCallback(async (cursor) => {
    setLoading(true);
    setError(null);
    try {
      const page = await governedTaxApi.listDebitNotes({ limit: 50, ...(cursor ? { cursor } : {}) });
      setItems((prev) => (cursor ? [...prev, ...(page.items || [])] : page.items || []));
      setNext(page.next_cursor || null);
    } catch (err) {
      setError(err?.message || "Couldn't load debit notes.");
    } finally {
      setLoading(false);
    }
  }, []);
  useEffect(() => { load(); }, [load]);

  const [params, setParams] = useSearchParams();
  const [picking, setPicking] = useState(false);       // choosing the invoice
  const [invoices, setInvoices] = useState(null);
  const [chosen, setChosen] = useState("");
  const [flow, setFlow] = useState(null);              // the invoice's debit form
  const [notice, setNotice] = useState(null);
  const canCreate = DEBIT_MAKER_ROLES.includes(role);

  const openFor = useCallback(async (invoiceId) => {
    setNotice(null);
    try {
      const f = await creditNoteApi.flow({ invoice_id: invoiceId });
      if (f.flow === "governed") { setPicking(false); setFlow(f); }
      else setNotice(`The tax on ${f.invoice_number} was entered by hand, so it has no debit note. For an extra charge, create a new invoice.`);
    } catch (err) {
      setNotice(err?.message || "Couldn't open this invoice.");
    }
  }, []);
  const startPicking = async () => {
    setNotice(null); setChosen(""); setPicking(true);
    try {
      const all = extractArray(await invoiceApi.list({ per_page: 100, status: "sent,paid,partially_paid,overdue" }));
      setInvoices(all.filter((i) => i.governed_tax));
    } catch (err) { setInvoices([]); setNotice(err?.message || "Couldn't load the invoices."); }
  };
  const asked = params.get("invoice_id");
  useEffect(() => {
    if (!asked || !canCreate) return;
    setParams({}, { replace: true });
    openFor(asked);
  }, [asked, canCreate, openFor, setParams]);

  if (role && !DEBIT_READER_ROLES.includes(role)) {
    return <div role="alert" className="rounded-2xl border border-slate-200 bg-white p-6 text-sm text-slate-700">Debit notes are available to org admins, billing admins and finance approvers.</div>;
  }

  const columns = [
    { key: "debit_note_number", label: "Debit note", render: (r) => <span className="font-semibold text-slate-900">{r.debit_note_number}</span> },
    { key: "invoice_number", label: "Invoice", render: (r) => r.invoice_number || `#${r.invoice_id}` },
    { key: "customer_name", label: "Customer", render: (r) => r.customer_name || "—" },
    { key: "issue_date", label: "Issue date", render: (r) => formatDisplayDate(r.issue_date) },
    { key: "status", label: "Status", render: (r) => <StatusBadge status={r.status} options={DEBIT_STATUS} /> },
    { key: "total_amount", label: "Total", numeric: true, align: "right", render: (r) => formatDisplayCurrency(r.total_amount, "—", r.currency) },
  ];

  return (
    <div className="space-y-5">
      <PageHeader title="Debit notes" icon={FilePlus2}
                  description="Additional charges on issued invoices. Tax comes from each original invoice, at its original rates."
                  actions={canCreate ? <Button variant="primary" icon={FilePlus2} onClick={startPicking}>New debit note</Button> : null}
                  crumbs={[{ label: "Invoicing", href: "/billing/invoices" }, { label: "Debit notes" }]} />
      {notice && !picking ? <p role="alert" className="rounded-xl border border-amber-200 bg-amber-50 px-4 py-3 text-sm text-amber-900">{notice}</p> : null}
      {error ? <ErrorState message={error} onRetry={() => load()} /> : (
        <DataTable columns={columns} data={items} loading={loading && items.length === 0} rowKey={(r) => r.id}
                   onRowClick={(r) => navigate(`/billing/debit-notes/${r.id}`)}
                   emptyTitle="No debit notes yet" emptyMessage={canCreate ? "Choose New debit note, or Debit Note on an issued invoice." : "Debit notes appear here once they are issued."} />
      )}
      {picking && (
        <Modal open onClose={() => setPicking(false)} title="New debit note" icon={FilePlus2}
               description="Choose the invoice the extra charge belongs to."
               footer={<>
                 <Button variant="secondary" onClick={() => setPicking(false)}>Cancel</Button>
                 <Button variant="primary" disabled={!chosen} onClick={() => openFor(chosen)}>Continue</Button>
               </>}>
          {notice ? <p role="alert" className="mb-3 text-sm text-red-800">{notice}</p> : null}
          {invoices === null ? <p className="text-sm text-slate-600">Loading…</p> : invoices.length === 0 ? (
            <p className="text-sm text-slate-700">There is no issued invoice with automatic tax. For an extra charge on an invoice whose tax was entered by hand, create a new invoice.</p>
          ) : (
            <FullLabelSelect aria-label="Invoice" value={chosen} onChange={(e) => setChosen(e.target.value)}
              className="block w-full rounded-xl border border-slate-200 bg-white px-3 py-2.5 text-sm text-slate-800">
              <option value="">Choose an invoice</option>
              {invoices.map((i) => <option key={i.id} value={i.id}>{i.invoice_number} · {i.customer_name} · {formatDisplayCurrency(i.total_amount, "—", i.currency)}</option>)}
            </FullLabelSelect>
          )}
        </Modal>
      )}
      {flow && <GovernedDebitNoteModal open invoiceId={flow.invoice_id} taxLine={flow.debit_tax_line} country={flow.seller_country} onClose={() => setFlow(null)} onCreated={() => load()} />}
      {next && <div className="flex justify-center"><Button variant="secondary" loading={loading} onClick={() => load(next)}>Load more</Button></div>}
    </div>
  );
}
