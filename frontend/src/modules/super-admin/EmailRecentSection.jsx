import React, { useCallback, useEffect, useState } from "react";
import { Inbox } from "lucide-react";
import { Link } from "react-router-dom";
import { listEmailDeliveryRecent } from "../../service/commandCenterService";
import { emailTemplateHref } from "../../service/emailTemplateService";
import { DataTable, SectionCard, FORM_CONTROL_CLASS } from "../../components/billing-ui";
import { ErrorState, EmptyState, Pagination } from "../../components/billing-shared";
import { formatDateTime } from "./constants";

const PAGE_SIZE = 25;

// What each status means, in plain words (the "why" column also carries the server's reason).
export const RECENT_STATUS = {
  sent: { label: "Sent", tone: "bg-green-100 text-green-800" },
  failed: { label: "Failed", tone: "bg-red-100 text-red-800" },
  suppressed: { label: "Blocked", tone: "bg-amber-100 text-amber-800" },
  skipped_inactive: { label: "Template off", tone: "bg-slate-200 text-slate-700" },
  deduplicated: { label: "Already sent", tone: "bg-blue-100 text-blue-800" },
};

export function templateLabel(row) {
  return row.template_name ? `${row.template_id} ${row.template_name}` : row.template_id;
}

/**
 * Every send decision of the ZB-* pipeline, newest first: which template, what happened, to whom, when and why.
 * Nothing is dropped silently: a message that was not sent shows up here with the reason. Read-only.
 */
export default function EmailRecentSection() {
  const [data, setData] = useState(null);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);
  const [page, setPage] = useState(1);
  const [template, setTemplate] = useState("");
  const [status, setStatus] = useState("");
  const [group, setGroup] = useState("");

  const load = useCallback(() => {
    setLoading(true);
    const params = { skip: (page - 1) * PAGE_SIZE, limit: PAGE_SIZE };
    if (template) params.template_id = template;
    if (status) params.status = status;
    if (group) params.group = group;
    listEmailDeliveryRecent(params)
      .then((res) => { setData(res); setError(""); })
      .catch((e) => setError(e?.message || "Could not load recent emails."))
      .finally(() => setLoading(false));
  }, [page, template, status, group]);

  useEffect(() => { load(); }, [load]);

  const change = (setter) => (e) => { setter(e.target.value); setPage(1); };
  const rows = data?.items || [];
  const totalPages = Math.max(1, Math.ceil((data?.total || 0) / PAGE_SIZE));

  const columns = [
    { key: "template", label: "Template", render: (r) => (
      <div className="min-w-0">
        <p className="truncate text-sm font-semibold text-slate-900">{templateLabel(r)}</p>
        <p className="truncate text-[11px] text-slate-500">{r.event_name}</p>
      </div>
    ) },
    { key: "status", label: "Status", width: 130, render: (r) => {
      const meta = RECENT_STATUS[r.status] || { label: r.status, tone: "bg-slate-100 text-slate-700" };
      return <span data-testid={`recent-status-${r.id}`} className={`inline-flex rounded-full px-2.5 py-0.5 text-xs font-semibold ${meta.tone}`}>{meta.label}</span>;
    } },
    { key: "recipient", label: "To", render: (r) => <span className="break-all text-sm text-slate-700">{r.recipient}</span> },
    { key: "created_at", label: "When", width: 170, render: (r) => <span className="whitespace-nowrap text-xs text-slate-600">{formatDateTime(r.created_at)}</span> },
    { key: "reason", label: "Why", render: (r) => (
      r.status === "skipped_inactive" && r.reason === "template switched off" ? (
        <Link to={emailTemplateHref(r.template_id)} data-testid={`recent-template-link-${r.id}`}
              className="text-xs font-semibold text-blue-700 underline hover:text-blue-900 focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-600">
          Template switched off: open {r.template_id}
        </Link>
      ) : <span className="text-xs text-slate-600">{r.reason || "—"}</span>
    ) },
  ];

  return (
    <SectionCard
      variant="standard"
      accent="brand"
      icon={Inbox}
      title="Recent emails"
      description="Everything the platform decided to do with each email, newest first: sent, failed, blocked, template off, or already sent. Nothing is dropped without a row here."
    >
      <div className="mb-4 flex flex-wrap items-end gap-3" data-testid="recent-filters">
        <label className="text-xs font-semibold text-slate-600">
          Template
          <select aria-label="Filter by template" className={`${FORM_CONTROL_CLASS} mt-1 block min-w-[14rem]`} value={template} onChange={change(setTemplate)}>
            <option value="">All templates</option>
            {(data?.templates || []).map((t) => (
              <option key={t.template_id} value={t.template_id}>{t.template_name ? `${t.template_id} ${t.template_name}` : t.template_id}</option>
            ))}
          </select>
        </label>
        <label className="text-xs font-semibold text-slate-600">
          Status
          <select aria-label="Filter by status" className={`${FORM_CONTROL_CLASS} mt-1 block`} value={status} onChange={change(setStatus)}>
            <option value="">All</option>
            {Object.entries(RECENT_STATUS).map(([k, v]) => <option key={k} value={k}>{v.label}</option>)}
          </select>
        </label>
        <button
          type="button"
          aria-pressed={group === "reset_invites"}
          onClick={() => { setGroup(group ? "" : "reset_invites"); setPage(1); }}
          className={`min-h-9 rounded-full border px-3 text-xs font-semibold focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-600 ${group ? "border-blue-700 bg-blue-700 text-white" : "border-slate-300 bg-white text-slate-700 hover:bg-slate-50"}`}
        >
          Password reset / invites
        </button>
      </div>
      {error ? (
        <ErrorState title="Unable to load recent emails" message={error} onRetry={load} />
      ) : !loading && rows.length === 0 ? (
        <EmptyState icon={Inbox} title="No emails match" message="Nothing has been sent yet, or no email matches these filters." />
      ) : (
        <>
          <DataTable columns={columns} data={rows} loading={loading} rowKey={(r) => r.id} minWidth={760} />
          {data && data.total > PAGE_SIZE && (
            <div className="mt-4">
              <Pagination page={page} totalPages={totalPages} onPageChange={setPage}>{data.total} emails</Pagination>
            </div>
          )}
        </>
      )}
    </SectionCard>
  );
}
