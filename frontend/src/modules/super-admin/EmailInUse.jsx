import { reasonReady } from "../../utils/reasonRules";
import { useRef, useState } from "react";
import { MailX } from "lucide-react";
import { Link } from "react-router-dom";

import { Button, FORM_CONTROL_CLASS } from "../../components/billing-ui";
import { checkEmailUse, releaseEmail } from "../../service/orgAdminInviteService";
import { checkEmail } from "../../utils/credential-rules";
import SmartReason from "../../components/SmartReason";

/** Item 336, Zoiko staff only: is this email taken? Asked when the person leaves the field and once more before the invite is sent.
 *  An Org Admin never gets this answer (no enumeration). When the check itself fails, the server still refuses the invite. */
export function useEmailUse(organizationId) {
  const [use, setUse] = useState(null);
  const latest = useRef(0);
  const check = async (email) => {
    const mine = ++latest.current;
    if (!email.trim() || checkEmail(email)) { setUse(null); return null; }
    let found = null;
    try { found = await checkEmailUse(email.trim(), organizationId); } catch { /* the invite call decides */ }
    if (mine === latest.current) setUse(found?.in_use ? found : null);
    return found?.in_use ? found : null;
  };
  const clear = () => { latest.current += 1; setUse(null); };
  return { use, check, clear };
}

/** Says who has the email and offers the way out: release it here (a deactivated account), or go to that account's organization. */
export default function EmailInUse({ use, onReleased, organizationId }) {
  const [open, setOpen] = useState(false);
  const [reason, setReason] = useState("");
  const [sure, setSure] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  if (!use) return null;
  const { account } = use;
  const release = async () => {
    setBusy(true); setError(null);
    try { await releaseEmail(account.id, reason.trim()); onReleased(account.email); } catch (e) { setError(e?.message || "The email could not be released."); setBusy(false); }
  };
  return (
    <div data-testid="email-in-use" className="mt-2 space-y-2 rounded-lg border border-amber-300 bg-amber-50 p-3 text-sm text-amber-950">
      <p role="alert">{use.message}</p>
      {account.is_active && account.organization_id && String(account.organization_id) !== String(organizationId ?? "") ? (
        <Link to={`/super-admin/organizations/${account.organization_id}`} className="font-semibold underline">Open {account.organization_name || "that organization"}</Link>
      ) : null}
      {!account.is_active && !open ? <Button size="sm" icon={MailX} onClick={() => setOpen(true)}>Release email</Button> : null}
      {!account.is_active && open ? (
        <div className="space-y-2" role="group" aria-label="Release email">
          <p>{account.email} becomes free. The old account stays closed as history and can&apos;t be reactivated afterwards.</p>
          <label htmlFor="release-reason" className="block font-medium">Reason (kept in the audit history)</label>
          <textarea id="release-reason" autoFocus rows={2} value={reason} onChange={(e) => setReason(e.target.value)} className={FORM_CONTROL_CLASS} />
          <SmartReason ask={{ staff: true, action: "request", type: "email_release", ids: [account.id] }} value={reason} onPick={setReason} />
          <label className="flex items-start gap-2"><input type="checkbox" className="mt-1" checked={sure} onChange={(e) => setSure(e.target.checked)} /> I understand that this account can&apos;t be opened again.</label>
          {error ? <p role="alert" className="font-medium text-red-700">{error}</p> : null}
          <div className="flex flex-wrap gap-2">
            <Button size="sm" variant="primary" loading={busy} disabled={!reasonReady(reason) || !sure} onClick={release}>Release email</Button>
            <Button size="sm" disabled={busy} onClick={() => setOpen(false)}>Cancel</Button>
          </div>
        </div>
      ) : null}
    </div>
  );
}
