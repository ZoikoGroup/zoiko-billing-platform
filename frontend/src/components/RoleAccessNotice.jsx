import { useEffect, useState } from "react";
import { Lock } from "lucide-react";
import { Link } from "react-router-dom";

import { getStoredUser } from "../api/client";
import { PLATFORM_ROLE_LABELS, SELF_ASSIGN_REFUSED_ROLES, canManagePlatformRoles, platformRolesOf } from "../config/roles";
import { listRoleHolders } from "../service/platformRoleService";

/* What a Super Admin page shows to a staff member whose platform roles do not open it (item 115): the roles that do, who
 * holds each one now, and what to do next. It explains the page's own check and changes nothing: pass the same `roles`
 * the check uses. `heading` is "h2" where the page already has its own title. Someone who may grant roles gets a link to Platform Roles; everyone else is told whom to ask. */
const label = (role) => PLATFORM_ROLE_LABELS[role] || role;
const listOf = (names, word) => (names.length < 2 ? names.join("") : `${names.slice(0, -1).join(", ")} ${word} ${names.at(-1)}`);

export default function RoleAccessNotice({ title, roles, heading: Heading = "h1", className = "" }) {
  const [holders, setHolders] = useState({ status: "loading", byRole: {} });
  const key = roles.join(",");
  useEffect(() => {
    let alive = true;
    setHolders({ status: "loading", byRole: {} });
    Promise.resolve().then(() => listRoleHolders(key.split(",")))
      .then((d) => alive && setHolders({ status: "ready", byRole: Object.fromEntries(d.roles.map((r) => [r.role, r.holders])) }))
      .catch(() => alive && setHolders({ status: "failed", byRole: {} }));
    return () => { alive = false; };
  }, [key]);

  const mine = platformRolesOf(getStoredUser());
  const canGrant = canManagePlatformRoles(mine);
  const notToSelf = roles.filter((r) => SELF_ASSIGN_REFUSED_ROLES.includes(r)).map(label);
  const muted = "text-sm text-slate-600 dark:text-slate-400";
  return (
    <section aria-label={`Access to ${title}`}
      className={`mx-auto max-w-xl rounded-2xl border border-slate-200 bg-white p-5 dark:border-slate-700 dark:bg-slate-900 ${className}`}>
      <div role="alert" className="text-center">
        <Lock className="mx-auto mb-3 h-8 w-8 text-slate-500" aria-hidden="true" />
        <Heading className="text-lg font-bold text-slate-900 dark:text-slate-100">No access to {title}</Heading>
        <p className={`mt-2 ${muted}`}>
          {roles.length === 1 ? "You need this platform role to open it:" : "You need one of these platform roles to open it:"}
        </p>
      </div>
      <dl className="mt-4 divide-y divide-slate-200 border-y border-slate-200 dark:divide-slate-700 dark:border-slate-700">
        {roles.map((role) => (
          <div key={role} className="grid gap-1 py-2 sm:grid-cols-[11rem_1fr] sm:gap-4">
            <dt className="text-sm font-semibold text-slate-900 dark:text-slate-100">{label(role)}</dt>
            <dd className={`min-w-0 break-words ${muted}`}><Holders status={holders.status} names={holders.byRole[role]} /></dd>
          </div>
        ))}
      </dl>
      <p className={`mt-4 ${muted}`}>{mine.length ? `You hold: ${mine.map(label).join(", ")}.` : "You don't hold any platform role yet."}</p>
      {canGrant ? (
        <p className={`mt-2 ${muted}`}>
          Platform Administrator doesn't include {roles.length === 1 ? "this role" : "these roles"}. Roles are granted in{" "}
          <Link to="/super-admin/platform-roles" className="font-semibold text-blue-700 underline underline-offset-2 hover:text-blue-800 focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-600 dark:text-blue-300">Platform Roles</Link>.
          {notToSelf.length > 0 && ` You can't give yourself ${listOf(notToSelf, "or")}.`}
        </p>
      ) : (
        <p className={`mt-2 ${muted}`}>If you need this page, ask a Platform Administrator to grant you {roles.length === 1 ? "the role" : "one of them"}.</p>
      )}
    </section>
  );
}

function Holders({ status, names }) {
  if (status === "loading") return "Checking who holds it…";
  if (status === "failed" || !names) return "Couldn't check who holds it.";
  if (!names.length) return "Nobody holds this role yet.";
  return <ul className="space-y-0.5">{names.map((n) => <li key={n}>{n}</li>)}</ul>;
}
