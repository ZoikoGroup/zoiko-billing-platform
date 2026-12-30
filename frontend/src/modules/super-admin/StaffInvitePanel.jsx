import SmartReason from "../../components/SmartReason";
import React, { useEffect, useId, useRef } from "react";
import { X } from "lucide-react";

import { Button } from "../../components/billing-ui";
import { PLATFORM_ROLE_CONFLICTS, PLATFORM_ROLE_LABELS } from "../../config/roles";
import { APPROVAL_NOTE, INVITE_MIN_REASON, ROLE_GROUPS, ROLE_SHORT, domainHint, groupRoles, outsideAllowedDomains } from "./staffPageText";

/* Zoiko staff (24 Dec 2026): the invite form in a side panel. Esc closes it, Tab stays inside it and focus goes back to the
 * "Invite staff" button. The server decides everything (domains, conflicts, maker != checker); this only explains and blocks the
 * one combination it already knows is refused (Tax Reviewer + Tax Publisher). */
const FOCUSABLE = 'a[href], button:not([disabled]), textarea, input:not([disabled]), select, [tabindex]:not([tabindex="-1"])';
const ORDER = ROLE_GROUPS.flatMap((g) => g.roles);
const byFormOrder = (roles) => [...roles].sort((a, b) => (ORDER.indexOf(a) + 1 || 99) - (ORDER.indexOf(b) + 1 || 99));
const INPUT = "mt-1 block min-h-11 w-full rounded-lg border px-3 text-sm focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-600";

export function conflictsFor(roles, conflicts) {
  const list = conflicts?.length ? conflicts : PLATFORM_ROLE_CONFLICTS;
  return list.filter((c) => c.roles.every((r) => roles.includes(r)));
}

export default function StaffInvitePanel({ open, config, form, setForm, emailError, setEmailError, busy, error, staffMfa, onSubmit, onClose }) {
  const titleId = useId();
  const ref = useRef(null);
  const firstRef = useRef(null);

  useEffect(() => {
    if (!open) return undefined;
    const before = document.activeElement;
    firstRef.current?.focus();
    const onKey = (e) => {
      if (e.key === "Escape" && !busy) { e.stopPropagation(); onClose(); return; }
      if (e.key !== "Tab" || !ref.current) return;
      const els = [...ref.current.querySelectorAll(FOCUSABLE)];
      if (!els.length) return;
      const first = els[0], last = els[els.length - 1];
      if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last.focus(); }
      else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus(); }
    };
    document.addEventListener("keydown", onKey);
    return () => { document.removeEventListener("keydown", onKey); before?.focus?.(); };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open]);

  if (!open) return null;
  const allowed = config?.allowed_domains || [];
  const conflicts = conflictsFor(form.roles, config?.conflicts);
  const offDomain = outsideAllowedDomains(form.email, allowed);
  const reasonShort = form.reason.trim().length < INVITE_MIN_REASON;
  const toggle = (role) => setForm((f) => ({ ...f, roles: f.roles.includes(role) ? f.roles.filter((r) => r !== role) : [...f.roles, role] }));
  const canSubmit = !busy && conflicts.length === 0 && form.roles.length > 0 && !reasonShort;

  return (
    <div className="fixed inset-0 z-[100] flex justify-end bg-slate-900/40" onMouseDown={(e) => { if (e.target === e.currentTarget && !busy) onClose(); }}>
      <div ref={ref} role="dialog" aria-modal="true" aria-labelledby={titleId} data-testid="invite-panel"
             className="flex h-full w-full max-w-lg flex-col border-l border-slate-200 bg-white shadow-xl">
        <header className="flex items-start justify-between gap-3 border-b border-slate-200 p-4">
          <div className="min-w-0">
            <h2 id={titleId} className="text-lg font-semibold text-slate-900">Invite staff</h2>
            <p className="mt-0.5 text-sm text-slate-600">{APPROVAL_NOTE}</p>
          </div>
          <button type="button" onClick={onClose} disabled={busy} aria-label="Close invite panel"
                  className="inline-flex h-11 w-11 shrink-0 items-center justify-center rounded-lg text-slate-700 hover:bg-slate-100 focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-600">
            <X size={20} aria-hidden="true" />
          </button>
        </header>

        <form id="staff-invite-form" className="flex-1 space-y-5 overflow-y-auto p-4" onSubmit={(e) => { e.preventDefault(); if (canSubmit) onSubmit(); }}>
          <div className="grid gap-3 sm:grid-cols-2">
            <label className="text-sm font-medium text-slate-700">First name
              <input ref={firstRef} className={`${INPUT} border-slate-300`} value={form.first_name} autoComplete="off"
                     onChange={(e) => setForm({ ...form, first_name: e.target.value })} required /></label>
            <label className="text-sm font-medium text-slate-700">Last name
              <input className={`${INPUT} border-slate-300`} value={form.last_name} autoComplete="off"
                     onChange={(e) => setForm({ ...form, last_name: e.target.value })} required /></label>
          </div>
          <div>
            <label htmlFor="staff-invite-email" className="text-sm font-medium text-slate-700">Company email</label>
            <input type="email" id="staff-invite-email" autoComplete="off" value={form.email}
                   className={`${INPUT} ${emailError ? "border-red-600" : "border-slate-300"}`}
                   aria-invalid={emailError ? true : undefined}
                   aria-describedby={`staff-invite-email-hint${emailError ? " staff-invite-email-error" : ""}`}
                   onChange={(e) => { setForm({ ...form, email: e.target.value }); setEmailError(null); }} required />
            <p id="staff-invite-email-hint" className={`mt-1 text-xs ${offDomain ? "font-medium text-amber-800" : "text-slate-600"}`}>
              {offDomain ? `This domain is not on the allowed list. ${domainHint(allowed)}.` : `${domainHint(allowed)}.`}
            </p>
            {emailError ? <p id="staff-invite-email-error" role="alert" className="mt-1 text-xs font-medium text-red-700">{emailError}</p> : null}
          </div>

          <fieldset>
            <legend className="text-sm font-medium text-slate-700">Platform roles to grant</legend>
            <div className="mt-2 space-y-4">
              {groupRoles(config?.roles || []).map((g) => (
                <div key={g.key} role="group" aria-labelledby={`${titleId}-${g.key}`}>
                  <p id={`${titleId}-${g.key}`} className="text-xs font-semibold uppercase tracking-wide text-slate-500">{g.title}</p>
                  <ul className="mt-1 divide-y divide-slate-100 rounded-lg border border-slate-200">
                    {g.roles.map((r) => (
                      <li key={r}>
                        <label className="flex min-h-11 cursor-pointer items-start gap-3 px-3 py-2 hover:bg-slate-50">
                          <input type="checkbox" className="mt-0.5 h-5 w-5 shrink-0" checked={form.roles.includes(r)} onChange={() => toggle(r)}
                                 aria-labelledby={`${titleId}-${r}-name`} aria-describedby={`${titleId}-${r}-desc`} />
                          <span className="min-w-0">
                            <span id={`${titleId}-${r}-name`} className="block text-sm font-medium text-slate-900">{PLATFORM_ROLE_LABELS[r] || r}</span>
                            <span id={`${titleId}-${r}-desc`} className="block text-xs text-slate-600">{ROLE_SHORT[r] || ""}</span>
                          </span>
                        </label>
                      </li>
                    ))}
                  </ul>
                </div>
              ))}
            </div>
            {conflicts.map((c) => (
              <p key={c.roles.join("+")} role="alert" data-testid="role-conflict" className="mt-3 rounded-lg border border-red-200 bg-red-50 p-3 text-sm text-red-800">
                <span className="font-semibold">{byFormOrder(c.roles).map((r) => PLATFORM_ROLE_LABELS[r] || r).join(" and ")} can't be given to the same person. </span>
                {c.reason}
              </p>
            ))}
          </fieldset>

          <label className="block text-sm font-medium text-slate-700">Reason (kept in the audit log)
            <textarea rows={2} maxLength={500} className={`${INPUT} border-slate-300 py-2`} value={form.reason}
                      onChange={(e) => setForm({ ...form, reason: e.target.value })} required minLength={INVITE_MIN_REASON} /></label>
          <SmartReason ask={form.roles.length && !conflicts.length ? { staff: true, action: "request", type: "staff_invite", roles: [...form.roles].sort() } : null}
            value={form.reason} onPick={(reason) => setForm((f) => ({ ...f, reason }))} />
          {error ? <p role="alert" className="rounded-lg bg-red-50 p-3 text-sm text-red-800">{error}</p> : null}
        </form>

        <footer className="space-y-2 border-t border-slate-200 p-4">
          <p className="text-xs text-slate-600">
            {APPROVAL_NOTE}{staffMfa ? " They approve with MFA, and the new person sets up MFA on first sign-in." : ""}
          </p>
          <div className="flex flex-col-reverse gap-2 sm:flex-row sm:justify-end">
            <Button variant="secondary" className="min-h-11" onClick={onClose} disabled={busy}>Cancel</Button>
            <Button type="submit" form="staff-invite-form" variant="primary" className="min-h-11" disabled={!canSubmit} loading={busy}>Request invitation</Button>
          </div>
        </footer>
      </div>
    </div>
  );
}
