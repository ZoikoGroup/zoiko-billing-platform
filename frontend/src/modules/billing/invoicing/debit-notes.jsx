import { useCallback, useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { FilePlus2 } from "lucide-react";

import { governedTaxApi } from "../../../service/billingService";
import { formatDisplayCurrency, formatDisplayDate } from "../../../utils/billing-helpers";
import { ErrorState, StatusBadge } from "../../../components/billing-shared";
import { Button, DataTable, PageHeader } from "../../../components/billing-ui";
import { useAuth } from "../../../context/AuthContext";

/* Debit notes (P1-6, R2-12): governed additional charges against issued invoices. Tenant screen: the same roles that
 * read tax documents (org admin, billing admin, finance approver); the server enforces it. Debit notes are created
 * from an issued governed invoice (invoice page, "Create debit note"). */

export const DEBIT_STATUS = [
  { value: "ISSUED", label: "Issued", color: "bg-blue-100 text-blue-700" },
  { value: "VOIDED", label: "Voided", color: "bg-red-100 text-red-700" },
];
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
                  description="Additional charges on issued invoices. Tax comes from each original invoice's tax snapshot. Create one from an issued invoice."
                  crumbs={[{ label: "Invoicing", href: "/billing/invoices" }, { label: "Debit notes" }]} />
      {error ? <ErrorState message={error} onRetry={() => load()} /> : (
        <DataTable columns={columns} data={items} loading={loading && items.length === 0} rowKey={(r) => r.id}
                   onRowClick={(r) => navigate(`/billing/debit-notes/${r.id}`)}
                   emptyTitle="No debit notes yet" emptyMessage="Open an issued invoice and choose Create debit note." />
      )}
      {next && <div className="flex justify-center"><Button variant="secondary" loading={loading} onClick={() => load(next)}>Load more</Button></div>}
    </div>
  );
}
