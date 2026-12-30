import { useEffect, useId, useRef, useState } from "react";

import { ROLE_DESCRIPTIONS, ROLE_LABELS } from "../config/roles";

const TONE = {
  org_admin: "border-violet-300 bg-violet-100 text-violet-900 dark:border-violet-700 dark:bg-violet-950 dark:text-violet-100",
  billing_admin: "border-blue-300 bg-blue-100 text-blue-900 dark:border-blue-700 dark:bg-blue-950 dark:text-blue-100",
  finance_approver: "border-emerald-300 bg-emerald-100 text-emerald-900 dark:border-emerald-700 dark:bg-emerald-950 dark:text-emerald-100",
  auditor: "border-amber-300 bg-amber-100 text-amber-900 dark:border-amber-700 dark:bg-amber-950 dark:text-amber-100",
};

/** Item 337: a person's role in its own colour (the name is always there too). What the role can do shows on hover, on focus and on
 *  a tap; Esc closes it. Drawn at a fixed place, so a table that scrolls sideways can't cut it off. */
export default function RoleChip({ role }) {
  const id = useId();
  const ref = useRef(null);
  const [at, setAt] = useState(null);
  const words = ROLE_DESCRIPTIONS[role];
  const label = role === "org_admin" ? "Org Admin" : ROLE_LABELS[role] || role;
  const show = () => {
    const r = ref.current?.getBoundingClientRect();
    if (r) setAt({ left: Math.max(8, Math.min(r.left, window.innerWidth - 296)), top: r.bottom + 6 });
  };
  const hide = () => setAt(null);
  useEffect(() => {
    if (!at) return undefined;
    const key = (e) => { if (e.key === "Escape") hide(); };
    window.addEventListener("scroll", hide, true);
    document.addEventListener("keydown", key);
    return () => { window.removeEventListener("scroll", hide, true); document.removeEventListener("keydown", key); };
  }, [at]);
  const cls = `inline-flex items-center whitespace-nowrap rounded-full border px-2.5 py-1 text-xs font-semibold ${TONE[role] || "border-slate-300 bg-slate-100 text-slate-800"}`;
  if (!words) return <span className={cls}>{label}</span>;
  return (
    <>
      <button ref={ref} type="button" data-role={role} aria-describedby={id} onMouseEnter={show} onMouseLeave={hide} onFocus={show} onBlur={hide} onClick={show}
        className={`${cls} cursor-help focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-600`}>{label}</button>
      <span id={id} role="tooltip" hidden={!at} style={at ? { position: "fixed", left: at.left, top: at.top, maxWidth: 288 } : undefined}
        className="pointer-events-none z-[120] rounded-lg bg-slate-900 px-3 py-2 text-left text-xs font-medium leading-relaxed text-white shadow-lg">{words}</span>
    </>
  );
}
