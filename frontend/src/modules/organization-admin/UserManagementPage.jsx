import { useState, useEffect, useCallback } from "react";
import { useAuth } from "../../context/AuthContext";
import {
  listUsers,
  getUserSummary,
  getApproverStatus,
  inviteUser,
  updateUser,
  deactivateUser,
  resendInvite,
  revokeInvite,
} from "../../service/userManagementService";
import ConfirmDialog from "../../components/ConfirmDialog";
import useLatestRequest from "../billing/utils/useLatestRequest";
import { ROLE_DESCRIPTIONS, ROLE_LABELS, ROLES } from "../../config/roles";
import {
  X,
  CheckCircle,
  AlertTriangle,
  Plus,
  Search,
  Mail,
  Pencil,
  Ban,
  Play,
  UserPlus,
  Users,
  ChevronLeft,
  ChevronRight,
  Clock,
  Shield,
  Filter,
} from "lucide-react";
import { formatRelativeTime } from "../../utils/billing-helpers";
import { phoneInput, phoneProblem, PHONE_HINT } from "../../utils/phone-rules";
import { personNameError } from "../../utils/text-validation";
import { checkEmail, lookAlikeDomain } from "../../utils/credential-rules";
import EmailFieldError from "../../components/EmailFieldError";

const INK = "#0F172A";
const INK_SOFT = "#374151";
const INK_FAINT = "#5B6B80";
const PRIMARY = "#2563EB";
const SUCCESS = "#059669";
const DANGER = "#DC2626";
const WARNING = "#D97706";
const LINE = "#E5E7EB";

const STATUS_STYLES = {
  active: { bg: "#D1FAE5", color: "#047857", label: "Active" },
  invited: { bg: "#EDE9FE", color: "#7C3AED", label: "Invited" },
  inactive: { bg: "#F1F5F9", color: "#64748B", label: "Deactivated" },
  revoked: { bg: "#F1F5F9", color: "#64748B", label: "Invite revoked" },
};

const STATUS_FILTERS = [
  { key: "all", label: "All" },
  { key: "active", label: "Active" },
  { key: "invited", label: "Invited" },
  { key: "inactive", label: "Deactivated" },
];

const INVITABLE_ROLES = [
  ROLES.BILLING_ADMIN,
  ROLES.FINANCE_APPROVER,
  ROLES.AUDITOR,
];

const PAGE_SIZE = 15;

const CONFIRM = {
  deactivate: { title: "Deactivate User", label: "Deactivate",
    message: (name) => `${name} will lose access immediately. This can be reversed by reactivating the user later.` },
  reactivate: { title: "Reactivate User", label: "Reactivate", message: (name) => `${name} will regain access to the organization.` },
  revoke: { title: "Revoke invite", label: "Revoke invite",
    message: (name, email) => `The link sent to ${email} stops working at once. ${name} stays in the list as history, and you can invite the right address straight away.` },
};

// The roles the signed-in user may give someone (the server decides; this only mirrors it). While the list is not known
// the invite list is used, never the full set of roles. The person's current role is always shown so the field is never blank.
export function assignableRoles(status, currentRole) {
  const base = Array.isArray(status?.assignable_roles) ? status.assignable_roles : INVITABLE_ROLES;
  return currentRole && !base.includes(currentRole) && currentRole !== ROLES.SUPER_ADMIN ? [currentRole, ...base] : base;
}

function getUserStatus(u) {
  if (!u.is_active) return "inactive";
  if (!u.is_verified) return "invited";
  return "active";
}

// Never accepted and taken back: kept in the list as history. Inviting the same email again brings the row back.
const isRevokedInvite = (u) => !u.is_active && !u.is_verified && !u.last_login_at;

function StatusPill({ user }) {
  const key = isRevokedInvite(user) ? "revoked" : getUserStatus(user);
  const s = STATUS_STYLES[key];
  return (
    <span className="inline-flex items-center gap-1.5 text-xs font-semibold px-2.5 py-1 rounded-full" style={{ background: s.bg, color: s.color }}>
      <span className="w-1.5 h-1.5 rounded-full" style={{ background: s.color }} />
      {s.label}
    </span>
  );
}

function formatLastActive(iso) {
  return iso ? formatRelativeTime(iso) : "Never";
}

function initials(first, last) {
  return `${(first || "?")[0] || ""}${(last || "")[0] || ""}`.toUpperCase();
}

const EMPTY_FORM = { first_name: "", last_name: "", email: "", phone: "", role: ROLES.BILLING_ADMIN, send_invite: true };

function SummaryCard({ icon: Icon, label, value, color }) {
  return (
    <div className="kpi-card kpi-edge p-4 flex items-center gap-3" style={{ "--kpi": color }}>
      <span className="kpi-icon"><Icon className="w-5 h-5" /></span>
      <div>
        <p className="text-[11px] font-semibold uppercase tracking-wide" style={{ color: INK_FAINT }}>{label}</p>
        <p className="text-xl font-bold tracking-tight leading-none mt-0.5" style={{ color: INK }}>{value}</p>
      </div>
    </div>
  );
}

function SkeletonRow() {
  return (
    <tr className="animate-pulse">
      <td className="px-5 py-4">
        <div className="flex items-center gap-3">
          <div className="w-9 h-9 rounded-lg bg-slate-100" />
          <div className="space-y-1.5">
            <div className="h-3.5 w-28 bg-slate-100 rounded" />
            <div className="h-3 w-36 bg-slate-50 rounded" />
          </div>
        </div>
      </td>
      <td className="px-5 py-4"><div className="h-5 w-20 bg-slate-100 rounded-full" /></td>
      <td className="px-5 py-4"><div className="h-5 w-20 bg-slate-100 rounded-full" /></td>
      <td className="px-5 py-4"><div className="h-4 w-14 bg-slate-100 rounded" /></td>
      <td className="px-5 py-4"><div className="h-5 w-5 bg-slate-100 rounded" /></td>
    </tr>
  );
}

// One line per role under the picker, so the person choosing sees what each role can do. The selected one is marked.
function RoleDescriptions({ roles, selected }) {
  return (
    <ul className="mt-2 space-y-1" aria-label="What each role can do">
      {roles.filter((r) => ROLE_DESCRIPTIONS[r]).map((r) => (
        <li key={r} className="text-[11px] leading-snug" style={{ color: r === selected ? INK : INK_FAINT, fontWeight: r === selected ? 600 : 400 }}>
          <span className="font-semibold">{ROLE_LABELS[r]}:</span> {ROLE_DESCRIPTIONS[r]}
        </li>
      ))}
    </ul>
  );
}

export default function OrgAdminUserManagementPage() {
  const { user: currentUser } = useAuth();
  const [users, setUsers] = useState([]);
  const [total, setTotal] = useState(0);
  const [summary, setSummary] = useState({ total: 0, active: 0, pending: 0, suspended: 0, invited: 0 });
  const [search, setSearch] = useState("");
  const [statusFilter, setStatusFilter] = useState("all");
  const [roleFilter, setRoleFilter] = useState("all");
  const [page, setPage] = useState(0);
  const [loading, setLoading] = useState(true);
  const [summaryLoading, setSummaryLoading] = useState(true);
  const [error, setError] = useState(null);
  const [toast, setToast] = useState({ msg: null, type: "success" });

  const [showInvite, setShowInvite] = useState(false);
  const [inviteForm, setInviteForm] = useState(EMPTY_FORM);
  const [emailChecked, setEmailChecked] = useState(false);
  const [editUser, setEditUser] = useState(null);
  const [editForm, setEditForm] = useState({});
  const [confirmAction, setConfirmAction] = useState(null);
  const [submitting, setSubmitting] = useState(false);
  const [formError, setFormError] = useState(null);
  // P15 Step 22: per-row loading guard so a resend can't be double-fired by
  // a second click while the first request is still in flight.
  const [resendingId, setResendingId] = useState(null);

  // Org Admin is warned (never blocked) while approvals would go to Zoiko: one admin and no Finance Approver.
  const [approverStatus, setApproverStatus] = useState(null);
  const fetchApproverStatus = useCallback(() => {
    Promise.resolve().then(() => getApproverStatus()).then((res) => setApproverStatus(res || null)).catch(() => setApproverStatus(null));
  }, []);
  useEffect(() => { fetchApproverStatus(); }, [fetchApproverStatus]);

  const fetchSummary = useCallback(() => {
    setSummaryLoading(true);
    getUserSummary()
      .then((res) => setSummary(res))
      .catch(() => {})
      .finally(() => setSummaryLoading(false));
  }, []);

  // Only the latest request may update the list (stale responses are dropped).
  const beginRequest = useLatestRequest();
  const fetchUsers = useCallback((searchTerm, skip) => {
    const isCurrent = beginRequest();
    setLoading(true);
    listUsers({ search: searchTerm, skip, limit: PAGE_SIZE })
      .then((res) => {
        if (!isCurrent()) return;
        setUsers(res.users || []);
        setTotal(res.total || 0);
        setError(null);
      })
      .catch((err) => { if (isCurrent()) setError(err.message || "Failed to load users."); })
      .finally(() => { if (isCurrent()) setLoading(false); });
  }, [beginRequest]);

  // Escape closes the Invite/Edit dialogs (backdrop clicks no longer do, so typed input isn't lost).
  useEffect(() => {
    if (!showInvite && !editUser) return undefined;
    const onKeyDown = (e) => { if (e.key === "Escape") { setShowInvite(false); setEditUser(null); } };
    document.addEventListener("keydown", onKeyDown);
    return () => document.removeEventListener("keydown", onKeyDown);
  }, [showInvite, editUser]);

  useEffect(() => {
    fetchSummary();
  }, [fetchSummary]);

  useEffect(() => {
    setPage(0);
  }, [search]);

  useEffect(() => {
    const t = setTimeout(() => fetchUsers(search, page * PAGE_SIZE), 300);
    return () => clearTimeout(t);
  }, [search, page, fetchUsers]);

  const showToast = (msg, type = "success") => setToast({ msg, type });

  // BUG-23: shown under the phone field; a number with a problem is not saved.
  const invitePhoneError = phoneProblem(inviteForm?.phone);
  // BUG-28: names as they are typed; an already saved name is only checked once changed.
  const inviteNameErrors = {
    first_name: personNameError("First name", inviteForm?.first_name),
    last_name: personNameError("Last name", inviteForm?.last_name),
  };
  const editNameErrors = {
    first_name: editForm?.first_name !== editUser?.first_name ? personNameError("First name", editForm?.first_name) : "",
    last_name: editForm?.last_name !== editUser?.last_name ? personNameError("Last name", editForm?.last_name) : "",
  };
  // BUG-30: checked once the field is left or the form is sent, not mid-typing.
  const inviteEmailProblem = emailChecked && inviteForm?.email?.trim() ? checkEmail(inviteForm.email) : null;
  const editPhoneError = phoneProblem(editForm?.phone);
  // Item 284: a hint, never a block. The first "Send" with a look-alike stops once so the warning is seen; the next one sends.
  const [lookAlikeSeen, setLookAlikeSeen] = useState("");
  const inviteDomain = (inviteForm?.email || "").trim().toLowerCase().split("@")[1] || "";
  const lookAlike = emailChecked && !inviteEmailProblem ? lookAlikeDomain(inviteForm?.email, approverStatus?.email_domains) : null;

  const openInvite = () => {
    setInviteForm(EMPTY_FORM);
    setEmailChecked(false);
    setLookAlikeSeen("");
    setFormError(null);
    setShowInvite(true);
  };

  const submitInvite = async () => {
    setFormError(null);
    setEmailChecked(true);
    if (!inviteForm.first_name.trim() || !inviteForm.last_name.trim() || !inviteForm.email.trim()) {
      setFormError("First name, last name, and email are required.");
      return;
    }
    const badField = inviteNameErrors.first_name ? "invite-user-first_name"
      : inviteNameErrors.last_name ? "invite-user-last_name"
      : checkEmail(inviteForm.email) ? "invite-user-email"
      : invitePhoneError ? "invite-user-phone" : null;
    if (badField) {
      document.getElementById(badField)?.focus();
      return;
    }
    if (lookAlikeDomain(inviteForm.email, approverStatus?.email_domains) && lookAlikeSeen !== inviteDomain) {
      setLookAlikeSeen(inviteDomain);
      return;
    }
    setSubmitting(true);
    try {
      const created = await inviteUser({ ...inviteForm, email: inviteForm.email.trim() });
      setShowInvite(false);
      // P14 fix: the backend now reports the real SMTP outcome
      // (invite_email_sent) instead of the create call always implying
      // success — a 2xx here only means the user row was created.
      if (!inviteForm.send_invite) {
        showToast(`${inviteForm.email} was added. No invitation email was sent.`);
      } else if (created.invite_email_sent === false) {
        showToast(
          `${inviteForm.email} was added, but the invitation email could not be delivered. Use Resend Invitation to try again.`,
          "error"
        );
      } else {
        showToast(`Invitation sent to ${inviteForm.email}.`);
      }
      fetchUsers(search, page * PAGE_SIZE);
      fetchSummary(); fetchApproverStatus();
    } catch (err) {
      setFormError(err.message || "Failed to invite user.");
    } finally {
      setSubmitting(false);
    }
  };

  const openEdit = (u) => {
    setEditUser(u);
    setEditForm({
      first_name: u.first_name,
      last_name: u.last_name,
      phone: u.phone || "",
      role: u.role,
      is_active: u.is_active,
    });
    setFormError(null);
  };

  const submitEdit = async () => {
    setFormError(null);
    const badField = editNameErrors.first_name ? "edit-user-first_name"
      : editNameErrors.last_name ? "edit-user-last_name"
      : editPhoneError ? "edit-user-phone" : null;
    if (badField) {
      document.getElementById(badField)?.focus();
      return;
    }
    // Only what changed, so an older name the rule would refuse doesn't block other edits.
    const changes = Object.fromEntries(Object.entries(editForm).filter(([k, v]) => v !== (editUser[k] ?? "")));
    setSubmitting(true);
    try {
      await updateUser(editUser.id, changes);
      setEditUser(null);
      showToast("User updated successfully.");
      fetchUsers(search, page * PAGE_SIZE);
      fetchSummary(); fetchApproverStatus();
    } catch (err) {
      setFormError(err.message || "Failed to update user.");
    } finally {
      setSubmitting(false);
    }
  };

  const doDeactivate = async () => {
    setSubmitting(true);
    try {
      await deactivateUser(confirmAction.id);
      setConfirmAction(null);
      showToast("User deactivated successfully.");
      fetchUsers(search, page * PAGE_SIZE);
      fetchSummary(); fetchApproverStatus();
    } catch (err) {
      showToast(err.message || "Failed to deactivate user.", "error");
    } finally {
      setSubmitting(false);
    }
  };

  const doRevoke = async () => {
    setSubmitting(true);
    try {
      await revokeInvite(confirmAction.id);
      showToast(`The invitation to ${confirmAction.email} was revoked. Its link no longer works.`);
      setConfirmAction(null);
      fetchUsers(search, page * PAGE_SIZE);
      fetchSummary(); fetchApproverStatus();
    } catch (err) {
      showToast(err.message || "Failed to revoke the invitation.", "error");
    } finally {
      setSubmitting(false);
    }
  };

  const doReactivate = async () => {
    setSubmitting(true);
    try {
      await updateUser(confirmAction.id, { is_active: true });
      setConfirmAction(null);
      showToast("User reactivated successfully.");
      fetchUsers(search, page * PAGE_SIZE);
      fetchSummary(); fetchApproverStatus();
    } catch (err) {
      showToast(err.message || "Failed to reactivate user.", "error");
    } finally {
      setSubmitting(false);
    }
  };

  const doResendInvite = async (u) => {
    if (resendingId === u.id) return; // already in flight — ignore a second click
    setResendingId(u.id);
    try {
      const res = await resendInvite(u.id);
      // P14 fix: render the backend's own truthful message/outcome instead
      // of a hardcoded "resent" string — a regenerated link whose email
      // failed to send must not be shown as a success.
      showToast(res.message || `Invite resent to ${u.email}.`, res.email_sent === false ? "error" : "success");
      fetchUsers(search, page * PAGE_SIZE);
    } catch (err) {
      showToast(err.message || "Failed to resend invite.", "error");
    } finally {
      setResendingId(null);
    }
  };

  const filteredUsers = users.filter((u) => {
    if (statusFilter !== "all") {
      const s = getUserStatus(u);
      if (s !== statusFilter) return false;
    }
    if (roleFilter !== "all" && u.role !== roleFilter) return false;
    return true;
  });

  const totalPages = Math.max(1, Math.ceil(total / PAGE_SIZE));
  const canPrev = page > 0;
  const canNext = page < totalPages - 1;

  return (
    <div className="font-['Inter',system-ui,sans-serif]" style={{ color: INK }}>
      <div className="flex flex-wrap items-center justify-between gap-3 mb-6">
        <div>
          <h1 className="text-xl font-bold tracking-tight" style={{ color: INK }}>User Management</h1>
          <p className="text-sm mt-0.5" style={{ color: INK_SOFT }}>Invite and manage the people who have access to your organization.</p>
        </div>
        <button
          onClick={openInvite}
          className="inline-flex items-center gap-2 px-4 py-2.5 rounded-lg text-sm font-semibold text-white transition-all hover:-translate-y-0.5 hover:shadow-lg"
          style={{ background: `linear-gradient(135deg, ${PRIMARY}, #1D4ED8)`, boxShadow: "0 4px 12px rgba(37,99,235,0.3)" }}
        >
          <Plus className="w-4 h-4" strokeWidth={2.5} />
          Invite User
        </button>
      </div>

      {approverStatus?.message && approverStatus?.approval_situation !== "finance_approver" ? (
        <div role="status" data-testid="no-finance-approver-warning" className="mb-6 flex items-start gap-2.5 rounded-xl border px-4 py-3 text-sm"
          style={{ background: "#FFFBEB", borderColor: "#FCD34D", color: "#78350F" }}>
          <AlertTriangle className="w-4 h-4 mt-0.5 shrink-0" aria-hidden="true" />
          <p>
            {approverStatus.message}
          </p>
        </div>
      ) : null}

      <div className="grid grid-cols-2 sm:grid-cols-4 gap-3 mb-6">
        {summaryLoading ? (
          <>
            {[1, 2, 3, 4].map((i) => (
              <div key={i} className="rounded-xl border p-4 animate-pulse" style={{ background: "#fff", borderColor: LINE }}>
                <div className="flex items-center gap-3">
                  <div className="w-10 h-10 rounded-lg bg-slate-100" />
                  <div className="space-y-1.5">
                    <div className="h-3 w-16 bg-slate-100 rounded" />
                    <div className="h-5 w-8 bg-slate-100 rounded" />
                  </div>
                </div>
              </div>
            ))}
          </>
        ) : (
          <>
            <SummaryCard icon={Users} label="Total" value={summary.total} color={PRIMARY} />
            <SummaryCard icon={CheckCircle} label="Active" value={summary.active} color={SUCCESS} />
            <SummaryCard icon={Mail} label="Invited" value={summary.invited} color="#7C3AED" />
            <SummaryCard icon={Ban} label="Deactivated" value={summary.suspended} color={DANGER} />
          </>
        )}
      </div>

      {error && (
        <div className="mb-4 rounded-lg border p-4 text-sm flex items-center gap-2" style={{ background: "#FEF2F2", borderColor: "#FECACA", color: DANGER }}>
          <AlertTriangle className="w-4 h-4 flex-shrink-0" />
          {error}
          <button onClick={() => fetchUsers(search, page * PAGE_SIZE)} className="ml-auto text-xs font-semibold underline" style={{ color: DANGER }}>Retry</button>
        </div>
      )}

      <div className="rounded-xl border overflow-hidden shadow-sm" style={{ background: "#fff", borderColor: LINE }}>
        <div className="flex flex-wrap items-center gap-3 px-5 py-3.5 border-b" style={{ borderColor: LINE }}>
          <div className="flex items-center gap-2 flex-1 min-w-[200px]">
            <Search className="w-4 h-4" style={{ color: INK_FAINT }} />
            <input
              placeholder="Search by name or email..."
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              className="flex-1 bg-transparent outline-none text-sm"
              style={{ color: INK }}
            />
            {search && (
              <button onClick={() => setSearch("")} aria-label="Clear search" className="p-0.5 rounded hover:bg-slate-100 transition-colors">
                <X className="w-3.5 h-3.5" style={{ color: INK_FAINT }} />
              </button>
            )}
          </div>
          <div className="flex items-center gap-2">
            <div className="flex items-center gap-1 p-0.5 rounded-lg" style={{ background: "#F8FAFC" }}>
              {STATUS_FILTERS.map((f) => (
                <button
                  key={f.key}
                  onClick={() => setStatusFilter(f.key)}
                  className="px-2.5 py-1.5 rounded-md text-[11px] font-semibold transition-all"
                  style={{
                    background: statusFilter === f.key ? "#fff" : "transparent",
                    color: statusFilter === f.key ? INK : INK_FAINT,
                    boxShadow: statusFilter === f.key ? "0 1px 3px rgba(0,0,0,0.08)" : "none",
                  }}
                >
                  {f.label}
                </button>
              ))}
            </div>
            <div className="relative">
              <select
                aria-label="Filter by role"
                value={roleFilter}
                onChange={(e) => setRoleFilter(e.target.value)}
                className="text-[11px] font-semibold px-2.5 py-1.5 rounded-lg border appearance-none cursor-pointer outline-none transition-colors focus:border-blue-400"
                style={{ borderColor: LINE, color: roleFilter === "all" ? INK_FAINT : INK_SOFT, background: "#fff" }}
              >
                <option value="all">All Roles</option>
                {Object.values(ROLES).filter(r => r !== ROLES.SUPER_ADMIN).map((r) => (
                  <option key={r} value={r}>{ROLE_LABELS[r]}</option>
                ))}
              </select>
              <Filter className="w-3 h-3 absolute right-2 top-1/2 -translate-y-1/2 pointer-events-none" style={{ color: INK_FAINT }} />
            </div>
          </div>
        </div>

        <div className="overflow-x-auto">
          <table className="w-full" style={{ borderCollapse: "collapse" }}>
            <thead>
              <tr>
                {["User", "Role", "Status", "Last Active", "Actions"].map((h, i) => (
                  <th
                    key={h}
                    className="text-left text-[11px] font-bold uppercase tracking-wider px-5 py-3"
                    style={{
                      color: INK_SOFT,
                      borderBottom: `2px solid ${LINE}`,
                      ...(i === 4 ? { textAlign: "right" } : {}),
                    }}
                  >
                    {h}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {loading ? (
                <>
                  <SkeletonRow />
                  <SkeletonRow />
                  <SkeletonRow />
                  <SkeletonRow />
                  <SkeletonRow />
                </>
              ) : filteredUsers.length === 0 ? (
                <tr>
                  <td colSpan={5} className="px-5 py-16 text-center">
                    <div className="flex flex-col items-center gap-3">
                      <div className="w-12 h-12 rounded-xl flex items-center justify-center" style={{ background: "#EFF6FF" }}>
                        <UserPlus className="w-6 h-6" style={{ color: PRIMARY }} />
                      </div>
                      <div>
                        <p className="text-sm font-semibold" style={{ color: INK }}>{search ? "No users match your search" : "No users yet"}</p>
                        <p className="text-xs mt-0.5" style={{ color: INK_FAINT }}>{search ? "Try a different search term" : "Invite your first team member to get started."}</p>
                      </div>
                      {!search && (
                        <button onClick={openInvite} className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-lg text-xs font-semibold text-white transition-all hover:-translate-y-0.5" style={{ background: PRIMARY }}>
                          <Plus className="w-3.5 h-3.5" />
                          Invite User
                        </button>
                      )}
                    </div>
                  </td>
                </tr>
              ) : (
                filteredUsers.map((u) => (
                  <tr key={u.id} className="transition-colors hover:bg-slate-50/60">
                    <td className="px-5 py-3.5" style={{ borderBottom: `1px solid ${LINE}` }}>
                      <div className="flex items-center gap-3">
                        <div className="w-9 h-9 rounded-lg flex items-center justify-center font-bold text-xs text-white flex-shrink-0" style={{ background: "linear-gradient(135deg, #2563EB, #1D4ED8)" }}>
                          {initials(u.first_name, u.last_name)}
                        </div>
                        <div className="min-w-0">
                          <p className="text-sm font-semibold truncate" style={{ color: INK }}>{u.first_name} {u.last_name}</p>
                          <p className="text-xs truncate" style={{ color: INK_FAINT }}>{u.email}</p>
                        </div>
                      </div>
                    </td>
                    <td className="px-5 py-3.5" style={{ borderBottom: `1px solid ${LINE}` }}>
                      <span className="inline-flex items-center text-xs font-semibold px-2.5 py-1 rounded-full" style={{ background: "#EFF6FF", color: "#2563EB" }}>
                        {ROLE_LABELS[u.role] || u.role}
                      </span>
                    </td>
                    <td className="px-5 py-3.5" style={{ borderBottom: `1px solid ${LINE}` }}>
                      <StatusPill user={u} />
                    </td>
                    <td className="px-5 py-3.5" style={{ borderBottom: `1px solid ${LINE}` }}>
                      <div className="flex items-center gap-1.5">
                        <Clock className="w-3 h-3" style={{ color: INK_FAINT }} />
                        <span className="text-xs" style={{ color: INK_SOFT }}>{formatLastActive(u.last_login_at)}</span>
                      </div>
                    </td>
                    <td className="px-5 py-3.5" style={{ borderBottom: `1px solid ${LINE}` }}>
                      <div className="flex items-center justify-end gap-1.5">
                        {!u.is_verified && u.is_active && (
                          <button
                            className="p-1.5 rounded-lg border transition-colors hover:bg-amber-50 disabled:opacity-40 disabled:cursor-not-allowed"
                            style={{ borderColor: LINE, color: WARNING }}
                            title="Resend invitation"
                            aria-label="Resend invitation"
                            disabled={resendingId === u.id}
                            aria-busy={resendingId === u.id}
                            onClick={() => doResendInvite(u)}
                          >
                            <Mail className={`w-3.5 h-3.5 ${resendingId === u.id ? "animate-pulse" : ""}`} />
                          </button>
                        )}
                        {!u.is_verified && u.is_active && (
                          <button
                            className="p-1.5 rounded-lg border transition-colors hover:bg-red-50"
                            style={{ borderColor: LINE, color: DANGER }}
                            title="Revoke invite"
                            aria-label="Revoke invite"
                            onClick={() => setConfirmAction({ ...u, action: "revoke" })}
                          >
                            <Ban className="w-3.5 h-3.5" />
                          </button>
                        )}
                        <button
                          className="p-1.5 rounded-lg border transition-colors hover:bg-slate-50"
                          style={{ borderColor: LINE, color: INK_SOFT }}
                          title="Edit user"
                          aria-label="Edit user"
                          onClick={() => openEdit(u)}
                        >
                          <Pencil className="w-3.5 h-3.5" />
                        </button>
                        {u.is_verified && u.is_active && (
                          <button
                            className="p-1.5 rounded-lg border transition-colors hover:bg-red-50 disabled:opacity-40 disabled:cursor-not-allowed"
                            style={{ borderColor: LINE, color: DANGER }}
                            title="Deactivate"
                            aria-label="Deactivate"
                            disabled={u.id === currentUser?.id}
                            onClick={() => setConfirmAction({ ...u, action: "deactivate" })}
                          >
                            <Ban className="w-3.5 h-3.5" />
                          </button>
                        )}
                        {u.is_verified && !u.is_active && (
                          <button
                            className="p-1.5 rounded-lg border transition-colors hover:bg-emerald-50"
                            style={{ borderColor: LINE, color: SUCCESS }}
                            title="Reactivate"
                            aria-label="Reactivate"
                            onClick={() => setConfirmAction({ ...u, action: "reactivate" })}
                          >
                            <Play className="w-3.5 h-3.5" />
                          </button>
                        )}
                      </div>
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>

        {!loading && total > 0 && (
          <div className="flex items-center justify-between px-5 py-3 border-t" style={{ borderColor: LINE, background: "#FAFAFA" }}>
            <p className="text-xs" style={{ color: INK_FAINT }}>
              Showing <span className="font-semibold" style={{ color: INK_SOFT }}>{filteredUsers.length}</span> of <span className="font-semibold" style={{ color: INK_SOFT }}>{total}</span> user{total === 1 ? "" : "s"}
            </p>
            <div className="flex items-center gap-1.5">
              <button
                onClick={() => setPage((p) => Math.max(0, p - 1))}
                disabled={!canPrev}
                aria-label="Previous page"
                className="p-1.5 rounded-lg border transition-colors disabled:opacity-30 disabled:cursor-not-allowed hover:bg-slate-50"
                style={{ borderColor: LINE, color: INK_SOFT }}
              >
                <ChevronLeft className="w-4 h-4" />
              </button>
              <span className="text-xs font-semibold px-2" style={{ color: INK_SOFT }}>
                {page + 1} / {totalPages}
              </span>
              <button
                onClick={() => setPage((p) => Math.min(totalPages - 1, p + 1))}
                disabled={!canNext}
                aria-label="Next page"
                className="p-1.5 rounded-lg border transition-colors disabled:opacity-30 disabled:cursor-not-allowed hover:bg-slate-50"
                style={{ borderColor: LINE, color: INK_SOFT }}
              >
                <ChevronRight className="w-4 h-4" />
              </button>
            </div>
          </div>
        )}
      </div>

      {toast.msg && (
        <div
          className="fixed bottom-6 right-6 z-50 flex items-center gap-2.5 px-4 py-3 rounded-xl text-sm font-semibold text-white shadow-xl animate-[slideUp_0.3s_ease-out]"
          style={{ background: toast.type === "success" ? SUCCESS : DANGER }}
        >
          {toast.type === "success" ? <CheckCircle className="w-4 h-4" /> : <AlertTriangle className="w-4 h-4" />}
          {toast.msg}
          <button onClick={() => setToast({ msg: null })} aria-label="Dismiss notification" className="ml-1 p-0.5 hover:opacity-70 transition-opacity">
            <X className="w-3.5 h-3.5" />
          </button>
        </div>
      )}

      {showInvite && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 backdrop-blur-sm p-4">
          <div role="dialog" aria-modal="true" aria-labelledby="invite-user-title" className="bg-white rounded-2xl shadow-2xl w-full max-w-lg max-h-[88vh] flex flex-col overflow-hidden" onClick={(e) => e.stopPropagation()}>
            <div className="flex items-start justify-between gap-4 px-6 pt-6 pb-4 border-b" style={{ borderColor: LINE }}>
              <div>
                <h2 id="invite-user-title" className="text-lg font-bold" style={{ color: INK }}>Invite User</h2>
                <p className="text-xs mt-0.5" style={{ color: INK_FAINT }}>They'll receive an email to set up their password.</p>
              </div>
              <button onClick={() => setShowInvite(false)} aria-label="Close" className="p-1.5 rounded-lg border hover:bg-slate-50 transition-colors" style={{ borderColor: LINE }}>
                <X className="w-4 h-4" style={{ color: INK_SOFT }} />
              </button>
            </div>
            <div className="px-6 py-5 space-y-4 overflow-y-auto">
              {formError && (
                <p className="text-xs font-medium px-3 py-2 rounded-lg" style={{ background: "#FEF2F2", color: DANGER }}>{formError}</p>
              )}
              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label htmlFor="invite-user-first_name" className="block text-xs font-semibold mb-1.5" style={{ color: INK_SOFT }}>First name *</label>
                  <input
                    id="invite-user-first_name"
                    value={inviteForm.first_name}
                    onChange={(e) => setInviteForm({ ...inviteForm, first_name: e.target.value })}
                    maxLength={120}
                    aria-invalid={inviteNameErrors.first_name ? true : undefined}
                    aria-describedby={inviteNameErrors.first_name ? "invite-user-first_name-error" : undefined}
                    className="w-full text-sm px-3 py-2.5 rounded-lg border outline-none transition-colors focus:border-blue-400 focus:ring-2 focus:ring-blue-100"
                    style={{ borderColor: inviteNameErrors.first_name ? DANGER : LINE, color: INK }}
                  />
                  {inviteNameErrors.first_name && <p id="invite-user-first_name-error" role="alert" className="mt-1 text-xs" style={{ color: DANGER }}>{inviteNameErrors.first_name}</p>}
                </div>
                <div>
                  <label htmlFor="invite-user-last_name" className="block text-xs font-semibold mb-1.5" style={{ color: INK_SOFT }}>Last name *</label>
                  <input
                    id="invite-user-last_name"
                    value={inviteForm.last_name}
                    onChange={(e) => setInviteForm({ ...inviteForm, last_name: e.target.value })}
                    maxLength={120}
                    aria-invalid={inviteNameErrors.last_name ? true : undefined}
                    aria-describedby={inviteNameErrors.last_name ? "invite-user-last_name-error" : undefined}
                    className="w-full text-sm px-3 py-2.5 rounded-lg border outline-none transition-colors focus:border-blue-400 focus:ring-2 focus:ring-blue-100"
                    style={{ borderColor: inviteNameErrors.last_name ? DANGER : LINE, color: INK }}
                  />
                  {inviteNameErrors.last_name && <p id="invite-user-last_name-error" role="alert" className="mt-1 text-xs" style={{ color: DANGER }}>{inviteNameErrors.last_name}</p>}
                </div>
              </div>
              <div>
                <label htmlFor="invite-user-email" className="block text-xs font-semibold mb-1.5" style={{ color: INK_SOFT }}>Email *</label>
                <input
                  id="invite-user-email"
                  type="email"
                  value={inviteForm.email}
                  onChange={(e) => setInviteForm({ ...inviteForm, email: e.target.value })}
                  onBlur={() => setEmailChecked(true)}
                  aria-invalid={inviteEmailProblem ? true : undefined}
                  aria-describedby={inviteEmailProblem ? "invite-user-email-error" : undefined}
                  className="w-full text-sm px-3 py-2.5 rounded-lg border outline-none transition-colors focus:border-blue-400 focus:ring-2 focus:ring-blue-100"
                  style={{ borderColor: inviteEmailProblem ? DANGER : LINE, color: INK }}
                />
                <EmailFieldError id="invite-user-email-error" problem={inviteEmailProblem} onUse={(email) => setInviteForm({ ...inviteForm, email })} />
                {lookAlike && (
                  <p role="alert" data-testid="look-alike-warning" className="mt-1 text-xs font-medium" style={{ color: "#92400E" }}>
                    {inviteDomain} looks like {lookAlike}. Check the spelling.{" "}
                    <button type="button" onMouseDown={(e) => e.preventDefault()} className="font-semibold underline"
                      onClick={() => setInviteForm({ ...inviteForm, email: `${inviteForm.email.trim().split("@")[0]}@${lookAlike}` })}>
                      Use {lookAlike}
                    </button>
                  </p>
                )}
              </div>
              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label htmlFor="invite-user-phone" className="block text-xs font-semibold mb-1.5" style={{ color: INK_SOFT }}>Phone (optional)</label>
                  <input
                    id="invite-user-phone"
                    type="tel"
                    value={inviteForm.phone}
                    onChange={phoneInput((e) => setInviteForm({ ...inviteForm, phone: e.target.value }))}
                    aria-invalid={invitePhoneError ? true : undefined}
                    aria-describedby="invite-user-phone-note"
                    className="w-full text-sm px-3 py-2.5 rounded-lg border outline-none transition-colors focus:border-blue-400 focus:ring-2 focus:ring-blue-100"
                    style={{ borderColor: invitePhoneError ? DANGER : LINE, color: INK }}
                  />
                  <p id="invite-user-phone-note" role={invitePhoneError ? "alert" : undefined} className="mt-1 text-xs" style={{ color: invitePhoneError ? DANGER : INK_FAINT }}>
                    {invitePhoneError || PHONE_HINT}
                  </p>
                </div>
                <div>
                  <label className="block text-xs font-semibold mb-1.5" style={{ color: INK_SOFT }}>Role</label>
                  <select
                    value={inviteForm.role}
                    onChange={(e) => setInviteForm({ ...inviteForm, role: e.target.value })}
                    className="w-full text-sm px-3 py-2.5 rounded-lg border outline-none transition-colors focus:border-blue-400 focus:ring-2 focus:ring-blue-100 bg-white"
                    style={{ borderColor: LINE, color: INK }}
                  >
                    {INVITABLE_ROLES.map((r) => (
                      <option key={r} value={r}>{ROLE_LABELS[r]}</option>
                    ))}
                  </select>
                  <RoleDescriptions roles={INVITABLE_ROLES} selected={inviteForm.role} />
                </div>
              </div>
              <label className="flex items-center gap-2 text-sm" style={{ color: INK_SOFT }}>
                <input
                  type="checkbox"
                  checked={inviteForm.send_invite}
                  onChange={(e) => setInviteForm({ ...inviteForm, send_invite: e.target.checked })}
                  className="rounded"
                />
                Send invitation email now
              </label>
            </div>
            <div className="flex justify-end gap-2.5 px-6 py-4 border-t max-sm:[&>*]:min-h-11 max-sm:[&>*]:flex-1" style={{ borderColor: LINE, background: "#FAFAFA" }}>
              <button
                className="px-4 py-2 rounded-lg text-sm font-medium border transition-colors hover:bg-slate-50"
                style={{ borderColor: LINE, color: INK_SOFT }}
                onClick={() => setShowInvite(false)}
              >
                Cancel
              </button>
              <button
                className="px-4 py-2 rounded-lg text-sm font-semibold text-white transition-all disabled:opacity-50"
                style={{ background: PRIMARY }}
                onClick={submitInvite}
                disabled={submitting}
              >
                {submitting ? "Sending..." : lookAlike && lookAlikeSeen === inviteDomain ? "Send anyway" : "Send Invite"}
              </button>
            </div>
          </div>
        </div>
      )}

      {editUser && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 backdrop-blur-sm p-4">
          <div role="dialog" aria-modal="true" aria-labelledby="edit-user-title" className="bg-white rounded-2xl shadow-2xl w-full max-w-lg max-h-[88vh] flex flex-col overflow-hidden" onClick={(e) => e.stopPropagation()}>
            <div className="flex items-start justify-between gap-4 px-6 pt-6 pb-4 border-b" style={{ borderColor: LINE }}>
              <div>
                <h2 id="edit-user-title" className="text-lg font-bold" style={{ color: INK }}>Edit User</h2>
                <p className="text-xs mt-0.5" style={{ color: INK_FAINT }}>{editUser.email}</p>
              </div>
              <button onClick={() => setEditUser(null)} aria-label="Close" className="p-1.5 rounded-lg border hover:bg-slate-50 transition-colors" style={{ borderColor: LINE }}>
                <X className="w-4 h-4" style={{ color: INK_SOFT }} />
              </button>
            </div>
            <div className="px-6 py-5 space-y-4 overflow-y-auto">
              {formError && (
                <p className="text-xs font-medium px-3 py-2 rounded-lg" style={{ background: "#FEF2F2", color: DANGER }}>{formError}</p>
              )}
              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label htmlFor="edit-user-first_name" className="block text-xs font-semibold mb-1.5" style={{ color: INK_SOFT }}>First name</label>
                  <input
                    id="edit-user-first_name"
                    value={editForm.first_name}
                    onChange={(e) => setEditForm({ ...editForm, first_name: e.target.value })}
                    maxLength={120}
                    aria-invalid={editNameErrors.first_name ? true : undefined}
                    aria-describedby={editNameErrors.first_name ? "edit-user-first_name-error" : undefined}
                    className="w-full text-sm px-3 py-2.5 rounded-lg border outline-none transition-colors focus:border-blue-400 focus:ring-2 focus:ring-blue-100"
                    style={{ borderColor: editNameErrors.first_name ? DANGER : LINE, color: INK }}
                  />
                  {editNameErrors.first_name && <p id="edit-user-first_name-error" role="alert" className="mt-1 text-xs" style={{ color: DANGER }}>{editNameErrors.first_name}</p>}
                </div>
                <div>
                  <label htmlFor="edit-user-last_name" className="block text-xs font-semibold mb-1.5" style={{ color: INK_SOFT }}>Last name</label>
                  <input
                    id="edit-user-last_name"
                    value={editForm.last_name}
                    onChange={(e) => setEditForm({ ...editForm, last_name: e.target.value })}
                    maxLength={120}
                    aria-invalid={editNameErrors.last_name ? true : undefined}
                    aria-describedby={editNameErrors.last_name ? "edit-user-last_name-error" : undefined}
                    className="w-full text-sm px-3 py-2.5 rounded-lg border outline-none transition-colors focus:border-blue-400 focus:ring-2 focus:ring-blue-100"
                    style={{ borderColor: editNameErrors.last_name ? DANGER : LINE, color: INK }}
                  />
                  {editNameErrors.last_name && <p id="edit-user-last_name-error" role="alert" className="mt-1 text-xs" style={{ color: DANGER }}>{editNameErrors.last_name}</p>}
                </div>
              </div>
              <div>
                <label htmlFor="edit-user-phone" className="block text-xs font-semibold mb-1.5" style={{ color: INK_SOFT }}>Phone</label>
                <input
                  id="edit-user-phone"
                  type="tel"
                  value={editForm.phone}
                  onChange={phoneInput((e) => setEditForm({ ...editForm, phone: e.target.value }))}
                  aria-invalid={editPhoneError ? true : undefined}
                  aria-describedby="edit-user-phone-note"
                  className="w-full text-sm px-3 py-2.5 rounded-lg border outline-none transition-colors focus:border-blue-400 focus:ring-2 focus:ring-blue-100"
                  style={{ borderColor: editPhoneError ? DANGER : LINE, color: INK }}
                />
                <p id="edit-user-phone-note" role={editPhoneError ? "alert" : undefined} className="mt-1 text-xs" style={{ color: editPhoneError ? DANGER : INK_FAINT }}>
                  {editPhoneError || PHONE_HINT}
                </p>
              </div>
              <div>
                <label className="block text-xs font-semibold mb-1.5" style={{ color: INK_SOFT }}>Role</label>
                <select
                  value={editForm.role}
                  onChange={(e) => setEditForm({ ...editForm, role: e.target.value })}
                  className="w-full text-sm px-3 py-2.5 rounded-lg border outline-none transition-colors focus:border-blue-400 focus:ring-2 focus:ring-blue-100 bg-white"
                  style={{ borderColor: LINE, color: INK }}
                >
                  {assignableRoles(approverStatus, editUser.role).map((r) => (
                    <option key={r} value={r}>{ROLE_LABELS[r]}</option>
                  ))}
                </select>
                <RoleDescriptions roles={assignableRoles(approverStatus, editUser.role)} selected={editForm.role} />
              </div>
              {editUser.id !== currentUser?.id && (
                <label className="flex items-center gap-2 text-sm" style={{ color: INK_SOFT }}>
                  <input
                    type="checkbox"
                    checked={editForm.is_active}
                    onChange={(e) => setEditForm({ ...editForm, is_active: e.target.checked })}
                    className="rounded"
                  />
                  Active
                </label>
              )}
            </div>
            <div className="flex justify-end gap-2.5 px-6 py-4 border-t max-sm:[&>*]:min-h-11 max-sm:[&>*]:flex-1" style={{ borderColor: LINE, background: "#FAFAFA" }}>
              <button
                className="px-4 py-2 rounded-lg text-sm font-medium border transition-colors hover:bg-slate-50"
                style={{ borderColor: LINE, color: INK_SOFT }}
                onClick={() => setEditUser(null)}
              >
                Cancel
              </button>
              <button
                className="px-4 py-2 rounded-lg text-sm font-semibold text-white transition-all disabled:opacity-50"
                style={{ background: PRIMARY }}
                onClick={submitEdit}
                disabled={submitting}
              >
                {submitting ? "Saving..." : "Save Changes"}
              </button>
            </div>
          </div>
        </div>
      )}

      {confirmAction && (
        <ConfirmDialog
          title={CONFIRM[confirmAction.action].title}
          message={CONFIRM[confirmAction.action].message(`${confirmAction.first_name} ${confirmAction.last_name}`, confirmAction.email)}
          confirmLabel={CONFIRM[confirmAction.action].label}
          busy={submitting}
          onConfirm={{ deactivate: doDeactivate, reactivate: doReactivate, revoke: doRevoke }[confirmAction.action]}
          onClose={() => setConfirmAction(null)}
        />
      )}
    </div>
  );
}
