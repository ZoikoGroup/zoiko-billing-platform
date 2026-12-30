import { useState } from "react";
import { MailPlus, UserMinus } from "lucide-react";

import { Button, Field, FORM_CONTROL_CLASS, FormGrid, FormModal } from "../../components/billing-ui";
import DecisionReasonDialog from "../../components/DecisionReasonDialog";
import EmailFieldError from "../../components/EmailFieldError";
import { deactivateOrgAdmin, inviteOrgAdmin, resendOrgAdminInvite } from "../../service/orgAdminInviteService";
import { formatRelativeTime } from "../../utils/billing-helpers";
import { checkEmail } from "../../utils/credential-rules";
import { personNameError } from "../../utils/text-validation";
import EmailInUse, { useEmailUse } from "./EmailInUse";

/* Items 278 and 332: only Zoiko adds an Org Admin, by email. The person sets their own password from the link; nobody at Zoiko sees or
 * chooses one. A new Org Admin can take over from a present one: once they have logged in, this card suggests deactivating the previous one. */

const sentWords = (email, sent) => (sent === false
  ? { ok: false, text: `${email} was added, but the email could not be delivered. Use Resend the invite to try again.` }
  : { ok: true, text: `Invite sent to ${email}. They set their own password from the link in the email.` });
const nameOf = (a) => a.name || [a.first_name, a.last_name].filter(Boolean).join(" ") || a.email;

export function InviteForm({ organizationId, orgName, current = [], onClose, onDone }) {
  const [form, setForm] = useState({ email: "", first_name: "", last_name: "" });
  const [over, setOver] = useState(() => (current.length === 1 ? [current[0].id] : []));
  const [checked, setChecked] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const [freed, setFreed] = useState(null);
  const inUse = useEmailUse(organizationId);
  const set = (k) => (e) => { const v = e.target.value; setForm((f) => ({ ...f, [k]: v })); if (k === "email") { inUse.clear(); setFreed(null); } };
  const emailProblem = checked ? checkEmail(form.email) : null;
  const first = personNameError("First name", form.first_name), last = personNameError("Last name", form.last_name);
  const submit = async () => {
    setChecked(true);
    if (!form.first_name.trim()) { setError("Enter the person's first name."); return; }
    if (checkEmail(form.email) || first || last) return;
    setBusy(true); setError(null);
    try {
      if (await inUse.check(form.email)) return;
      const user = await inviteOrgAdmin(organizationId, { ...form, email: form.email.trim(), handover_from: over });
      onDone(sentWords(user.email || form.email.trim(), user.invite_email_sent));
    } catch (e) { setError(e?.message || "The invite could not be created."); } finally { setBusy(false); }
  };
  return (
    <FormModal open onClose={onClose} onSubmit={submit} busy={busy} error={error} icon={MailPlus} title={current.length ? "Add Org Admin" : "Invite the first Org Admin"} submitLabel="Send the invite"
      description={`They get an email to join ${orgName} and set their own password. No card is needed.`}>
      <FormGrid>
        <Field label="First name" htmlFor="first-admin-first" required error={first}><input id="first-admin-first" autoComplete="off" className={FORM_CONTROL_CLASS} value={form.first_name} onChange={set("first_name")} /></Field>
        <Field label="Last name" htmlFor="first-admin-last" error={last}><input id="first-admin-last" autoComplete="off" className={FORM_CONTROL_CLASS} value={form.last_name} onChange={set("last_name")} /></Field>
        <div className="sm:col-span-2">
          <Field label="Email" htmlFor="first-admin-email" required>
            <input id="first-admin-email" type="email" autoComplete="off" className={FORM_CONTROL_CLASS} value={form.email} onChange={set("email")}
              onBlur={() => { setChecked(true); inUse.check(form.email); }} aria-invalid={emailProblem || inUse.use ? true : undefined} />
            <EmailFieldError id="first-admin-email-error" problem={emailProblem} onUse={(email) => { setForm((f) => ({ ...f, email })); inUse.check(email); }} />
          </Field>
          <EmailInUse key={inUse.use?.account?.id} use={inUse.use} organizationId={organizationId} onReleased={(email) => { inUse.clear(); setFreed(email); }} />
          {freed ? <p role="status" className="mt-2 rounded-lg bg-emerald-50 px-3 py-2 text-sm text-emerald-950">{freed} is free now. You can send the invite.</p> : null}
        </div>
        {current.length ? (
          <fieldset className="sm:col-span-2 space-y-2 text-sm text-slate-700">
            <legend className="font-medium">Is the new person taking over?</legend>
            {current.map((a) => (
              <label key={a.id} className="flex min-h-11 items-start gap-2 sm:min-h-0">
                <input type="checkbox" className="mt-1" checked={over.includes(a.id)} onChange={(e) => setOver((o) => (e.target.checked ? [...o, a.id] : o.filter((i) => i !== a.id)))} />
                <span className="min-w-0 break-words">Suggest deactivating {nameOf(a)} ({a.email}) once the new Org Admin has logged in. Nothing happens until you click it.</span>
              </label>
            ))}
          </fieldset>
        ) : null}
      </FormGrid>
    </FormModal>
  );
}

const state = (a) => {
  if (!a.is_active) return "Deactivated";
  if (!a.is_verified && !a.last_login_at) return `Invited, not accepted yet${a.invite_sent_at ? ` (sent ${formatRelativeTime(a.invite_sent_at)})` : ""}`;
  return a.last_login_at ? `Active, last login ${formatRelativeTime(a.last_login_at)}` : "Active, never logged in";
};

export default function OrgAdmins({ organizationId, orgName, administrators = [], handovers = [], onChanged }) {
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(null);
  const [said, setSaid] = useState(null);
  const [leaving, setLeaving] = useState(null);
  const admins = administrators.filter((a) => String(a.role || "").toLowerCase() === "org_admin");
  const active = admins.filter((a) => a.is_active);
  const current = active.filter((a) => a.is_verified || a.last_login_at);
  const resend = async (a) => {
    setBusy(a.id); setSaid(null);
    try { const r = await resendOrgAdminInvite(a.id); setSaid(sentWords(a.email, r.email_sent)); onChanged?.(); }
    catch (e) { setSaid({ ok: false, text: e?.message || "The invite could not be sent." }); } finally { setBusy(null); }
  };
  const deactivate = async (reason) => {
    const who = leaving.previous;
    setLeaving(null); setBusy(who.id); setSaid(null);
    try { await deactivateOrgAdmin(who.id, reason); setSaid({ ok: true, text: `${nameOf(who)} can no longer log in. Their account and history are kept.` }); onChanged?.(); }
    catch (e) { setSaid({ ok: false, text: e?.message || "The account could not be deactivated." }); } finally { setBusy(null); }
  };
  return (
    <div className="space-y-3" data-testid="org-admins">
      {handovers.map((h) => (
        <div key={h.previous.id} data-testid="org-admin-handover" className="rounded-xl border border-blue-200 bg-blue-50 p-3 text-sm text-blue-950">
          <p className="font-semibold">Suggested next step</p>
          <p className="mt-1 break-words">{nameOf(h.new)} has logged in and takes over from {nameOf(h.previous)}.</p>
          <Button className="mt-2 h-auto! whitespace-normal! text-left" size="sm" loading={busy === h.previous.id} onClick={() => setLeaving(h)}>
            <UserMinus size={16} className="shrink-0" aria-hidden="true" /> <span className="wrap-anywhere">Deactivate previous Org Admin ({nameOf(h.previous)}, {h.previous.email})</span>
          </Button>
        </div>
      ))}
      {!active.length ? <p className="text-sm text-slate-700">Nobody can sign in to this organization yet.</p> : null}
      {admins.length ? (
        <ul className="space-y-2">
          {admins.map((a) => (
            <li key={a.id} className="rounded-2xl border border-slate-100 bg-slate-50/60 px-3 py-2">
              <p className="break-words text-sm font-semibold text-slate-700">{nameOf(a)}</p>
              <p className="wrap-anywhere text-xs text-slate-600">{a.email}</p>
              <p className="text-xs text-slate-600">{state(a)}</p>
              {a.is_active && !a.is_verified ? <Button className="mt-1" size="sm" loading={busy === a.id} onClick={() => resend(a)}>Resend the invite</Button> : null}
            </li>
          ))}
        </ul>
      ) : null}
      <Button variant={active.length ? "secondary" : "primary"} size="sm" icon={MailPlus} onClick={() => { setSaid(null); setOpen(true); }}>{active.length ? "Add Org Admin" : "Invite the first Org Admin"}</Button>
      {said ? <p role="status" className={`rounded-lg px-3 py-2 text-sm ${said.ok ? "bg-emerald-50 text-emerald-950" : "bg-amber-50 text-amber-950"}`}>{said.text}</p> : null}
      {open ? <InviteForm organizationId={organizationId} orgName={orgName} current={current} onClose={() => setOpen(false)}
        onDone={(words) => { setOpen(false); setSaid(words); onChanged?.(); }} /> : null}
      {leaving ? <DecisionReasonDialog title="Deactivate previous Org Admin" tone="danger" confirmLabel="Deactivate"
        message={`${nameOf(leaving.previous)} (${leaving.previous.email}) can't log in to ${orgName} any more. The account is kept, with its history, and can be reactivated.`}
        help={{ staff: true, action: "deactivate", type: "org_admin", ids: [leaving.previous.id] }} onConfirm={deactivate} onClose={() => setLeaving(null)} /> : null}
    </div>
  );
}
