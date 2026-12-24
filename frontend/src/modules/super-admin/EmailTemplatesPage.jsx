import React, { useCallback, useEffect, useMemo, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { Eye, FileText, Lock } from "lucide-react";

import { Button, DataTable, FORM_CONTROL_CLASS, PageHeader } from "../../components/billing-ui";
import { ErrorState } from "../../components/billing-shared";
import { listEmailTemplates, previewEmailTemplate, toggleEmailTemplate } from "../../service/emailTemplateService";
import { useStepUp } from "../tax-control-center/shared";
import { formatDateTime } from "./constants";
import { PreviewTemplateDialog, ToggleTemplateDialog } from "./EmailTemplateDialogs";

/* Super Admin "Email templates" (24 Dec 2026): every ZB-* email template, who receives it, whose branding it carries and
 * whether it is switched on. Platform Administrators switch a template on or off with a reason (audited); everyone else who
 * can see email delivery reads it. Security templates are always on. */
export const ALWAYS_ON = "Security emails are always on";
const errText = (err, fallback) => err?.detail || err?.message || fallback;

export function StatusBadge({ enabled }) {
  return enabled
    ? <span className="inline-flex rounded-full bg-green-100 px-2.5 py-0.5 text-xs font-semibold text-green-800">On</span>
    : <span className="inline-flex rounded-full bg-slate-200 px-2.5 py-0.5 text-xs font-semibold text-slate-800">Off</span>;
}

export default function EmailTemplatesPage() {
  const [params, setParams] = useSearchParams();
  const focusId = params.get("template") || "";
  const [data, setData] = useState(null);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);
  const [search, setSearch] = useState(focusId);
  const [family, setFamily] = useState("");
  const [status, setStatus] = useState("");
  const [recipient, setRecipient] = useState("");
  const [toggling, setToggling] = useState(null);
  const [notice, setNotice] = useState("");
  const [preview, setPreview] = useState({ data: null, loading: false, error: "" });
  const stepUp = useStepUp();                     // asks for an authenticator code when the server requires one

  const load = useCallback(() => {
    setLoading(true);
    return listEmailTemplates()
      .then((res) => { setData(res); setError(""); })
      .catch((e) => setError(errText(e, "Could not load email templates.")))
      .finally(() => setLoading(false));
  }, []);
  useEffect(() => { load(); }, [load]);
  useEffect(() => { if (focusId) setSearch(focusId); }, [focusId]);

  const rows = useMemo(() => {
    const q = search.trim().toLowerCase();
    return (data?.items || []).filter((t) => (
      (!q || t.template_id.toLowerCase().includes(q) || t.name.toLowerCase().includes(q))
      && (!family || t.family === family)
      && (!status || (status === "on" ? t.enabled : !t.enabled))
      && (!recipient || t.recipient_type === recipient)
    ));
  }, [data, search, family, status, recipient]);

  const canManage = Boolean(data?.can_manage);

  const openPreview = async (t) => {
    setPreview({ data: null, loading: true, error: "" });
    try {
      setPreview({ data: await previewEmailTemplate(t.template_id), loading: false, error: "" });
    } catch (e) {
      setPreview({ data: null, loading: false, error: errText(e, "Could not load the preview.") });
    }
  };

  const confirmToggle = async (t, enabled, reason) => {
    const out = await stepUp.run((factor) => toggleEmailTemplate(t.template_id, enabled, reason, factor));
    if (out === null) throw new Error("Cancelled: the template was not changed.");      // the code prompt was closed
    setToggling(null);
    setNotice(`${t.template_id} is now ${enabled ? "on" : "off"}.`);
    await load();
  };

  const clearSearch = (value) => {
    setSearch(value);
    if (focusId && value !== focusId) { params.delete("template"); setParams(params, { replace: true }); }
  };

  const columns = [
    { key: "template", label: "Template", render: (t) => (
      <div className="min-w-0" data-testid={`template-row-${t.template_id}`}>
        <p className="text-sm font-semibold text-slate-900">{t.template_id} <span className="font-normal text-slate-700">{t.name}</span></p>
        {t.note && !t.always_on && <p className="mt-0.5 text-xs font-medium text-amber-800">{t.note}</p>}
      </div>
    ) },
    { key: "family", label: "Family", width: 80, render: (t) => <span className="text-xs font-semibold text-slate-700">{t.family}</span> },
    { key: "recipient", label: "Who receives it", width: 160, render: (t) => <span className="text-sm text-slate-700">{t.recipient_label}</span> },
    { key: "branding", label: "Branding", width: 130, render: (t) => <span className="text-sm text-slate-700">{t.branding_label}</span> },
    { key: "status", label: "Status", width: 90, render: (t) => <StatusBadge enabled={t.enabled} /> },
    { key: "changed", label: "Last changed", width: 170, render: (t) => (
      t.changed_at
        ? <span className="text-xs text-slate-600">{t.changed_by || "—"}<br />{formatDateTime(t.changed_at)}</span>
        : <span className="text-xs text-slate-600">{t.default_off ? "Off by default" : "Never changed"}</span>
    ) },
    { key: "actions", label: "Actions", width: 220, render: (t) => (
      <div className="flex flex-wrap items-center gap-2">
        <Button size="sm" variant="secondary" icon={Eye} onClick={() => openPreview(t)} aria-label={`Preview ${t.template_id}`}>Preview</Button>
        {t.always_on ? (
          <span className="inline-flex items-center gap-1 text-xs font-medium text-slate-700" data-testid={`always-on-${t.template_id}`}>
            <Lock size={14} aria-hidden="true" />{ALWAYS_ON}
          </span>
        ) : canManage ? (
          <Button size="sm" variant={t.enabled ? "secondary" : "primary"} role="switch" aria-checked={t.enabled}
                  aria-label={`${t.template_id} ${t.enabled ? "on, turn off" : "off, turn on"}`}
                  onClick={() => { setNotice(""); setToggling(t); }}>
            {t.enabled ? "Turn off" : "Turn on"}
          </Button>
        ) : null}
      </div>
    ) },
  ];

  return (
    <div className="space-y-6">
      <PageHeader
        title="Email templates"
        description="Every email the platform can send: who receives it, whose branding it carries, and whether it is switched on. A switched-off template is skipped and listed on the Email delivery page."
        icon={FileText}
        accent="brand"
        crumbs={[{ label: "Email delivery", href: "/super-admin/email-delivery" }, { label: "Email templates" }]}
        meta={data ? `${data.total} templates` : null}
      />
      {!canManage && data && (
        <p data-testid="read-only-note" className="rounded-lg bg-slate-50 p-3 text-sm text-slate-700">
          Read-only. Only a Platform Administrator can switch email templates on or off.
        </p>
      )}
      {notice && <p role="status" className="rounded-lg bg-green-50 p-3 text-sm font-medium text-green-800">{notice}</p>}
      <section aria-labelledby="email-templates-list" className="rounded-2xl border border-slate-200 bg-white p-4 shadow-sm sm:p-5">
        <h2 id="email-templates-list" className="text-base font-semibold text-slate-900">Templates</h2>
        <p className="mb-4 mt-1 text-xs text-slate-600">Search by id or name, or filter by family, status and who receives it.</p>
        <div className="mb-4 flex flex-wrap items-end gap-3" data-testid="template-filters">
          <label className="text-xs font-semibold text-slate-600">
            Search
            <input type="search" aria-label="Search templates" value={search} onChange={(e) => clearSearch(e.target.value)}
                   placeholder="ZB-INV-013 or past due" className={`${FORM_CONTROL_CLASS} mt-1 block min-w-[14rem]`} />
          </label>
          <label className="text-xs font-semibold text-slate-600">
            Family
            <select aria-label="Filter by family" className={`${FORM_CONTROL_CLASS} mt-1 block`} value={family} onChange={(e) => setFamily(e.target.value)}>
              <option value="">All families</option>
              {(data?.families || []).map((f) => <option key={f} value={f}>{f}</option>)}
            </select>
          </label>
          <label className="text-xs font-semibold text-slate-600">
            Status
            <select aria-label="Filter by status" className={`${FORM_CONTROL_CLASS} mt-1 block`} value={status} onChange={(e) => setStatus(e.target.value)}>
              <option value="">On and off</option>
              <option value="on">On</option>
              <option value="off">Off</option>
            </select>
          </label>
          <label className="text-xs font-semibold text-slate-600">
            Who receives it
            <select aria-label="Filter by recipient" className={`${FORM_CONTROL_CLASS} mt-1 block`} value={recipient} onChange={(e) => setRecipient(e.target.value)}>
              <option value="">Everyone</option>
              {(data?.recipient_types || []).map((r) => <option key={r.value} value={r.value}>{r.label}</option>)}
            </select>
          </label>
        </div>
        {error ? (
          <ErrorState title="Unable to load email templates" message={error} onRetry={load} />
        ) : (
          <DataTable columns={columns} data={rows} loading={loading} rowKey={(t) => t.template_id} minWidth={980}
                     caption="Email templates" emptyTitle="No templates match" emptyMessage="No template matches these filters." />
        )}
      </section>
      <ToggleTemplateDialog template={toggling} onClose={() => setToggling(null)} onConfirm={confirmToggle} />
      {stepUp.modal}
      <PreviewTemplateDialog preview={preview.data} loading={preview.loading} error={preview.error}
                             onClose={() => setPreview({ data: null, loading: false, error: "" })} />
    </div>
  );
}
