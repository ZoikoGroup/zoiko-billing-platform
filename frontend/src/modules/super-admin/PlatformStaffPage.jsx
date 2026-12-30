import React, { useCallback, useEffect, useState } from "react";
import { Navigate, useNavigate } from "react-router-dom";
import { Ban, KeyRound, Link2, PencilLine, ShieldCheck, UserPlus, Users } from "lucide-react";

import { getStoredUser } from "../../api/client";
import { Button, HubTabs, OverflowMenu, PageHeader } from "../../components/billing-ui";
import { EmptyState, Skeleton, StatusPill } from "../../components/saas-ui";
import { ErrorState } from "../../components/billing-shared";
import useMediaQuery from "../../hooks/useMediaQuery";
import { useMfaSettings } from "../../service/mfaSettings";
import RoleAccessNotice from "../../components/RoleAccessNotice";
import { PLATFORM_ROLE_MANAGERS, platformRolesOf } from "../../config/roles";
import { listPlatformUsers, listRoleChanges } from "../../service/platformRoleService";
import {
  approveStaffInvite, copyStaffInviteLink, createStaffSetupLink, getStaffInviteConfig, listStaffInvites, rejectStaffInvite, requestStaffInvite, resendStaffInvite,
  setStaffActive, setStaffDisplayName, withdrawStaffInvite,
} from "../../service/staffInviteService";
import { useStepUp } from "../tax-control-center/shared";
import ApprovalReadinessPanel from "./ApprovalReadinessPanel";
import OwnerSelfApprovalDialog from "./OwnerSelfApprovalDialog";
import RoleChangeReviewDialog from "./RoleChangeReviewDialog";
import { changeSummary } from "./roleChangeText";
import SetupLinkDialog from "./SetupLinkDialog";
import StaffDisplayNameDialog from "./StaffDisplayNameDialog";
import StaffInvitePanel from "./StaffInvitePanel";
import StaffReasonDialog from "./StaffReasonDialog";
import StaffRoleChips from "./StaffRoleChips";
import {
  DEACTIVATE_MIN_REASON, INVITE_STATUS_LABEL, REJECT_MIN_REASON, accountStatus, adminShortfallWarning, exactTime, initialsOf, inviteTab,
  lastSignIn, passwordLinkLabel, staffIdentity,
} from "./staffPageText";

/* Zoiko staff (22 Dec 2026; redesigned 24 Dec 2026 as a team page). Staff accounts first, then invitations by state.
 * A Platform Administrator asks; a DIFFERENT Platform Administrator approves (MFA when SUPER_ADMIN_MFA_REQUIRED is on); only then is
 * the account created and the email sent. Every rule is the server's: this page explains and offers only what it would allow. */
const errText = (err, fallback) => err?.detail || err?.message || fallback;
// The server refuses an invite for an email that already has a Zoiko STAFF account (a customer account with that email is fine).
export const STAFF_EMAIL_TAKEN = "This email already belongs to a Zoiko staff account.";
export const SUBTITLE = "People who can manage the Zoiko Billing platform.";
const EMPTY_FORM = { first_name: "", last_name: "", email: "", roles: [], reason: "" };
const holds = (u) => (Array.isArray(u.platform_roles) && u.platform_roles.length ? u.platform_roles : u.platform_role ? [u.platform_role] : []);

function Person({ user, isMe }) {
  const { main, sub } = staffIdentity(user);        // the email leads when the name is generic ("Platform Admin")
  return (
    <div className="flex min-w-0 items-center gap-3">
      <span aria-hidden="true" className="flex h-9 w-9 shrink-0 items-center justify-center rounded-full bg-blue-100 text-sm font-semibold text-blue-800">{initialsOf(user)}</span>
      <div className="min-w-0">
        <p className="flex flex-wrap items-center gap-1.5 text-sm font-medium text-slate-900">
          <span className="min-w-0 wrap-anywhere">{main}</span>
          {isMe ? <span className="rounded-full bg-blue-50 px-2 py-0.5 text-xs font-semibold text-blue-800 ring-1 ring-inset ring-blue-200">You</span> : null}
        </p>
        {sub ? <p className="wrap-anywhere text-xs text-slate-600">{sub}</p> : null}
      </div>
    </div>
  );
}

function menuFor(user, { me, busy, pending, onSetupLink, onEditRoles, onDeactivate, onReview, onRename }) {
  const isMe = user.id === me.id;
  const active = accountStatus(user).key !== "deactivated";
  const link = active && !isMe ? passwordLinkLabel(user) : null;
  return [
    ...(pending ? [{ key: "review", label: "Review pending change", icon: ShieldCheck, onClick: () => onReview(pending) }] : []),
    ...(link ? [{ key: "link", label: link, icon: Link2, onClick: () => onSetupLink(user), disabled: busy }] : []),
    { key: "roles", label: "Edit roles", icon: KeyRound, onClick: () => onEditRoles(user) },
    { key: "name", label: "Set display name", icon: PencilLine, onClick: () => onRename(user), disabled: busy },
    ...(active && !isMe ? [{ key: "off", label: "Deactivate", icon: Ban, danger: true, onClick: () => onDeactivate(user), disabled: busy }] : []),
  ];
}

function StatusCell({ user, pending }) {
  const status = accountStatus(user);
  return (
    <span className="flex flex-col items-start gap-1">
      <StatusPill tone={status.tone}>{status.label}</StatusPill>
      {pending ? <StatusPill tone="amber" title={changeSummary(pending)} data-testid="staff-pending-approval">Pending approval</StatusPill> : null}
    </span>
  );
}

function StaffRow({ user, ...props }) {
  const pending = props.pendingFor ? props.pendingFor(user.id) : null;
  return (
    <tr className="border-t border-slate-100 align-top" data-staff-row={user.id}>
      <td className="px-4 py-3"><Person user={user} isMe={user.id === props.me.id} /></td>
      <td className="px-4 py-3"><StaffRoleChips roles={holds(user)} who={user.email} /></td>
      <td className="px-4 py-3"><StatusCell user={user} pending={pending} /></td>
      <td className="px-4 py-3 text-sm text-slate-700" title={exactTime(user.last_login_at)}>{lastSignIn(user.last_login_at)}</td>
      <td className="px-2 py-3 text-right">
        <OverflowMenu label={`Actions for ${user.email}`} items={menuFor(user, { ...props, pending })} className="inline-block" />
      </td>
    </tr>
  );
}

/** Under 1024px: a card per person, with the status and last sign-in in plain sight (item 52). */
function StaffCard({ user, ...props }) {
  const pending = props.pendingFor ? props.pendingFor(user.id) : null;
  return (
    <li className="space-y-3 border-t border-slate-100 px-4 py-3" data-staff-row={user.id}>
      <div className="flex items-start justify-between gap-2">
        <Person user={user} isMe={user.id === props.me.id} />
        <OverflowMenu label={`Actions for ${user.email}`} items={menuFor(user, { ...props, pending })} className="shrink-0" />
      </div>
      <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
        <StatusCell user={user} pending={pending} />
        <p className="text-xs text-slate-600" title={exactTime(user.last_login_at)}>Last sign-in: {lastSignIn(user.last_login_at)}</p>
      </div>
      <StaffRoleChips roles={holds(user)} who={user.email} />
    </li>
  );
}

function StaffTable({ rows, caption, ...rowProps }) {
  const narrow = useMediaQuery("(max-width: 1023.98px)");
  if (narrow) return <ul aria-label={caption} data-testid="staff-cards">{rows.map((u) => <StaffCard key={u.id} user={u} {...rowProps} />)}</ul>;
  return (
    <table className="w-full table-fixed text-sm" data-testid="staff-table">
      <caption className="sr-only">{caption}</caption>
      <colgroup><col className="w-[32%]" /><col /><col className="w-36" /><col className="w-32" /><col className="w-16" /></colgroup>
      <thead className="bg-slate-50 text-left text-xs font-semibold uppercase tracking-wide text-slate-600">
        <tr>
          <th scope="col" className="px-4 py-2">Person</th>
          <th scope="col" className="px-4 py-2">Roles</th>
          <th scope="col" className="px-4 py-2">Status</th>
          <th scope="col" className="px-4 py-2">Last sign-in</th>
          <th scope="col" className="px-2 py-2"><span className="sr-only">Actions</span></th>
        </tr>
      </thead>
      <tbody>{rows.map((u) => <StaffRow key={u.id} user={u} {...rowProps} />)}</tbody>
    </table>
  );
}

function InviteRow({ invite, me, config, busy, onApprove, onReject, onWithdraw, onOwnerApprove, onResend, onCopyLink }) {
  const mine = invite.requested_by === me.id;
  const label = invite.owner_self_approved ? "Owner self-approved (sole admin)" : (INVITE_STATUS_LABEL[invite.status] || invite.status);
  const tone = invite.status === "approved" ? "green" : invite.status === "pending" ? "amber" : "neutral";
  return (
    <li className="flex flex-col gap-3 border-t border-slate-100 px-4 py-3 first:border-t-0 md:flex-row md:items-center md:justify-between" data-invite-row={invite.id}>
      <div className="min-w-0 space-y-1">
        <p className="text-sm font-medium text-slate-900">{invite.first_name} {invite.last_name} <StatusPill tone={tone} className="ml-1 align-middle">{label}</StatusPill></p>
        <p className="break-all text-xs text-slate-600">{invite.email}</p>
        <StaffRoleChips roles={invite.roles || []} who={invite.email} />
        {invite.status === "pending" && mine && !config?.owner_bootstrap_available
          ? <p className="text-xs text-slate-600">Another administrator must approve.</p> : null}
      </div>
      <div className="flex flex-wrap gap-2">
        {invite.status === "pending" && !mine && (
          <>
            <Button size="sm" variant="primary" className="min-h-11" disabled={busy} onClick={() => onApprove(invite)} aria-label={`Approve invitation for ${invite.email}`}>Approve with MFA</Button>
            <Button size="sm" className="min-h-11" disabled={busy} onClick={() => onReject(invite)} aria-label={`Reject invitation for ${invite.email}`}>Reject</Button>
          </>
        )}
        {invite.status === "pending" && mine && (
          <>
            {config?.owner_bootstrap_available ? <Button size="sm" className="min-h-11" disabled={busy} onClick={() => onOwnerApprove(invite)}>Approve it myself</Button> : null}
            <Button size="sm" className="min-h-11" disabled={busy} onClick={() => onWithdraw(invite)} aria-label={`Withdraw invitation for ${invite.email}`}>Withdraw</Button>
          </>
        )}
        {invite.status === "approved" && (
          <>
            {invite.user_id ? (
              <Button size="sm" variant="primary" className="min-h-11" disabled={busy} aria-label={`Copy invite link for ${invite.email}`}
                      onClick={() => onCopyLink(invite)}>Copy invite link</Button>
            ) : null}
            <Button size="sm" className="min-h-11" disabled={busy} onClick={() => onResend(invite)} aria-label={`Resend invitation to ${invite.email}`}>Resend</Button>
          </>
        )}
      </div>
    </li>
  );
}

function LoadingRows() {
  return (
    <div role="status" aria-label="Loading Zoiko staff" className="space-y-3 p-4">
      {[0, 1, 2].map((i) => <div key={i} className="flex items-center gap-3"><Skeleton className="h-9 w-9 rounded-full" /><Skeleton className="h-4 w-1/2" /></div>)}
    </div>
  );
}

export default function PlatformStaffPage() {
  const { staffRequired } = useMfaSettings();      // SUPER_ADMIN_MFA_REQUIRED: the approval words follow the server setting
  const me = getStoredUser();
  const navigate = useNavigate();
  const allowed = platformRolesOf(me).includes("platform_administrator");
  const stepUp = useStepUp("Approving Zoiko staff access needs a fresh authenticator code.");
  const [config, setConfig] = useState(null);
  const [invites, setInvites] = useState([]);
  const [staff, setStaff] = useState([]);
  const [error, setError] = useState(null);
  const [notice, setNotice] = useState(null);
  const [loading, setLoading] = useState(true);
  const [refreshKey, setRefreshKey] = useState(0);                     // re-asks "who can approve" after every change
  const [form, setForm] = useState(EMPTY_FORM);
  const [panelOpen, setPanelOpen] = useState(false);
  const [panelError, setPanelError] = useState(null);
  const [busy, setBusy] = useState(false);
  const [emailError, setEmailError] = useState(null);                  // shown under the email field, the form stays as typed
  const [ownerFor, setOwnerFor] = useState(null);                      // the invitation the owner is approving themselves
  const [linkDialog, setLinkDialog] = useState(null);                  // { link, email, kind, emailed }: shown once, cleared on close
  const [tab, setTab] = useState("pending");
  const [deactivating, setDeactivating] = useState(null);
  const [renaming, setRenaming] = useState(null);
  const [rejecting, setRejecting] = useState(null);
  const [dialogError, setDialogError] = useState(null);
  const [changes, setChanges] = useState([]);                          // held platform-role grants (24 Dec 2026)
  const [reviewing, setReviewing] = useState(null);

  const load = useCallback(async () => {
    setLoading(true); setError(null);
    try {
      const [cfg, inv, users, held] = await Promise.all([getStaffInviteConfig(), listStaffInvites(), listPlatformUsers(),
        Promise.resolve().then(() => listRoleChanges()).catch(() => null)]);
      setConfig(cfg); setInvites(inv?.invites || []);
      if (held) setChanges(held.changes || []);
      setStaff((users?.users || []).filter((u) => u.role === "super_admin"));
    } catch (err) {
      setError(errText(err, "Could not load Zoiko staff."));
    } finally {
      setLoading(false);
      setRefreshKey((k) => k + 1);
    }
  }, []);
  useEffect(() => { if (allowed) load(); }, [allowed, load]);

  if (!me) return <Navigate to="/login" replace />;
  if (!allowed) return <RoleAccessNotice title="Zoiko staff" roles={PLATFORM_ROLE_MANAGERS} />;

  const run = async (fn, okText) => {
    setBusy(true); setError(null); setNotice(null);
    try { await fn(); if (okText) setNotice(okText); await load(); } catch (err) { setError(errText(err, "That did not work.")); } finally { setBusy(false); }
  };
  // For the reason dialogs: a refusal stays in the dialog (with the reason as typed), success closes it.
  const runInDialog = async (fn, okText, close) => {
    setBusy(true); setDialogError(null); setError(null); setNotice(null);
    try { await fn(); close(); setNotice(okText); await load(); } catch (err) { setDialogError(errText(err, "That did not work.")); } finally { setBusy(false); }
  };

  const submitInvite = async () => {
    setEmailError(null); setPanelError(null);
    setBusy(true); setError(null); setNotice(null);
    try {
      await requestStaffInvite({ ...form, email: form.email.trim(), reason: form.reason.trim() });
      setForm(EMPTY_FORM);
      setPanelOpen(false);
      setTab("pending");
      setNotice("Invitation requested. Another Platform Administrator must approve it before the email is sent.");
      await load();
    } catch (err) {
      if (err?.code === "STAFF_EMAIL_EXISTS") setEmailError(STAFF_EMAIL_TAKEN);      // inline, nothing typed is lost
      else setPanelError(errText(err, "That did not work."));
    } finally { setBusy(false); }
  };
  const approve = (inv) => run(async () => {
    const out = await stepUp.run((factor) => approveStaffInvite(inv.id, { ...factor }));
    if (out) setNotice(out.email_sent ? "Approved. The invitation email was sent." : "Approved, but the email could not be sent. Use Copy invite link or Resend.");
  });
  const approveAsOwner = (inv, reason) => { setOwnerFor(null); run(async () => {
    const out = await stepUp.run((factor) => approveStaffInvite(inv.id, { ...factor, owner_self_approve: true, reason }));
    if (out) setNotice(out.email_sent ? "Approved (owner self-approval). The invitation email was sent." : "Approved (owner self-approval), but the email could not be sent. Use Resend.");
  }); };
  const showLink = async (make, kind, email) => {
    setBusy(true); setError(null); setNotice(null);
    try {
      const out = await make();
      setLinkDialog({ link: out.link, email: out.email || email, kind, emailed: out.email_sent });
    } catch (err) { setError(errText(err, "Could not create the link.")); } finally { setBusy(false); }
  };

  // You first, then by name: the row you most often look for is your own.
  const sorted = [...staff].sort((x, y) => (y.id === me.id) - (x.id === me.id) || staffIdentity(x).main.localeCompare(staffIdentity(y).main));
  const activeStaff = sorted.filter((u) => accountStatus(u).key !== "deactivated");
  const deactivated = sorted.filter((u) => accountStatus(u).key === "deactivated");
  const byTab = { pending: [], approved: [], closed: [] };
  invites.forEach((i) => byTab[inviteTab(i)].push(i));
  const rowProps = {
    me, busy,
    pendingFor: (id) => changes.find((c) => c.target_user_id === id) || null,
    onReview: (c) => setReviewing(c),
    onSetupLink: (u) => showLink(() => createStaffSetupLink(u.id), "setup", u.email),
    onEditRoles: (u) => navigate(`/super-admin/platform-roles?user=${u.id}`),
    onRename: (u) => { setDialogError(null); setRenaming(u); },
    onDeactivate: (u) => { setDialogError(null); setDeactivating(u); },
  };
  const inviteProps = {
    me, config, busy,
    onApprove: approve,
    onReject: (i) => { setDialogError(null); setRejecting(i); },
    onWithdraw: (i) => run(() => withdrawStaffInvite(i.id), "Invitation withdrawn."),
    onOwnerApprove: (i) => setOwnerFor(i),
    onResend: (i) => run(() => resendStaffInvite(i.id), "Invitation resent."),
    onCopyLink: (i) => showLink(() => copyStaffInviteLink(i.id), "invite", i.email),
  };
  const TAB_EMPTY = {
    pending: "No invitations are waiting for approval.",
    approved: "No approved invitations. Approved ones appear here until the person accepts.",
    closed: "No withdrawn, rejected or expired invitations.",
  };

  return (
    <div className="space-y-6">
      <PageHeader title="Zoiko staff" description={SUBTITLE}
        primaryAction={(
          <Button variant="primary" icon={UserPlus} className="min-h-11" onClick={() => { setPanelError(null); setEmailError(null); setPanelOpen(true); }}>Invite staff</Button>
        )} />
      <ApprovalReadinessPanel compact invites={invites} refreshKey={refreshKey} />
      {error ? <ErrorState message={String(error)} onRetry={load} /> : null}
      {notice ? <p role="status" className="rounded-lg bg-emerald-50 px-3 py-2 text-sm text-emerald-800">{notice}</p> : null}

      <section aria-labelledby="staff-accounts-title" className="overflow-hidden rounded-xl border border-slate-200 bg-white">
        <div className="flex items-center justify-between gap-3 px-4 py-3">
          <h2 id="staff-accounts-title" className="text-base font-semibold text-slate-900">Staff accounts</h2>
          {!loading ? <span className="text-xs text-slate-600">{activeStaff.length} active</span> : null}
        </div>
        {loading ? <LoadingRows /> : activeStaff.length === 0 ? (
          <EmptyState icon={Users} title="No staff accounts yet" action={<Button variant="primary" className="mt-2 min-h-11" onClick={() => setPanelOpen(true)}>Invite staff</Button>}>
            Invite a colleague. Another Platform Administrator approves before the email is sent.
          </EmptyState>
        ) : (
          <StaffTable rows={activeStaff} caption="Zoiko staff accounts" {...rowProps} />
        )}
        {!loading && deactivated.length ? (
          <details className="border-t border-slate-200" data-testid="deactivated-staff">
            <summary className="flex min-h-11 cursor-pointer items-center px-4 text-sm font-medium text-slate-700 hover:bg-slate-50">Deactivated ({deactivated.length})</summary>
            <StaffTable rows={deactivated} caption="Deactivated Zoiko staff accounts" {...rowProps} />
          </details>
        ) : null}
      </section>

      <section aria-labelledby="staff-invites-title" className="rounded-xl border border-slate-200 bg-white">
        <div className="flex flex-wrap items-center justify-between gap-3 px-4 pt-3">
          <h2 id="staff-invites-title" className="text-base font-semibold text-slate-900">Invitations</h2>
          <HubTabs className="mt-0" label="Invitations by status" active={tab} onChange={setTab}
            tabs={[
              { key: "pending", label: `Pending (${byTab.pending.length})` },
              { key: "approved", label: `Approved (${byTab.approved.length})` },
              { key: "closed", label: `Closed (${byTab.closed.length})` },
            ]} />
        </div>
        <div role="tabpanel" aria-label={`${tab[0].toUpperCase()}${tab.slice(1)} invitations`} className="mt-3 border-t border-slate-100">
          {loading ? <LoadingRows /> : byTab[tab].length === 0 ? (
            <EmptyState icon={ShieldCheck} title={TAB_EMPTY[tab]} />
          ) : tab === "closed" ? (
            <details data-testid="closed-invites">
              <summary className="flex min-h-11 cursor-pointer items-center px-4 text-sm font-medium text-slate-700 hover:bg-slate-50">
                Show {byTab.closed.length} withdrawn, rejected or expired invitation{byTab.closed.length === 1 ? "" : "s"}
              </summary>
              <ul>{byTab.closed.map((i) => <InviteRow key={i.id} invite={i} {...inviteProps} />)}</ul>
            </details>
          ) : (
            <ul>{byTab[tab].map((i) => <InviteRow key={i.id} invite={i} {...inviteProps} />)}</ul>
          )}
        </div>
      </section>

      <StaffInvitePanel open={panelOpen} config={config} form={form} setForm={setForm} emailError={emailError} setEmailError={setEmailError}
        busy={busy} error={panelError} staffMfa={staffRequired} onSubmit={submitInvite} onClose={() => setPanelOpen(false)} />
      <StaffReasonDialog open={Boolean(deactivating)} busy={busy} error={dialogError} minLength={DEACTIVATE_MIN_REASON}
        title={deactivating ? `Deactivate ${deactivating.email}?` : ""}
        description={deactivating ? `${staffIdentity(deactivating).sub && staffIdentity(deactivating).main !== deactivating.email ? staffIdentity(deactivating).main : "This person"} will no longer be able to sign in. Recorded in the audit log.` : ""}
        warning={deactivating ? adminShortfallWarning(deactivating, staff) : null}
        confirmLabel="Deactivate account"
        help={deactivating ? { staff: true, action: "deactivate", type: "staff", ids: [deactivating.id] } : null}
        onCancel={() => setDeactivating(null)}
        onConfirm={(reason) => runInDialog(() => setStaffActive(deactivating.id, false, reason), "Account deactivated.", () => setDeactivating(null))} />
      <StaffDisplayNameDialog user={renaming} busy={busy} error={dialogError} onCancel={() => setRenaming(null)}
        onSave={(names) => runInDialog(() => setStaffDisplayName(renaming.id, names), "Display name saved.", () => setRenaming(null))} />
      <StaffReasonDialog open={Boolean(rejecting)} busy={busy} error={dialogError} minLength={REJECT_MIN_REASON}
        title={rejecting ? `Reject the invitation for ${rejecting.email}?` : ""}
        description="No account is created and no email is sent."
        label="Why are you rejecting it? (kept in the audit log)" confirmLabel="Reject invitation"
        onCancel={() => setRejecting(null)}
        onConfirm={(reason) => runInDialog(() => rejectStaffInvite(rejecting.id, reason), "Invitation rejected.", () => setRejecting(null))} />
      <OwnerSelfApprovalDialog open={Boolean(ownerFor)} busy={busy} what={ownerFor ? `Invitation for ${ownerFor.email}` : ""}
        onCancel={() => setOwnerFor(null)} onConfirm={(reason) => approveAsOwner(ownerFor, reason)} />
      <SetupLinkDialog data={linkDialog} onClose={() => setLinkDialog(null)} />
      <RoleChangeReviewDialog change={reviewing} onClose={() => setReviewing(null)}
        onDone={(message) => { setReviewing(null); setNotice(message); load(); }} />
      {stepUp.modal}
    </div>
  );
}
