import React, { useId, useState } from "react";

import { PLATFORM_ROLE_LABELS } from "../../config/roles";
import { groupRoles } from "./staffPageText";

/* A staff member's roles (28 Dec 2026, item 52): grouped as in the invite panel, always in the same order, at most three chips,
 * then "+N more" which opens the full list in place. */
export const MAX_CHIPS = 3;

export default function StaffRoleChips({ roles = [], who }) {
  const [open, setOpen] = useState(false);
  const listId = useId();
  if (!roles.length) return <span className="text-xs text-slate-600">No platform role</span>;
  let left = open ? Infinity : MAX_CHIPS;
  const shown = groupRoles(roles).map((g) => { const part = g.roles.slice(0, left); left -= part.length; return { ...g, roles: part }; })
    .filter((g) => g.roles.length);
  const hidden = roles.length - MAX_CHIPS;
  return (
    <div className="space-y-1.5">
      <dl id={listId} aria-label={who ? `Platform roles of ${who}` : "Platform roles"} className="space-y-1.5">
        {shown.map((g) => (
          <div key={g.key} className="flex flex-wrap items-baseline gap-1">
            <dt className="mr-0.5 text-[11px] font-semibold text-slate-600">{g.title}</dt>
            {g.roles.map((r) => (
              <dd key={r} data-role-chip={r} className="rounded-md bg-slate-100 px-2 py-0.5 text-xs font-medium text-slate-800">{PLATFORM_ROLE_LABELS[r] || r}</dd>
            ))}
          </div>
        ))}
      </dl>
      {hidden > 0 ? (
        <button type="button" onClick={() => setOpen((v) => !v)} aria-expanded={open} aria-controls={listId}
          aria-label={open ? `Show fewer roles${who ? ` of ${who}` : ""}` : `+${hidden} more roles${who ? ` of ${who}` : ""}`}
          className="inline-flex min-h-6 items-center rounded-md bg-white px-2 py-0.5 text-xs font-semibold text-blue-800 ring-1 ring-inset ring-blue-200 hover:bg-blue-50 focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-600">
          {open ? "Show less" : `+${hidden} more`}
        </button>
      ) : null}
    </div>
  );
}
