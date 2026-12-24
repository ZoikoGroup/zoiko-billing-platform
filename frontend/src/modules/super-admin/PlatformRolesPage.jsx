import React, { useCallback, useEffect, useRef, useState } from "react";
import { Lock, X } from "lucide-react";
import { Navigate, useSearchParams } from "react-router-dom";

import { getStoredUser } from "../../api/client";
import { PageHeader, Button } from "../../components/billing-ui";
import { ErrorState, Spinner } from "../../components/billing-shared";
import {
  PLATFORM_ROLE_DESCRIPTIONS, PLATFORM_ROLE_LABELS, RELEASE_GATES, SELF_ASSIGN_REFUSED_ROLES, SENSITIVE_PLATFORM_ROLES, TAX_PLATFORM_ROLES, canManagePlatformRoles,
  conflictingRolesOf, platformRolesOf,
} from "../../config/roles";
import { getPlatformRole, listPlatformUsers, setPlatformRoles } from "../../service/platformRoleService";
import { useStepUp } from "../tax-control-center/shared";
import ApprovalReadinessPanel from "./ApprovalReadinessPanel";
import OwnerSelfApprovalDialog from "./OwnerSelfApprovalDialog";

/* Platform Roles (R2-1): a platform administrator sets a Super Admin's platform
 * role. Every PlatformRole value is listed with a plain-language description.
 * release_signatory also gets the G1-G8 checklist of gates that person may sign.
 * Shown only when the caller holds platform_role.manage (platform_administrator);
 * the backend enforces it, plus MFA step-up for the tax roles, no self-assignment
 * of them, and the last-tenant-tax-approver protection. */

function NoAccess() {
  return (
    <div className="mx-auto max-w-xl rounded-xl border border-slate-200 bg-white p-6 text-center" role="alert">
      <Lock className="mx-auto mb-3 h-8 w-8 text-slate-500" aria-hidden="true" />
      <h1 className="text-lg font-bold text-slate-900">No access to Platform Roles</h1>
      <p className="mt-2 text-sm text-slate-600">This page is for platform administrators.</p>
    </div>
  );
}

// Every role a user holds: the list when the API sends it, else the single primary role.
const heldOf = (t) => (Array.isArray(t.platform_roles) && t.platform_roles.length ? t.platform_roles : t.platform_role ? [t.platform_role] : []);

const errText = (err, fallback) => err?.detail || err?.message || fallback;

function RoleEditor({ target, onSaved, onClose }) {
  const [roles, setRoles] = useState(heldOf(target));
  const [gates, setGates] = useState([]);
  const [reason, setReason] = useState("");
  const [info, setInfo] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const [done, setDone] = useState(null);
  const stepUp = useStepUp();
  const titleRef = useRef(null);
  const sectionRef = useRef(null);

  // Opening the editor moves focus to its heading so keyboard and screen reader users land in it (2.4.3).
  useEffect(() => { titleRef.current?.focus(); }, [target.id]);

  useEffect(() => {
    let live = true;
    setRoles(heldOf(target));
    setReason(""); setError(null); setDone(null);
    getPlatformRole(target.id).then((r) => {
      if (!live) return;
      setInfo(r);
      setGates(r?.gates || []);
    }).catch((err) => live && setError(errText(err, "Could not load this user's role.")));
    return () => { live = false; };
  }, [target.id, target.platform_role, (target.platform_roles || []).join(",")]);

  const isSelf = getStoredUser()?.id === target.id;
  const held = heldOf(target);
  const changedRoles = [...roles.filter((r) => !held.includes(r)), ...held.filter((r) => !roles.includes(r))];
  const needsMfa = changedRoles.some((r) => SENSITIVE_PLATFORM_ROLES.includes(r));
  // Owner bootstrap: the owner, while the only Platform Administrator, may give themselves a NON-tax role after a confirmation.
  const ownerMay = isSelf && info?.owner_bootstrap_available === true;
  const refusedForSelf = (r) => SELF_ASSIGN_REFUSED_ROLES.includes(r) && !(ownerMay && !TAX_PLATFORM_ROLES.includes(r));
  const addedSensitive = roles.filter((r) => !held.includes(r) && refusedForSelf(r));
  const selfBlocked = isSelf && addedSensitive.length > 0;
  const selfLocked = (r) => isSelf && !held.includes(r) && refusedForSelf(r);      // not offered: you cannot give it to yourself
  const ownerNeeded = ownerMay && roles.some((r) => !held.includes(r) && SELF_ASSIGN_REFUSED_ROLES.includes(r));
  const conflicts = conflictingRolesOf(roles, info?.role_conflicts?.map((c) => ({ roles: c.roles, reason: c.reason })));
  const signatory = roles.includes("release_signatory");
  const unchanged = changedRoles.length === 0
    && (!signatory || [...gates].sort().join() === [...(info?.gates || [])].sort().join());

  const toggleRole = (r) => setRoles((cur) => (cur.includes(r) ? cur.filter((x) => x !== r) : [...cur, r]));

  const toggleGate = (g) => setGates((cur) => (cur.includes(g) ? cur.filter((x) => x !== g) : [...cur, g]));

  const [ownerOpen, setOwnerOpen] = useState(false);
  const save = async (owner) => {
    setOwnerOpen(false);
    setBusy(true); setError(null); setDone(null);
    try {
      const body = { reason: (owner?.reason || reason).trim() || undefined, ...(owner ? { owner_self_approve: true } : {}) };
      if (signatory) body.gates = gates;
      const result = await stepUp.run((factor) => setPlatformRoles(target.id, roles, { ...body, ...factor }));
      if (result) {
        setDone(result.message || "Platform roles saved.");
        await onSaved();
      }
    } catch (err) {
      setError(errText(err, "Could not save the platform role."));
    } finally {
      setBusy(false);
    }
  };

  // Escape closes the editor, but not while a save is running, and not for
  // keys pressed inside the MFA dialog (rendered in a portal, so its events
  // reach this handler through React without being inside this section).
  const onKeyDown = (e) => {
    if (e.key === "Escape" && !busy && sectionRef.current?.contains(e.target)) {
      e.stopPropagation();
      onClose();
    }
  };

  return (
    <section ref={sectionRef} onKeyDown={onKeyDown} aria-labelledby="role-editor-title"
             className="space-y-4 rounded-xl border border-slate-200 bg-white p-4">
      <div className="flex items-start justify-between gap-3">
        <h2 id="role-editor-title" ref={titleRef} tabIndex={-1} className="text-base font-semibold text-slate-900 focus:outline-none">
          Platform roles for {target.email}
        </h2>
        <button type="button" onClick={onClose} disabled={busy} aria-label="Close role editor"
                className="-m-1 rounded-lg p-1 text-slate-500 transition hover:bg-slate-100 hover:text-slate-800 focus:outline-none focus-visible:ring-2 focus-visible:ring-brand/50 disabled:opacity-50">
          <X className="h-5 w-5" aria-hidden="true" />
        </button>
      </div>
      {error ? <p role="alert" className="rounded-lg bg-red-50 p-3 text-sm text-red-800">{String(error)}</p> : null}
      {done ? <p role="status" className="rounded-lg bg-green-50 p-3 text-sm text-green-800">{done}</p> : null}
      {info && info.pending_tenant_proposals > 0 && held.includes("tenant_tax_approver")
        && info.other_active_tenant_tax_approvers === 0 ? (
          <p className="rounded-lg bg-amber-50 p-3 text-sm text-amber-900">
            This is the last active tenant tax approver and {info.pending_tenant_proposals} tenant tax proposal(s) are
            waiting. The role cannot be removed until another approver is assigned or the proposals are decided.
          </p>
        ) : null}
      <fieldset>
        <legend className="mb-1 text-sm font-medium text-slate-700">Roles</legend>
        <p className="mb-2 text-xs text-slate-500">
          Tick every role this person should hold; they get the powers of all of them. A role that conflicts with one you
          ticked is turned off and says why. Nobody approves or publishes their own item, whatever roles they hold.
        </p>
        <div className="space-y-2">
          {Object.keys(PLATFORM_ROLE_LABELS).map((r) => {
            const clash = conflicts[r];
            return (
              <label key={r} className={`flex min-h-11 items-start gap-3 rounded-lg border border-slate-200 p-3 ${clash ? "cursor-not-allowed bg-slate-50 opacity-80" : "cursor-pointer"}`}>
                <input type="checkbox" name="platform-role" value={r} checked={roles.includes(r)}
                       disabled={(Boolean(clash) && !roles.includes(r)) || selfLocked(r)}
                       onChange={() => toggleRole(r)} className="mt-1"
                       aria-describedby={clash ? `conflict-${r}` : selfLocked(r) ? `self-${r}` : undefined} />
                <span>
                  <span className="block text-sm font-semibold text-slate-900">{PLATFORM_ROLE_LABELS[r]}</span>
                  <span className="block text-sm text-slate-600">{PLATFORM_ROLE_DESCRIPTIONS[r]}</span>
                  {clash ? (
                    <span id={`conflict-${r}`} className="mt-1 block text-xs text-amber-800">
                      Not available with {PLATFORM_ROLE_LABELS[clash.with]}. {clash.reason}
                    </span>
                  ) : null}
                  {selfLocked(r) ? (
                    <span id={`self-${r}`} className="mt-1 block text-xs text-amber-800">You cannot give yourself this role. Another platform administrator must assign it.</span>
                  ) : null}
                </span>
              </label>
            );
          })}
        </div>
      </fieldset>
      {signatory ? (
        <fieldset>
          <legend className="mb-2 text-sm font-medium text-slate-700">Gates this person may sign</legend>
          <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
            {RELEASE_GATES.map(([g, name]) => (
              <label key={g} className="flex min-h-11 items-center gap-2 rounded-lg border border-slate-200 p-2 text-sm">
                <input type="checkbox" checked={gates.includes(g)} onChange={() => toggleGate(g)} />
                <span>{g} {name}</span>
              </label>
            ))}
          </div>
          <p className="mt-2 text-xs text-slate-500">
            The G8 signer must be a different person from every other gate's signer on a release scope.
          </p>
        </fieldset>
      ) : null}
      <div>
        <label htmlFor="role-reason" className="mb-1 block text-sm font-medium text-slate-700">Reason (kept in the audit log)</label>
        <input id="role-reason" className="w-full rounded-lg border border-slate-300 p-2 text-sm" maxLength={500}
               value={reason} onChange={(e) => setReason(e.target.value)} />
      </div>
      {selfBlocked ? (
        <p className="text-sm text-amber-800">You cannot give yourself a tax, release, security or administrator role; another platform administrator must do it.</p>
      ) : null}
      {needsMfa ? <p className="text-xs text-slate-500">Changing a tax role needs a fresh MFA code; you will be asked on save.</p> : null}
      <div className="flex flex-wrap items-center gap-2">
        <Button variant="primary" onClick={() => (ownerNeeded ? setOwnerOpen(true) : save())} disabled={busy || roles.length === 0 || unchanged || selfBlocked}>
          {busy ? "Saving" : "Save platform roles"}
        </Button>
        {/* Discards any unsaved selection; after a save there is nothing to discard. */}
        <Button variant="secondary" onClick={onClose} disabled={busy}>
          {done ? "Close" : "Cancel"}
        </Button>
      </div>
      <OwnerSelfApprovalDialog open={ownerOpen} busy={busy} what={`Your own platform roles: ${roles.map((r) => PLATFORM_ROLE_LABELS[r] || r).join(", ")}`}
        onCancel={() => setOwnerOpen(false)} onConfirm={(why) => save({ reason: why })} />
      {stepUp.modal}
    </section>
  );
}

export default function PlatformRolesPage() {
  const user = getStoredUser();
  const [users, setUsers] = useState([]);
  const [selected, setSelected] = useState(null);
  const [error, setError] = useState(null);
  const [loading, setLoading] = useState(true);
  const allowed = canManagePlatformRoles(platformRolesOf(user));
  // ?user=<id>: opened from Zoiko staff's "Edit roles", so that person's editor is open straight away.
  const [params] = useSearchParams();
  const wanted = Number(params.get("user")) || null;

  const load = useCallback(async () => {
    setLoading(true); setError(null);
    try {
      const res = await listPlatformUsers();
      const list = (res?.users || []).filter((u) => u.role === "super_admin");
      setUsers(list);
      if (wanted && list.some((u) => u.id === wanted)) setSelected((cur) => cur ?? wanted);
    } catch (err) {
      setError(errText(err, "Could not load platform users."));
    } finally {
      setLoading(false);
    }
  }, [wanted]);

  useEffect(() => { if (allowed) load(); }, [allowed, load]);

  if (!user) return <Navigate to="/login" replace />;
  if (!allowed) return <NoAccess />;
  const current = users.find((u) => u.id === selected) || null;

  // Closing returns keyboard focus to the row's Change role button (2.4.3).
  const closeEditor = () => {
    const id = selected;
    setSelected(null);
    requestAnimationFrame(() => {
      document.querySelector(`[data-role-row="${id}"] button`)?.focus();
    });
  };

  return (
    <div className="space-y-6">
      <PageHeader title="Platform Roles" description="Set what each Super Admin may do. Tax roles need MFA and cannot be given to yourself." />
      <ApprovalReadinessPanel />
      {error ? <ErrorState message={String(error)} onRetry={load} /> : null}
      {loading ? <Spinner /> : (
        <div className="overflow-x-auto rounded-xl border border-slate-200 bg-white" tabIndex={0} role="region" aria-label="Super Admin accounts (scrollable)">
          <table className="min-w-full text-sm">
            <caption className="sr-only">Super Admin accounts and their platform roles</caption>
            <thead className="text-left text-xs uppercase text-slate-500">
              <tr>
                <th scope="col" className="p-3">User</th>
                <th scope="col" className="p-3">Platform roles</th>
                <th scope="col" className="p-3"><span className="sr-only">Actions</span></th>
              </tr>
            </thead>
            <tbody>
              {users.length === 0 ? (
                <tr><td colSpan={3} className="p-4 text-slate-500">No Super Admin accounts.</td></tr>
              ) : users.map((u) => (
                <tr key={u.id} data-role-row={u.id}
                    className={`border-t border-slate-100 ${u.id === selected ? "bg-blue-50/60" : ""}`}
                    aria-current={u.id === selected ? "true" : undefined}>
                  <td className="p-3">{u.email}</td>
                  <td className="p-3">
                    {(() => {
                      const all = heldOf(u);
                      return all.length ? all.map((r) => PLATFORM_ROLE_LABELS[r] || r).join(", ") : "None (no access)";
                    })()}
                  </td>
                  <td className="p-3">
                    <Button size="sm" variant="secondary" aria-label={`Change platform role for ${u.email}`}
                            onClick={() => setSelected(u.id)} disabled={u.id === selected}>
                      {u.id === selected ? "Editing" : "Change role"}
                    </Button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {current ? <RoleEditor target={current} onSaved={load} onClose={closeEditor} /> : null}
    </div>
  );
}
