import { useEffect, useId, useState } from "react";
import { User } from "lucide-react";

import { Field, FORM_CONTROL_CLASS, FormGrid, FormModal } from "./billing-ui";
import { useAuth } from "../context/AuthContext";
import { ROLE_LABELS } from "../config/roles";
import { api } from "../service/api";
import { errorReferenceFor, formatReference } from "../service/errorReference";
import { PHONE_HINT, phoneInput, phoneProblem } from "../utils/phone-rules";
import { personNameError } from "../utils/text-validation";

/* My profile (item 282): a person in an organization changes their own name and phone. The email and the role are shown, not
 * edited: the server refuses them too. */

export const updateMyProfile = (body) => api.patch("/api/auth/me/profile", body);

const FIELDS = ["first_name", "last_name", "phone"];

export default function MyProfileDialog({ open, onClose }) {
  const { user, role, updateUser } = useAuth();
  const id = useId();
  const [form, setForm] = useState({ first_name: "", last_name: "", phone: "" });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);

  useEffect(() => {
    if (!open) return;
    setForm(Object.fromEntries(FIELDS.map((k) => [k, user?.[k] || ""])));
    setError(null);
  }, [open, user]);

  const changes = Object.fromEntries(FIELDS.filter((k) => form[k].trim() !== (user?.[k] || "")).map((k) => [k, form[k].trim()]));
  const phoneError = "phone" in changes ? phoneProblem(form.phone) : "";
  const problem = (!form.first_name.trim() && "Enter a first name.") || (!form.last_name.trim() && "Enter a last name.")
    || ("first_name" in changes && personNameError("First name", form.first_name))
    || ("last_name" in changes && personNameError("Last name", form.last_name)) || phoneError || "";

  const submit = async () => {
    if (problem) { setError(problem); return; }
    if (Object.keys(changes).length === 0) { onClose(); return; }
    setBusy(true);
    setError(null);
    try {
      const saved = await updateMyProfile(changes);
      updateUser(Object.fromEntries(FIELDS.map((k) => [k, saved?.[k] ?? form[k].trim()])));
      onClose();
    } catch (err) {
      setError(err);
    } finally {
      setBusy(false);
    }
  };
  const ref = errorReferenceFor(error);
  const set = (k) => (e) => setForm((f) => ({ ...f, [k]: e.target.value }));

  return (
    <FormModal open={open} onClose={onClose} onSubmit={submit} busy={busy} icon={User} title="My profile" submitLabel="Save"
      description={`${user?.email || ""}${ROLE_LABELS[role] ? ` · ${ROLE_LABELS[role]}` : ""}`}
      error={error ? <span>{typeof error === "string" ? error : error.message || "Couldn't save your profile."}
        {ref && <span className="mt-1 block text-xs opacity-80">{formatReference(ref)}</span>}</span> : null}>
      <FormGrid>
        <Field label="First name" htmlFor={`${id}-first`} required>
          <input id={`${id}-first`} className={FORM_CONTROL_CLASS} value={form.first_name} maxLength={120} required autoComplete="given-name" onChange={set("first_name")} />
        </Field>
        <Field label="Last name" htmlFor={`${id}-last`} required>
          <input id={`${id}-last`} className={FORM_CONTROL_CLASS} value={form.last_name} maxLength={120} required autoComplete="family-name" onChange={set("last_name")} />
        </Field>
        <Field label="Phone" htmlFor={`${id}-phone`} hint={phoneError || PHONE_HINT}>
          <input id={`${id}-phone`} type="tel" className={FORM_CONTROL_CLASS} value={form.phone} autoComplete="tel" onChange={phoneInput(set("phone"))} />
        </Field>
      </FormGrid>
      <p className="mt-3 text-xs text-slate-500">Your role is changed by an Org Admin in User Management, not here.</p>
    </FormModal>
  );
}
