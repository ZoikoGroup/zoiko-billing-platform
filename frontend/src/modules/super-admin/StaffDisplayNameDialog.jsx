import React, { useEffect, useId, useState } from "react";

import { Button, Modal } from "../../components/billing-ui";
import { isGenericName } from "./staffPageText";

/* The name shown for a Zoiko staff member (28 Dec 2026, item 53). The email, which is what they sign in with, never changes here.
 * The server writes the change to the audit log. */
export default function StaffDisplayNameDialog({ user, busy = false, error = null, onSave, onCancel }) {
  const id = useId();
  const [first, setFirst] = useState("");
  const [last, setLast] = useState("");
  useEffect(() => { setFirst(user?.first_name || ""); setLast(user?.last_name || ""); }, [user]);
  if (!user) return null;
  const names = { first_name: first.trim(), last_name: last.trim() };
  const full = `${names.first_name} ${names.last_name}`.trim();
  const same = names.first_name === (user.first_name || "") && names.last_name === (user.last_name || "");
  const input = "mt-1 w-full rounded-lg border border-slate-300 p-2 text-sm focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-600";
  const formId = `${id}-form`;
  return (
    <Modal open onClose={busy ? () => {} : onCancel} title={`Set display name for ${user.email}`} size="sm"
           description="Shown to other Zoiko staff and in the audit log. The email stays the same."
           footer={(
             <div className="flex flex-col-reverse gap-2 sm:flex-row sm:justify-end">
               <Button variant="secondary" className="min-h-11" onClick={onCancel} disabled={busy}>Cancel</Button>
               <Button variant="primary" type="submit" form={formId} className="min-h-11" loading={busy}
                       disabled={busy || same || !names.first_name || !names.last_name}>Save name</Button>
             </div>
           )}>
      <form id={formId} className="grid gap-3 sm:grid-cols-2" onSubmit={(e) => { e.preventDefault(); if (!same) onSave(names); }}>
        <div>
          <label htmlFor={`${id}-first`} className="block text-sm font-medium text-slate-700">First name</label>
          <input id={`${id}-first`} className={input} value={first} maxLength={100} required autoComplete="off" onChange={(e) => setFirst(e.target.value)} />
        </div>
        <div>
          <label htmlFor={`${id}-last`} className="block text-sm font-medium text-slate-700">Last name</label>
          <input id={`${id}-last`} className={input} value={last} maxLength={100} required autoComplete="off" onChange={(e) => setLast(e.target.value)} />
        </div>
      </form>
      {isGenericName(full) ? <p className="mt-2 text-xs text-slate-600">“{full}” is a generic name, so lists keep showing the email first.</p> : null}
      {error ? <p role="alert" className="mt-2 rounded-lg bg-red-50 p-2 text-sm text-red-800">{error}</p> : null}
    </Modal>
  );
}
