import React, { useEffect, useState } from "react";
import { Link } from "react-router-dom";

import { getApprovalReadiness } from "../../service/staffInviteService";
import { changeSummary, whoCanApprove } from "./roleChangeText";

/* "Why can't I approve?" (24 Dec 2026). Read-only: one tick or cross per rule the owner approval needs, with the fix in plain words.
 * The server is the authority; this only explains. It never shows the owner email setting, only whether it is set. */
// The server message already carries the fix for the other checks; only this one needs an extra line.
const FIX = {
  you_are_owner: "Sign in to the owner's Zoiko staff account.",
};

export function pendingHints(readiness, invites) {
  // Only an invite that is still waiting: a withdrawn, cancelled, rejected or expired one never produces the hint. `invites` is the
  // page's own, fresher list: an invite it shows as no longer pending (withdrawn a moment ago) wins over an older readiness answer.
  const current = new Map((invites || []).map((i) => [i.id, i.status]));
  return (readiness?.pending_invites || [])
    .filter((p) => p.gives_platform_administrator && (p.status === undefined || p.status === "pending") && !p.expired)
    .filter((p) => !current.has(p.id) || current.get(p.id) === "pending")
    .map((p) => `${p.name ? `${p.name} (${p.email})` : p.email} can approve this once their invite is accepted and they have Platform Administrator.`);
}

// Held grants of sensitive platform roles (24 Dec 2026) and who can decide each one.
export function roleChangeLines(readiness) {
  return (readiness?.pending_role_changes || []).map((c) => ({
    id: c.id,
    text: `Role change for ${c.target_email} (${changeSummary(c)}): ${
      c.you_can_decide ? "you can approve it" : c.requested_by_you ? `you proposed it; ${whoCanApprove(c.approvers)}` : whoCanApprove(c.approvers)}.`,
  }));
}

function RoleChangeList({ lines }) {
  if (!lines.length) return null;
  return (
    <ul className="mt-2 space-y-1 text-xs text-slate-800" data-testid="pending-role-changes">
      {lines.map((l) => <li key={l.id}><span className="font-semibold text-amber-900">Pending approval: </span>{l.text}</li>)}
    </ul>
  );
}

// compact: the Zoiko staff page's one-line card ("✓ x can approve your requests", owner route collapsed).
// refreshKey: change it after a withdraw / approve / reject so the card is asked again instead of showing a stale answer.
export default function ApprovalReadinessPanel({ compact = false, invites, refreshKey = 0 }) {
  const [data, setData] = useState(null);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    let live = true;
    (async () => {
      try { const r = await getApprovalReadiness(); if (live) { setData(r); setFailed(false); } } catch { if (live) setFailed(true); }
    })();
    return () => { live = false; };
  }, [refreshKey]);

  if (failed) return <p className="text-xs text-slate-500">Could not check approval readiness just now.</p>;
  if (!data) return null;
  const others = Array.isArray(data.other_active_platform_admins) ? data.other_active_platform_admins : [];
  const allOk = data.can_approve_own_items === true;
  const hints = pendingHints(data, invites);
  // The "owner approval is off" line was said twice (switch + owner); say it once.
  const ownerOff = data.owner_email_configured === false;
  const checks = (data.checks || []).filter((c) => !(ownerOff && c.key === "you_are_owner"));
  const answered = others.length > 0;

  if (compact && answered) {
    return (
      <section aria-labelledby="approval-readiness-title" data-testid="approval-readiness"
               className="rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-2.5">
        <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-1">
          <h2 id="approval-readiness-title" className="sr-only">Who can approve</h2>
          <ul className="min-w-0 space-y-0.5" data-testid="approvers">
            {others.map((o) => (
              <li key={o.email} className="break-words text-sm font-medium text-emerald-900">
                <span aria-hidden="true" className="font-bold">✓ </span>{o.label || o.email} can approve your requests
              </li>
            ))}
          </ul>
          <details className="text-sm" data-testid="self-approval">
            <summary className="flex min-h-11 cursor-pointer items-center font-medium text-emerald-900 underline-offset-2 hover:underline">Owner route</summary>
            <ul className="mb-2 mt-1 space-y-1">
              {checks.map((c) => (
                <li key={c.key} data-testid={`readiness-${c.key}`} data-ok={c.ok ? "true" : "false"} className="text-xs text-slate-800">
                  <span aria-hidden="true">{c.off_by_setting ? "– " : c.ok ? "✓ " : "✗ "}</span>
                  <span className="sr-only">{c.off_by_setting ? "Switched off by a server setting:" : c.ok ? "Passed:" : "Not met:"}</span>{c.message}
                </li>
              ))}
            </ul>
          </details>
        </div>
        {hints.length ? <ul className="mt-1 space-y-1 text-xs text-slate-700" data-testid="pending-hints">{hints.map((h) => <li key={h}>{h}</li>)}</ul> : null}
        <RoleChangeList lines={roleChangeLines(data)} />
      </section>
    );
  }

  return (
    <section aria-labelledby="approval-readiness-title" data-testid="approval-readiness"
             className={`rounded-xl border p-4 ${answered || allOk ? "border-emerald-200 bg-emerald-50" : "border-slate-200 bg-white"}`}>
      <h2 id="approval-readiness-title" className="text-sm font-bold text-slate-900">{answered ? "Who can approve" : allOk ? "You can approve your own items" : "Why can't I approve?"}</h2>
      {answered ? (
        <ul className="mt-1 space-y-0.5" data-testid="approvers">
          {others.map((o) => (
            <li key={o.email} className="text-sm font-semibold text-emerald-900"><span aria-hidden="true">✓ </span><span className="sr-only">Can approve: </span>{o.label || o.email} can approve this.</li>
          ))}
        </ul>
      ) : allOk ? (
        <p className="mt-1 text-sm text-emerald-900">You are the only Platform Administrator. Approve this yourself? Use "Approve it myself": you give a reason and an MFA code, and it is recorded in the audit log.</p>
      ) : (
        <p className="mt-1 text-sm text-slate-700">No other active Platform Administrator can approve this yet. Approving your own invite or role change needs all of these.</p>
      )}
      <details className="mt-3 rounded-lg border border-slate-200 bg-white/70 px-3 py-2" data-testid="self-approval" open={!answered && !allOk}>
        <summary className="cursor-pointer text-sm font-semibold text-slate-800">Self-approval (owner route)</summary>
        <p className="mt-1 text-xs text-slate-600">Approving your own invite or role change needs all of these.</p>
        <ul className="mt-2 space-y-2">
          {checks.map((c) => (
            <li key={c.key} data-testid={`readiness-${c.key}`} data-ok={c.ok ? "true" : "false"} className="flex gap-2 text-sm">
              <span aria-hidden="true" className={c.off_by_setting ? "font-bold text-slate-500" : c.ok ? "font-bold text-emerald-700" : "font-bold text-red-700"}>{c.off_by_setting ? "–" : c.ok ? "✓" : "✗"}</span>
              <span className="sr-only">{c.off_by_setting ? "Switched off by a server setting:" : c.ok ? "Passed:" : "Not met:"}</span>
              <span className="text-slate-800">
                {c.message}
                {!c.ok && FIX[c.key] ? <span className="block text-xs text-slate-600">{FIX[c.key]}</span> : null}
                {!c.ok && c.key === "mfa_enrolled" ? <Link to="/auth/mfa-required" className="mt-0.5 block text-xs font-semibold text-sky-700 underline">Set up MFA</Link> : null}
              </span>
            </li>
          ))}
        </ul>
      </details>
      {hints.length ? <ul className="mt-2 space-y-1 text-xs text-slate-700" data-testid="pending-hints">{hints.map((h) => <li key={h}>{h}</li>)}</ul> : null}
      <RoleChangeList lines={roleChangeLines(data)} />
    </section>
  );
}
