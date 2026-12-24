import { useEffect, useId, useState } from "react";
import { User } from "lucide-react";

import { Field, FORM_CONTROL_CLASS, FormGrid, FormModal } from "./billing-ui";
import { useAuth } from "../context/AuthContext";
import { api } from "../service/api";
import { errorReferenceFor, formatReference } from "../service/errorReference";

/* Zoiko staff: set your own display name from the account menu (24 Dec 2026). The server records the change on the platform
 * audit trail with the old and new name; screens then show "Name (email)" so two staff are never confused. */

export const updateMyDisplayName = (body) => api.patch("/api/auth/me/display-name", body);

export default function DisplayNameDialog({ open, onClose }) {
  const { user, updateUser } = useAuth();
  const id = useId();
  const [first, setFirst] = useState("");
  const [last, setLast] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);

  useEffect(() => {
    if (!open) return;
    setFirst(user?.first_name || "");
    setLast(user?.last_name || "");
    setError(null);
  }, [open, user]);

  const submit = async () => {
    if (!first.trim()) { setError("Enter a first name."); return; }
    setBusy(true);
    setError(null);
    try {
      const saved = await updateMyDisplayName({ first_name: first.trim(), last_name: last.trim() });
      updateUser({ first_name: saved?.first_name ?? first.trim(), last_name: saved?.last_name ?? last.trim() });
      onClose();
    } catch (err) {
      setError(err?.message || "Couldn't save your name.");
    } finally {
      setBusy(false);
    }
  };
  const ref = errorReferenceFor(error);

  return (
    <FormModal open={open} onClose={onClose} onSubmit={submit} busy={busy} icon={User} title="Change display name"
               submitLabel="Save name"
               description={`Shown to other Zoiko staff as "Name (${user?.email || "your email"})". The change is recorded in the audit log.`}
               error={error ? <span>{error}{ref && <span className="mt-1 block text-xs opacity-80">{formatReference(ref)}</span>}</span> : null}>
      <FormGrid>
        <Field label="First name" htmlFor={`${id}-first`} required>
          <input id={`${id}-first`} className={FORM_CONTROL_CLASS} value={first} maxLength={100} required autoComplete="given-name"
                 onChange={(e) => setFirst(e.target.value)} />
        </Field>
        <Field label="Last name" htmlFor={`${id}-last`}>
          <input id={`${id}-last`} className={FORM_CONTROL_CLASS} value={last} maxLength={100} autoComplete="family-name"
                 onChange={(e) => setLast(e.target.value)} />
        </Field>
      </FormGrid>
    </FormModal>
  );
}
