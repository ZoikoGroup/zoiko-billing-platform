import React, { useCallback, useEffect, useState } from "react";
import { Navigate } from "react-router-dom";

import { getStoredUser } from "../../api/client";
import { PageHeader, Button } from "../../components/billing-ui";
import { useMfaSettings } from "../../service/mfaSettings";
import { ErrorState, Spinner } from "../../components/billing-shared";
import { PLATFORM_ROLE_LABELS, platformRolesOf } from "../../config/roles";
import { listPlatformUsers } from "../../service/platformRoleService";
import {
  approveStaffInvite, copyStaffInviteLink, createStaffSetupLink, getStaffInviteConfig, listStaffInvites, rejectStaffInvite, requestStaffInvite, resendStaffInvite,
  setStaffActive, withdrawStaffInvite,
} from "../../service/staffInviteService";
import { useStepUp } from "../tax-control-center/shared";
import ApprovalReadinessPanel from "./ApprovalReadinessPanel";
import OwnerSelfApprovalDialog from "./OwnerSelfApprovalDialog";
import SetupLinkDialog from "./SetupLinkDialog";

/* Zoiko staff (22 Dec 2026): invite a colleague as a Super Admin (maker-checker) and deactivate staff accounts.
 * A Platform Administrator asks; a DIFFERENT Platform Administrator approves with an authenticator code; only then is the
 * account created and the email sent. The new person must set up MFA on first sign-in before any page works. */
const errText = (err, fallback) => err?.detail || err?.message || fallback;
// The server refuses an invite for an email that already has a Zoiko STAFF account (a customer account with that email is fine).
export const STAFF_EMAIL_TAKEN = "This email already belongs to a Zoiko staff account.";
const STATUS_LABEL = { pending: "Waiting for approval", approved: "Approved", rejected: "Rejected", withdrawn: "Withdrawn", expired: "Expired" };

export default function PlatformStaffPage() {
  const { staffRequired } = useMfaSettings();      // SUPER_ADMIN_MFA_REQUIRED: the header words follow the server setting
  const me = getStoredUser();
  const allowed = platformRolesOf(me).includes("platform_administrator");
  const stepUp = useStepUp();
  const [config, setConfig] = useState(null);
  const [invites, setInvites] = useState([]);
  const [staff, setStaff] = useState([]);
  const [error, setError] = useState(null);
  const [notice, setNotice] = useState(null);
  const [loading, setLoading] = useState(true);
  const [form, setForm] = useState({ first_name: "", last_name: "", email: "", roles: [], reason: "" });
  const [busy, setBusy] = useState(false);
  const [emailError, setEmailError] = useState(null);                  // shown under the email field, the form stays as typed
  const [ownerFor, setOwnerFor] = useState(null);                      // the invitation the owner is approving themselves
  const [linkDialog, setLinkDialog] = useState(null);                  // { link, email, kind, emailed }: shown once, cleared on close

  const load = useCallback(async () => {
    setLoading(true); setError(null);
    try {
      const [cfg, inv, users] = await Promise.all([getStaffInviteConfig(), listStaffInvites(), listPlatformUsers()]);
      setConfig(cfg); setInvites(inv?.invites || []);
      setStaff((users?.users || []).filter((u) => u.role === "super_admin"));
    } catch (err) {
      setError(errText(err, "Could not load Zoiko staff."));
    } finally {
      setLoading(false);
    }
  }, []);
  useEffect(() => { if (allowed) load(); }, [allowed, load]);

  if (!me) return <Navigate to="/login" replace />;
  if (!allowed) return <p role="alert" className="text-sm text-slate-600">Only a Platform Administrator can invite or deactivate Zoiko staff.</p>;

  const conflictsFor = (roles) => (config?.conflicts || []).filter((c) => c.roles.every((r) => roles.includes(r)));
  const conflicts = conflictsFor(form.roles);
  const toggle = (role) => setForm((f) => ({ ...f, roles: f.roles.includes(role) ? f.roles.filter((r) => r !== role) : [...f.roles, role] }));
  const run = async (fn, okText) => {
    setBusy(true); setError(null); setNotice(null);
    try { await fn(); if (okText) setNotice(okText); await load(); } catch (err) { setError(errText(err, "That did not work.")); } finally { setBusy(false); }
  };

  const submit = async (e) => {
    e.preventDefault();
    setEmailError(null);
    setBusy(true); setError(null); setNotice(null);
    try {
      await requestStaffInvite({ ...form, email: form.email.trim(), reason: form.reason.trim() });
      setForm({ first_name: "", last_name: "", email: "", roles: [], reason: "" });
      setNotice("Invitation requested. Another Platform Administrator must approve it before the email is sent.");
      await load();
    } catch (err) {
      if (err?.code === "STAFF_EMAIL_EXISTS") setEmailError(STAFF_EMAIL_TAKEN);      // inline, no full-page error, nothing typed is lost
      else setError(errText(err, "That did not work."));
    } finally { setBusy(false); }
  };
  const approve = (inv) => run(async () => {
    const out = await stepUp.run((factor) => approveStaffInvite(inv.id, { ...factor }));
    if (out) setNotice(out.email_sent ? "Approved. The invitation email was sent." : "Approved, but the email could not be sent. Use Resend.");
  });
  const approveAsOwner = (inv, reason) => { setOwnerFor(null); run(async () => {
    const out = await stepUp.run((factor) => approveStaffInvite(inv.id, { ...factor, owner_self_approve: true, reason }));
    if (out) setNotice(out.email_sent ? "Approved (owner self-approval). The invitation email was sent." : "Approved (owner self-approval), but the email could not be sent. Use Resend.");
  }); };
  const reject = (inv) => {
    const reason = window.prompt("Why are you rejecting this invitation? (required)");
    if (reason && reason.trim().length >= 5) run(() => rejectStaffInvite(inv.id, reason.trim()), "Invitation rejected.");
  };
  const showLink = async (make, kind, email) => {
    setBusy(true); setError(null); setNotice(null);
    try {
      const out = await make();
      setLinkDialog({ link: out.link, email: out.email || email, kind, emailed: out.email_sent });
    } catch (err) { setError(errText(err, "Could not create the link.")); } finally { setBusy(false); }
  };
  const deactivate = (u) => {
    const reason = window.prompt(`Why are you deactivating ${u.email}? (required)`);
    if (reason && reason.trim()) run(() => setStaffActive(u.id, false, reason.trim()), "Account deactivated.");
  };

  return (
    <div className="space-y-6">
      <PageHeader title="Zoiko staff"
        description={staffRequired
          ? "Invite a colleague as a Super Admin. A second Platform Administrator approves it with MFA before any email is sent. The new person must set up MFA on first sign-in."
          : "Invite a colleague as a Super Admin. A second Platform Administrator approves it before any email is sent."} />
      <ApprovalReadinessPanel />
      {error ? <ErrorState message={String(error)} onRetry={load} /> : null}
      {notice ? <p role="status" className="rounded-lg bg-emerald-50 px-3 py-2 text-sm text-emerald-800">{notice}</p> : null}
      {loading ? <Spinner /> : (
        <>
          <section aria-label="Invite Zoiko staff" className="rounded-xl border border-slate-200 bg-white p-4">
            <h2 className="text-sm font-bold text-slate-900">Invite Zoiko staff</h2>
            <p className="text-xs text-slate-600">Company email only: {(config?.allowed_domains || []).map((d) => `@${d}`).join(", ") || "no domain configured"}.</p>
            <form className="mt-3 grid gap-3 md:grid-cols-2" onSubmit={submit}>
              <label className="text-xs text-slate-700">First name
                <input className="mt-1 w-full rounded border border-slate-300 px-2 py-1 text-sm" value={form.first_name} onChange={(e) => setForm({ ...form, first_name: e.target.value })} required /></label>
              <label className="text-xs text-slate-700">Last name
                <input className="mt-1 w-full rounded border border-slate-300 px-2 py-1 text-sm" value={form.last_name} onChange={(e) => setForm({ ...form, last_name: e.target.value })} required /></label>
              <label className="text-xs text-slate-700 md:col-span-2">Company email
                <input type="email" id="staff-invite-email" className={`mt-1 w-full rounded border px-2 py-1 text-sm ${emailError ? "border-red-600" : "border-slate-300"}`} value={form.email}
                  aria-invalid={emailError ? true : undefined} aria-describedby={emailError ? "staff-invite-email-error" : undefined}
                  onChange={(e) => { setForm({ ...form, email: e.target.value }); setEmailError(null); }} required />
                {emailError ? <span id="staff-invite-email-error" role="alert" className="mt-1 block text-xs font-medium text-red-700">{emailError}</span> : null}</label>
              <fieldset className="md:col-span-2">
                <legend className="text-xs text-slate-700">Platform roles to grant</legend>
                <div className="mt-1 flex flex-wrap gap-3">
                  {(config?.roles || []).map((r) => (
                    <label key={r} className="flex items-center gap-1 text-sm text-slate-800">
                      <input type="checkbox" checked={form.roles.includes(r)} onChange={() => toggle(r)} /> {PLATFORM_ROLE_LABELS[r] || r}
                    </label>
                  ))}
                </div>
                {conflicts.map((c) => <p key={c.roles.join("+")} role="alert" className="mt-1 text-xs text-red-700">{c.reason}</p>)}
              </fieldset>
              <label className="text-xs text-slate-700 md:col-span-2">Reason (kept in the audit log)
                <input className="mt-1 w-full rounded border border-slate-300 px-2 py-1 text-sm" value={form.reason} onChange={(e) => setForm({ ...form, reason: e.target.value })} required minLength={5} /></label>
              <div className="md:col-span-2">
                <Button type="submit" disabled={busy || conflicts.length > 0 || form.roles.length === 0 || form.reason.trim().length < 5}>Request invitation</Button>
              </div>
            </form>
          </section>

          <section aria-label="Invitations" className="overflow-x-auto rounded-xl border border-slate-200 bg-white">
            <h2 className="p-3 text-sm font-bold text-slate-900">Invitations</h2>
            <table className="min-w-full text-sm">
              <thead className="text-left text-xs uppercase text-slate-500"><tr><th className="p-3">Person</th><th className="p-3">Roles</th><th className="p-3">Status</th><th className="p-3"><span className="sr-only">Actions</span></th></tr></thead>
              <tbody>
                {invites.length === 0 ? <tr><td colSpan={4} className="p-4 text-slate-500">No invitations yet.</td></tr> : invites.map((i) => (
                  <tr key={i.id} className="border-t border-slate-100">
                    <td className="p-3">{i.first_name} {i.last_name}<br /><span className="text-xs text-slate-500">{i.email}</span></td>
                    <td className="p-3">{i.roles.map((r) => PLATFORM_ROLE_LABELS[r] || r).join(", ")}</td>
                    <td className="p-3">{i.owner_self_approved ? "Owner self-approved (sole admin)" : (STATUS_LABEL[i.status] || i.status)}</td>
                    <td className="space-x-2 p-3">
                      {i.status === "pending" && i.requested_by !== me.id && (
                        <>
                          <Button size="sm" disabled={busy} onClick={() => approve(i)}>Approve with MFA</Button>
                          <Button size="sm" variant="secondary" disabled={busy} onClick={() => reject(i)}>Reject</Button>
                        </>
                      )}
                      {i.status === "pending" && i.requested_by === me.id && (
                        <>
                          {config?.owner_bootstrap_available
                            ? <Button size="sm" disabled={busy} onClick={() => setOwnerFor(i)}>Approve it myself</Button>
                            : <span className="text-xs text-slate-500">Another administrator must approve.</span>}
                          <Button size="sm" variant="secondary" disabled={busy} onClick={() => run(() => withdrawStaffInvite(i.id), "Invitation withdrawn.")}>Withdraw</Button>
                        </>
                      )}
                      {i.status === "approved" && (
                        <>
                          <Button size="sm" variant="secondary" disabled={busy} onClick={() => run(() => resendStaffInvite(i.id), "Invitation resent.")}>Resend</Button>
                          {i.user_id ? <Button size="sm" variant="secondary" disabled={busy} aria-label={`Copy invite link for ${i.email}`}
                            onClick={() => showLink(() => copyStaffInviteLink(i.id), "invite", i.email)}>Copy invite link</Button> : null}
                        </>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </section>

          <section aria-label="Zoiko staff accounts" className="overflow-x-auto rounded-xl border border-slate-200 bg-white">
            <h2 className="p-3 text-sm font-bold text-slate-900">Staff accounts</h2>
            <table className="min-w-full text-sm">
              <thead className="text-left text-xs uppercase text-slate-500"><tr><th className="p-3">Account</th><th className="p-3">Status</th><th className="p-3"><span className="sr-only">Actions</span></th></tr></thead>
              <tbody>
                {staff.map((u) => (
                  <tr key={u.id} className="border-t border-slate-100">
                    <td className="p-3">{u.email}</td>
                    <td className="p-3">{u.is_active === false ? "Deactivated" : u.is_verified === false ? "Invited (MFA not set up yet)" : "Active"}</td>
                    <td className="space-x-2 p-3">
                      {u.is_active !== false && u.id !== me.id && (
                        <Button size="sm" variant="secondary" disabled={busy} aria-label={`Copy password setup link for ${u.email}`}
                          onClick={() => showLink(() => createStaffSetupLink(u.id), "setup", u.email)}>Copy password setup link</Button>
                      )}
                      {u.is_active !== false && u.id !== me.id && (
                        <Button size="sm" variant="secondary" disabled={busy} aria-label={`Deactivate ${u.email}`} onClick={() => deactivate(u)}>Deactivate</Button>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </section>
        </>
      )}
      <OwnerSelfApprovalDialog open={Boolean(ownerFor)} busy={busy} what={ownerFor ? `Invitation for ${ownerFor.email}` : ""}
        onCancel={() => setOwnerFor(null)} onConfirm={(reason) => approveAsOwner(ownerFor, reason)} />
      <SetupLinkDialog data={linkDialog} onClose={() => setLinkDialog(null)} />
      {stepUp.modal}
    </div>
  );
}
