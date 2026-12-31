import React, { useEffect, useState } from "react";

import { Button, Modal } from "../../components/billing-ui";
import SmartReason from "../../components/SmartReason";

export const REASON_MIN = 10;

/* Switch one email template on or off. A reason of at least 10 characters is required; it is saved with the change and
 * written to the audit trail with who and when. */
export function ToggleTemplateDialog({ template, onClose, onConfirm }) {
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  useEffect(() => { setReason(""); setError(""); setBusy(false); }, [template]);
  if (!template) return null;
  const turningOn = !template.enabled;
  const trimmed = reason.trim();
  const tooShort = trimmed.length < REASON_MIN;
  const submit = async (e) => {
    e.preventDefault();
    if (tooShort) { setError(`Give a reason of at least ${REASON_MIN} characters.`); return; }
    setBusy(true); setError("");
    try {
      await onConfirm(template, turningOn, trimmed);
    } catch (err) {
      setError(err?.detail || err?.message || "That did not work.");
      setBusy(false);
    }
  };
  return (
    <Modal open onClose={onClose} size="md" tone={turningOn ? "default" : "warning"}
           title={turningOn ? `Turn on ${template.template_id}?` : `Turn off ${template.template_id}?`}
           description={template.name}
           footer={(
             <div className="flex justify-end gap-2">
               <Button variant="secondary" onClick={onClose} disabled={busy}>Cancel</Button>
               <Button variant="primary" type="submit" form="toggle-template-form" disabled={busy}>
                 {turningOn ? "Turn on" : "Turn off"}
               </Button>
             </div>
           )}>
      <form id="toggle-template-form" onSubmit={submit} noValidate>
        <p className="text-sm text-slate-700">
          {turningOn
            ? "This email will be sent again whenever its event happens."
            : "This email will not be sent. Each skipped email is listed on the Email delivery page as \"template switched off\"."}
        </p>
        {template.note && !template.always_on && (
          <p data-testid="toggle-template-note" className="mt-3 rounded-lg bg-amber-50 p-3 text-sm font-medium text-amber-900">{template.note}</p>
        )}
        <label htmlFor="toggle-template-reason" className="mt-4 block text-sm font-medium text-slate-700">
          Reason (at least {REASON_MIN} characters)
        </label>
        <textarea id="toggle-template-reason" value={reason} rows={3} maxLength={500} required
                  aria-invalid={Boolean(error) || undefined} aria-describedby="toggle-template-error"
                  onChange={(e) => { setReason(e.target.value); if (error) setError(""); }}
                  className="mt-1 block w-full rounded-lg border border-slate-300 p-2 text-sm focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-600" />
        <SmartReason ask={{ staff: true, action: "request", type: "email_template", flag: template.template_id }} value={reason} onPick={setReason} />
        <p id="toggle-template-error" role="alert" className="mt-2 min-h-[1.25rem] text-sm text-red-700">{error}</p>
      </form>
    </Modal>
  );
}

/* A preview with sample values ([variable_name]). The HTML is shown in a sandboxed frame: no scripts, nothing is sent. */
export function PreviewTemplateDialog({ preview, loading, error, onClose }) {
  if (!preview && !loading && !error) return null;
  return (
    <Modal open onClose={onClose} size="lg" title={preview ? `Preview ${preview.template_id}` : "Preview"}
           description={preview?.name}
           footer={<div className="flex justify-end"><Button variant="secondary" onClick={onClose}>Close</Button></div>}>
      {loading && <p role="status" className="text-sm text-slate-600">Loading preview…</p>}
      {error && <p role="alert" className="text-sm text-red-700">{error}</p>}
      {preview && (
        <>
          <p className="text-sm text-slate-700"><span className="font-semibold">Subject:</span> {preview.subject}</p>
          <p className="mt-1 text-xs text-slate-600">{preview.source_label}. Sample values are shown as [name].</p>
          <iframe title={`Preview of ${preview.template_id}`} sandbox="" srcDoc={preview.rendered_html}
                  className="mt-3 h-[60vh] w-full rounded-lg border border-slate-200 bg-white" />
        </>
      )}
    </Modal>
  );
}
