/**
 * components/executive-summary.jsx
 * ---------------------------------
 * ExecutiveSummary is its own module so pages that only need the insight strip
 * (billing-shared.jsx is imported by 100+ pages) do not load the rest of
 * billing-ui, which re-exports it. Kept recharts-free by design.
 */

import { Link } from "react-router-dom";
import { Activity, AlertTriangle, ChevronRight, TrendingUp } from "lucide-react";

import { getStoredUser } from "../api/client";
import { mayFollowLink } from "../config/roles";

const INSIGHT_TONES = {
  up: "bg-emerald-50 border-emerald-200 text-emerald-800 dark:bg-emerald-950 dark:border-emerald-800 dark:text-emerald-200",
  down: "bg-red-50 border-red-200 text-red-800 dark:bg-red-950 dark:border-red-800 dark:text-red-200",
  neutral: "bg-slate-50 border-slate-200 text-slate-700 dark:bg-slate-800 dark:border-slate-600 dark:text-slate-200",
  warning: "bg-amber-50 border-amber-200 text-amber-800 dark:bg-amber-950 dark:border-amber-800 dark:text-amber-200",
};
const TONE_ICONS = { up: TrendingUp, down: AlertTriangle, warning: AlertTriangle, neutral: Activity };

export function ExecutiveSummary({ items = [], className = "" }) {
  if (!items.length) return null;
  const role = getStoredUser()?.role;
  return (
    <section aria-label="Key insights" className={`rounded-3xl border border-slate-200 bg-white p-4 sm:p-5 shadow-[0_4px_20px_rgba(0,0,0,0.02)] ${className}`}>
      <div className="flex flex-wrap items-center gap-2.5">
        {items.map((item) => {
          const Icon = item.icon || TONE_ICONS[item.tone] || Activity;
          const linked = item.href && mayFollowLink(role, item.href);
          // Long insights wrap inside the pill instead of running off screen.
          const pill = `inline-flex max-w-full items-center gap-2 rounded-2xl border px-3.5 py-1.5 text-xs font-semibold ${INSIGHT_TONES[item.tone] || INSIGHT_TONES.neutral}`;
          const inside = <><Icon size={14} className="shrink-0" aria-hidden="true" /><span>{item.text}</span></>;
          return linked ? (
            <Link key={item.text} to={item.href} className={`${pill} underline-offset-2 hover:underline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-blue-600`}>
              {inside}<ChevronRight size={14} className="shrink-0" aria-hidden="true" />
            </Link>
          ) : <span key={item.text} className={pill}>{inside}</span>;
        })}
      </div>
    </section>
  );
}
