import { useId } from "react";
import { Link } from "react-router-dom";
import { AlertCircle, Check, CheckCircle2, Circle, Clock, RotateCw } from "lucide-react";
import HelpTip from "./HelpTip";

/* Small, calm building blocks for SaaS-style dashboards (24 Dec 2026): StatCard, StatusPill, StepTrack, EmptyState, Skeleton.
 * Presentation only: they show what they are given and never compute or invent a value. Re-exported from billing-ui so
 * Approvals, Accounting export and Payout reconciliation can reuse them. Text on white stays slate-600 or darker (>= 4.5:1). */

export function Skeleton({ className = "" }) {
  return <span aria-hidden="true" className={`block animate-pulse rounded-md bg-slate-200 dark:bg-slate-700 ${className}`} />;
}

const PILL = {
  // green ready, amber something to do, red blocked, neutral optional or not started, blue in progress
  neutral: "bg-slate-100 text-slate-700 ring-slate-200 dark:bg-slate-800 dark:text-slate-200 dark:ring-slate-600",
  blue: "bg-blue-50 text-blue-800 ring-blue-200 dark:bg-blue-950 dark:text-blue-200 dark:ring-blue-800",
  green: "bg-emerald-50 text-emerald-800 ring-emerald-200 dark:bg-emerald-950 dark:text-emerald-200 dark:ring-emerald-800",
  amber: "bg-amber-50 text-amber-900 ring-amber-200 dark:bg-amber-950 dark:text-amber-200 dark:ring-amber-800",
  red: "bg-red-50 text-red-800 ring-red-200 dark:bg-red-950 dark:text-red-200 dark:ring-red-800",
};

export function StatusPill({ tone = "neutral", icon: Icon, children, title, className = "", ...rest }) {
  return (
    <span title={title} className={`inline-flex items-center gap-1 rounded-full px-2.5 py-0.5 text-xs font-semibold ring-1 ring-inset ${PILL[tone] || PILL.neutral} ${className}`} {...rest}>
      {Icon ? <Icon size={12} aria-hidden="true" /> : null}
      {children}
    </span>
  );
}

/** One figure. `help` explains it on hover or a tap; `to` makes the figure a link to its list. `loading` shows a skeleton, `error` a small inline message with a retry button; neither breaks the page. */
// The chip's colour says what the figure is: brand for money, red for something overdue. Only used with an icon.
const CHIP = {
  brand: "bg-brand-100 text-brand-600 dark:bg-slate-800 dark:text-brand-300",
  cyan: "bg-brand-cyan/15 text-brand-cyan-strong dark:bg-slate-800 dark:text-brand-300",
  navy: "bg-brand-navy/10 text-brand-navy dark:bg-slate-800 dark:text-slate-200",
  green: "bg-emerald-50 text-emerald-700 dark:bg-emerald-950 dark:text-emerald-300",
  red: "bg-red-50 text-red-700 dark:bg-red-950 dark:text-red-300",
};

export function StatCard({ label, value, helper, loading = false, error = null, onRetry, testId, help, to, icon: Icon, tone = "brand" }) {
  const helpId = useId();
  return (
    <div data-testid={testId} className={`relative rounded-2xl border border-slate-200 bg-white p-4 dark:border-slate-700 dark:bg-slate-900 ${to ? "stat-link" : ""}`}>
      {Icon ? <span aria-hidden="true" data-testid="stat-chip" className={`absolute right-3 top-3 flex h-8 w-8 items-center justify-center rounded-lg max-sm:h-7 max-sm:w-7 ${CHIP[tone] || CHIP.brand}`}><Icon size={16} /></span> : null}
      {help ? (
        <div className={`-my-0.5 flex flex-wrap items-center gap-x-1 ${Icon ? "pr-8" : ""}`}><p className="text-[13px] font-medium text-slate-600 dark:text-slate-300">{label}</p><HelpTip label={label} text={help} id={helpId} /></div>
      ) : <p className={`text-[13px] font-medium text-slate-600 dark:text-slate-300 ${Icon ? "pr-8" : ""}`}>{label}</p>}
      {loading ? (
        <div role="status" aria-label={`Loading ${label}`} className="mt-2 space-y-2"><Skeleton className="h-8 w-24" /><Skeleton className="h-3 w-32" /></div>
      ) : error ? (
        <p className="mt-2 flex flex-wrap items-center gap-2 text-sm text-red-800 dark:text-red-300">
          <AlertCircle size={15} aria-hidden="true" /> Couldn't load
          {onRetry ? (
            <button type="button" onClick={onRetry} className="inline-flex min-h-11 items-center gap-1 rounded-lg px-2 font-semibold underline underline-offset-2 focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-600 md:min-h-0">
              <RotateCw size={13} aria-hidden="true" /> Retry
            </button>
          ) : null}
        </p>
      ) : (
        <>
          <p className="mt-1 break-words text-2xl font-semibold leading-tight tabular-nums text-slate-900 sm:text-[28px] dark:text-slate-50">
            {to ? <Link to={to} aria-label={`${label}: ${value}`} className="stat-cover rounded focus:outline-none dark:hover:text-blue-200">{value}</Link> : value}
          </p>
          {helper ? <p className="mt-1 text-[13px] text-slate-600 dark:text-slate-300">{helper}</p> : null}
        </>
      )}
    </div>
  );
}

export function EmptyState({ icon: Icon = CheckCircle2, title, children, action }) {
  return (
    <div className="flex flex-col items-center gap-1 px-4 py-6 text-center">
      <span className="flex h-10 w-10 items-center justify-center rounded-full bg-emerald-50 text-emerald-700" aria-hidden="true"><Icon size={20} /></span>
      <p className="mt-1 text-[15px] font-semibold text-slate-900 dark:text-slate-50">{title}</p>
      {children ? <p className="max-w-xs text-sm text-slate-600 dark:text-slate-300">{children}</p> : null}
      {action}
    </div>
  );
}

const DOT = {
  done: "bg-emerald-600 text-white border-emerald-600",
  next: "bg-blue-700 text-white border-blue-700",
  waiting: "bg-amber-100 text-amber-900 border-amber-400",
  todo: "bg-white text-slate-600 border-slate-300",
  unknown: "bg-white text-slate-600 border-dashed border-slate-400",
};
const WORD = { done: "Done", next: "Your turn", waiting: "Waiting", todo: "To do", unknown: "Couldn't check" };
const WORD_TONE = { done: "text-emerald-800", next: "text-blue-800", waiting: "text-amber-900", todo: "text-slate-600", unknown: "text-slate-600" };

/** `steps`: [{ n, label, state: "done"|"next"|"waiting"|"todo"|"unknown", actor?: "You"|"Zoiko"|..., hint? }].
 *  `orientation`: "horizontal" (a row from lg up, a list below it) or "vertical" (always a list). */
export function StepTrack({ steps, label, orientation = "horizontal" }) {
  const row = orientation === "horizontal";
  return (
    <ol aria-label={label} className={`flex ${row ? "flex-col gap-3 lg:flex-row lg:gap-2" : "flex-col gap-3"}`}>
      {steps.map((s, i) => (
        <li key={s.n} data-state={s.state} aria-current={s.state === "next" ? "step" : undefined}
            className={`flex min-w-0 gap-3 ${row ? "lg:flex-1 lg:flex-col lg:gap-2" : ""}`}>
          <div className={`flex items-center ${row ? "lg:w-full" : "flex-col"}`}>
            <span aria-hidden="true" className={`flex h-7 w-7 shrink-0 items-center justify-center rounded-full border text-xs font-bold ${DOT[s.state]}`}>
              {s.state === "done" ? <Check size={14} /> : s.state === "waiting" ? <Clock size={14} /> : s.state === "unknown" ? <Circle size={12} /> : s.n}
            </span>
            {i < steps.length - 1 ? (
              <span aria-hidden="true" className={`${row ? "mt-1 h-full min-h-3 w-px lg:ml-2 lg:mt-0 lg:h-px lg:min-h-0 lg:w-full" : "mt-1 h-full min-h-3 w-px"} ${s.state === "done" ? "bg-emerald-300" : "bg-slate-200"}`} />
            ) : null}
          </div>
          <div className="min-w-0 pb-1">
            <p className="text-sm font-semibold leading-snug text-slate-900 dark:text-slate-50">{s.label}</p>
            <p className={`text-xs font-semibold ${WORD_TONE[s.state]}`}>{WORD[s.state]}{s.actor && s.state !== "done" ? <span className="font-normal text-slate-600 dark:text-slate-300"> · {s.actor}</span> : null}</p>
          </div>
        </li>
      ))}
    </ol>
  );
}
