import { useState } from "react";
import { MailPlus } from "lucide-react";

import { Button, Field, FORM_CONTROL_CLASS, FormGrid, FormModal } from "../../components/billing-ui";
import EmailFieldError from "../../components/EmailFieldError";
import { inviteOrgAdmin, resendOrgAdminInvite } from "../../service/orgAdminInviteService";
import { checkEmail } from "../../utils/credential-rules";
import { personNameError } from "../../utils/text-validation";

/* Item 278: an organization created here (a group company, an enterprise customer) gets its first Org Admin by email, without the
 * self-serve checkout. The person sets their own password from the link; nobody at Zoiko sees or chooses one. */

const sentWords = (email, sent) => (sent === false
  ? { ok: false, text: `${email} was added, but the email could not be delivered. Use Resend the invite to try again.` }
  : { ok: true, text: `Invite sent to ${email}. They set their own password from the link in the email.` });

export function InviteForm({ organizationId, orgName, onClose, onDone }) {
  const [form, setForm] = useState({ email: "", first_name: "", last_name: "" });
  const [checked, setChecked] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const set = (k) => (e) => { const v = e.target.value; setForm((f) => ({ ...f, [k]: v })); };
  const emailProblem = checked ? checkEmail(form.email) : null;
  const first = personNameError("First name", form.first_name), last = personNameError("Last name", form.last_name);
  const submit = async () => {
    setChecked(true);
    if (!form.first_name.trim()) { setError("Enter the person's first name."); return; }
    if (checkEmail(form.email) || first || last) return;
    setBusy(true); setError(null);
    try {
      const user = await inviteOrgAdmin(organizationId, { ...form, email: form.email.trim() });
      onDone(sentWords(user.email || form.email.trim(), user.invite_email_sent));
    } catch (e) { setError(e?.message || "The invite could not be created."); } finally { setBusy(false); }
  };
  return (
    <FormModal open onClose={onClose} onSubmit={submit} busy={busy} error={error} icon={MailPlus} title="Invite the first Org Admin" submitLabel="Send the invite"
      description={`They get an email to join ${orgName} and set their own password. No card is needed.`}>
      <FormGrid>
        <Field label="First name" htmlFor="first-admin-first" required error={first}><input id="first-admin-first" autoComplete="off" className={FORM_CONTROL_CLASS} value={form.first_name} onChange={set("first_name")} /></Field>
        <Field label="Last name" htmlFor="first-admin-last" error={last}><input id="first-admin-last" autoComplete="off" className={FORM_CONTROL_CLASS} value={form.last_name} onChange={set("last_name")} /></Field>
        <div className="sm:col-span-2">
          <Field label="Email" htmlFor="first-admin-email" required>
            <input id="first-admin-email" type="email" autoComplete="off" className={FORM_CONTROL_CLASS} value={form.email} onChange={set("email")} onBlur={() => setChecked(true)} aria-invalid={emailProblem ? true : undefined} />
            <EmailFieldError id="first-admin-email-error" problem={emailProblem} onUse={(email) => setForm((f) => ({ ...f, email }))} />
          </Field>
        </div>
      </FormGrid>
    </FormModal>
  );
}

/** On the organization page: offered while the organization has no Org Admin, and Resend while the invite isn't used. */
export default function InviteFirstAdmin({ organizationId, orgName, administrators = [], onChanged }) {
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [said, setSaid] = useState(null);
  const admins = administrators.filter((a) => String(a.role || "").toLowerCase() === "org_admin" && a.is_active);
  const invited = admins.length > 0 && admins.every((a) => !a.is_verified) ? admins : [];
  const resend = async (a) => {
    setBusy(true); setSaid(null);
    try { const r = await resendOrgAdminInvite(a.id); setSaid(sentWords(a.email, r.email_sent)); } catch (e) { setSaid({ ok: false, text: e?.message || "The invite could not be sent." }); } finally { setBusy(false); }
  };
  if (admins.length && !invited.length && !said) return null;
  return (
    <div className="mt-3 space-y-2" data-testid="first-org-admin">
      {!admins.length ? (
        <>
          <p className="text-sm text-slate-700">Nobody can sign in to this organization yet.</p>
          <Button variant="primary" size="sm" icon={MailPlus} onClick={() => setOpen(true)}>Invite the first Org Admin</Button>
        </>
      ) : invited.map((a) => (
        <div key={a.id} className="flex flex-wrap items-center gap-2 text-sm text-slate-700">
          <span className="min-w-0 break-words">{a.email} hasn&apos;t set a password yet.</span>
          <Button size="sm" loading={busy} onClick={() => resend(a)}>Resend the invite</Button>
        </div>
      ))}
      {said ? <p role="status" className={`rounded-lg px-3 py-2 text-sm ${said.ok ? "bg-emerald-50 text-emerald-950" : "bg-amber-50 text-amber-950"}`}>{said.text}</p> : null}
      {open ? <InviteForm organizationId={organizationId} orgName={orgName} onClose={() => setOpen(false)}
        onDone={(words) => { setOpen(false); setSaid(words); onChanged?.(); }} /> : null}
    </div>
  );
}
