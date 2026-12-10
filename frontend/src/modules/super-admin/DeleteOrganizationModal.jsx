import React, { useState } from "react";
import { AlertTriangle, Trash2 } from "lucide-react";
import { Modal, Field, Button } from "../../components/billing-ui";
import { purgeOrganization } from "../../service/commercialService";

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
 */
export default function DeleteOrganizationModal({ organization, onClose, onDeleted }) {
  const [reason, setReason] = useState("");
  const [confirmation, setConfirmation] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);

  const code = organization?.organization_code || "";
  const name = organization?.organization_name || `Organization #${organization?.id}`;
  const codeMatches = code !== "" && confirmation.trim() === code;
  const reasonValid = reason.trim().length >= 3;
  const canSubmit = codeMatches && reasonValid && !busy;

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
      });
      onDeleted(res?.message || `Organization "${name}" (${code}) was permanently deleted.`);
    } catch (err) {
      setError(err?.message || "The organization could not be deleted. Nothing was removed.");
      setBusy(false);
    }
  }

  const users = organization?.total_users;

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
            disabled={!codeMatches || !reasonValid}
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

        <Field label="Reason" htmlFor="delete-org-reason" required hint="Stored verbatim in the platform audit trail (at least 3 characters).">
          <textarea
            id="delete-org-reason"
            required
            minLength={3}
            rows={2}
            value={reason}
            disabled={busy}
            onChange={(e) => setReason(e.target.value)}
            className="w-full rounded-lg border border-slate-200 px-3 py-2 text-sm focus:border-brand-300 focus:outline-none focus:ring-2 focus:ring-brand-100 disabled:bg-slate-50"
          />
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
