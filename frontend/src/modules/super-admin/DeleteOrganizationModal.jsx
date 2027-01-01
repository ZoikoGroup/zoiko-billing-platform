import { reasonReady } from "../../utils/reasonRules";
import React, { useEffect, useState } from "react";
import { AlertTriangle, Loader2, ReceiptText, Trash2 } from "lucide-react";
import { Modal, Field, Button } from "../../components/billing-ui";
import { getOrganizationPurgePreview, purgeOrganization } from "../../service/commercialService";
import SmartReason from "../../components/SmartReason";

// The platform's own commercial organization (backend
// organization_purge_service.PLATFORM_ORGANIZATION_CODE). The backend refuses
// to delete it; the UI does not offer the action at all.
export const PLATFORM_ORGANIZATION_CODE = "ZOIKO_PLATFORM";

export function canDeleteOrganization(org) {
  return Boolean(org && org.id != null && org.organization_code && org.organization_code !== PLATFORM_ORGANIZATION_CODE);
}

const REMOVED_DATA = [
  "All users and the organization admin accounts (they can no longer sign in)",
  "Customers, invoices, payments, credit notes and the full billing history",
  "Subscriptions, plan entitlements and usage records",
  "Settings, integrations, email logs and AI assistant conversations",
];

/**
 * Permanent, irreversible organization hard-delete
 * (POST /api/super-admin/organizations/{id}/purge).
 *
 * The delete button stays disabled until the exact organization code is
 * typed and a reason is given; the backend re-validates both, refuses the
 * platform organization and the actor's own organization, and records the
 * reason on the platform audit trail. Any refusal is shown inside the dialog.
 *
 * An organization with invoices or payments is refused unless the admin
 * explicitly confirms its billing history should be erased too (a
 * data-erasure request); the preview loaded on open says whether that applies.
 */
export default function DeleteOrganizationModal({ organization, onClose, onDeleted }) {
  const [reason, setReason] = useState("");
  const [confirmation, setConfirmation] = useState("");
  const [eraseBilling, setEraseBilling] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  // null while loading; { failed: true } if the preview couldn't load (the
  // backend still enforces every rule, so deleting stays possible).
  const [preview, setPreview] = useState(null);

  useEffect(() => {
    let live = true;
    getOrganizationPurgePreview(organization.id).then(
      (p) => live && setPreview(p || { failed: true }),
      () => live && setPreview({ failed: true }),
    );
    return () => { live = false; };
  }, [organization.id]);

  const code = organization?.organization_code || "";
  const name = organization?.organization_name || `Organization #${organization?.id}`;
  const codeMatches = code !== "" && confirmation.trim() === code;
  const reasonValid = reasonReady(reason);
  const loadingPreview = preview === null;
  const blocked = preview?.deletable === false;
  const hasBilling = Boolean(preview?.has_financial_records);
  const billingOk = !hasBilling || eraseBilling;
  const canSubmit = codeMatches && reasonValid && billingOk && !blocked && !loadingPreview && !busy;

  function close() {
    if (!busy) onClose();
  }

  async function handleSubmit(e) {
    e.preventDefault();
    if (!canSubmit) return;
    setBusy(true);
    setError(null);
    try {
      const res = await purgeOrganization(organization.id, {
        reason: reason.trim(),
        confirmation: confirmation.trim(),
        // Sent whenever the box is ticked, so a preview that failed to load
        // can still go through once the backend's refusal explains why.
        deleteFinancialRecords: eraseBilling,
      });
      onDeleted(res?.message || `Organization "${name}" (${code}) was permanently deleted.`);
    } catch (err) {
      setError(err?.message || "The organization could not be deleted. Nothing was removed.");
      setBusy(false);
    }
  }

  const users = preview?.users ?? organization?.total_users;
  // When the preview failed, a refusal mentioning billing history unlocks the
  // erasure checkbox so the admin can still confirm it.
  const offerErasure = hasBilling || (preview?.failed && /billing history/i.test(error || ""));

  return (
    <Modal
      open
      onClose={close}
      closeOnBackdrop={!busy}
      title="Delete organization permanently"
      description="This action cannot be undone."
      icon={Trash2}
      tone="danger"
      size="md"
      footer={
        <>
          <Button variant="secondary" onClick={close} disabled={busy}>Cancel</Button>
          <Button
            type="submit"
            form="delete-organization-form"
            variant="destructive"
            icon={Trash2}
            loading={busy}
            disabled={!canSubmit}
          >
            {busy ? "Deleting…" : "Delete permanently"}
          </Button>
        </>
      }
    >
      <form id="delete-organization-form" onSubmit={handleSubmit} className="space-y-4">
        <div className="rounded-xl border border-slate-200 bg-slate-50 px-4 py-3">
          <p className="text-sm font-semibold text-slate-900" data-testid="delete-org-name">{name}</p>
          <p className="mt-0.5 text-xs text-slate-500">
            Code <span className="font-mono font-semibold text-slate-700">{code}</span>
            {users != null ? ` · ${users} user${users === 1 ? "" : "s"}` : ""}
          </p>
        </div>

        <div className="rounded-xl border border-red-200 bg-red-50 px-4 py-3 text-xs text-red-800">
          <p className="flex items-center gap-1.5 font-semibold">
            <AlertTriangle size={14} aria-hidden="true" /> Everything that belongs to this organization is permanently removed:
          </p>
          <ul className="mt-2 list-disc space-y-1 pl-5">
            {REMOVED_DATA.map((item) => <li key={item}>{item}</li>)}
          </ul>
          <p className="mt-2">
            To only stop access while keeping billing history, deactivate the organization from its
            detail page instead.
          </p>
        </div>

        {loadingPreview && (
          <p className="flex items-center gap-2 text-xs text-slate-500" aria-live="polite">
            <Loader2 size={13} className="animate-spin" aria-hidden="true" /> Checking what this organization holds…
          </p>
        )}

        {blocked && (
          <div role="alert" className="rounded-lg border border-red-300 bg-red-50 px-3 py-2 text-sm text-red-800">
            <p className="font-semibold">This organization can't be deleted.</p>
            <p className="mt-0.5">{preview.blocked_reason}</p>
          </div>
        )}

        {!blocked && offerErasure && (
          <div className="rounded-xl border border-amber-300 bg-amber-50 px-4 py-3 text-xs text-amber-900" data-testid="delete-org-billing">
            <p className="flex items-center gap-1.5 font-semibold">
              <ReceiptText size={14} aria-hidden="true" />
              {preview?.financial_summary ? `This organization has ${preview.financial_summary}.` : "This organization has billing history."}
            </p>
            <p className="mt-1">
              Deleting it also erases that billing history for good. Only do this for a data-erasure request;
              otherwise deactivate the organization, which keeps its records.
            </p>
            <label className="mt-2 flex items-start gap-2 font-medium">
              <input
                type="checkbox"
                className="mt-0.5 h-4 w-4 rounded border-amber-400 text-red-600 focus:ring-red-200"
                checked={eraseBilling}
                disabled={busy}
                onChange={(e) => setEraseBilling(e.target.checked)}
              />
              <span>I confirm this is a data-erasure request and the billing history must be permanently deleted.</span>
            </label>
          </div>
        )}

        <Field label="Reason" htmlFor="delete-org-reason" required hint="Stored verbatim in the platform audit trail (at least 10 characters).">
          <textarea
            id="delete-org-reason"
            required
            minLength={10}
            rows={2}
            value={reason}
            disabled={busy}
            onChange={(e) => setReason(e.target.value)}
            className="w-full rounded-lg border border-slate-200 px-3 py-2 text-sm focus:border-brand-300 focus:outline-none focus:ring-2 focus:ring-brand-100 disabled:bg-slate-50"
          />
          <SmartReason ask={{ staff: true, action: "request", type: "organization_delete", ids: [organization.id] }} value={reason} onPick={setReason} />
        </Field>

        <Field label={`Type ${code} to confirm`} htmlFor="delete-org-confirm" required hint="Must match the organization code exactly.">
          <input
            id="delete-org-confirm"
            required
            value={confirmation}
            disabled={busy}
            onChange={(e) => setConfirmation(e.target.value)}
            autoComplete="off"
            spellCheck={false}
            placeholder={code}
            className="w-full rounded-lg border border-slate-200 px-3 py-2 font-mono text-sm focus:border-red-300 focus:outline-none focus:ring-2 focus:ring-red-100 disabled:bg-slate-50"
          />
        </Field>

        {busy && (
          <p className="text-xs text-slate-500" aria-live="polite">
            Deleting all of this organization's data — this can take up to a minute. Don't close this window.
          </p>
        )}

        {error && (
          <div role="alert" className="rounded-lg border border-red-300 bg-red-50 px-3 py-2 text-sm text-red-800">
            <p className="font-semibold">The organization was not deleted.</p>
            <p className="mt-0.5">{error}</p>
          </div>
        )}
      </form>
    </Modal>
  );
}
