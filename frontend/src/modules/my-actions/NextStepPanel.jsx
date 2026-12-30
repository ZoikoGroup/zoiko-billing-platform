import { useId, useState } from "react";
import { Link, useLocation } from "react-router-dom";
import { ArrowRight, ChevronDown, ListChecks, X } from "lucide-react";
import useMyActions from "../../hooks/useMyActions";
import { myActionsPath } from "../../service/myActionsService";

/* Next step (item 235): on every working screen, what comes next, who has it and where, with a button. The same list as My
 * actions and the setup page. On a wide screen it is a tab at the right edge that opens a panel beside the page; on a phone it
 * sits below the page. It only links: it never does anything by itself. */

const KEY = "zoiko_next_step_open";
const readOpen = () => { try { return window.localStorage.getItem(KEY) === "1"; } catch { return false; } };
const keepOpen = (v) => { try { window.localStorage.setItem(KEY, v ? "1" : "0"); } catch { /* not remembered */ } };

export function useNextStepOpen() {
  const [open, setOpen] = useState(readOpen);
  return [open, (v) => { keepOpen(v); setOpen(v); }];
}

/** What to show here: a step on this very screen first, then the rest in the order of My actions. */
export function nextSteps(items, pathname) {
  const here = (r) => (r.link.split("?")[0] === pathname ? 0 : 1);
  const mine = items.filter((r) => r.group === "decide" || r.group === "do").sort((a, b) => here(a) - here(b));
  return { mine, waiting: items.filter((r) => r.group === "waiting").sort((a, b) => here(a) - here(b)) };
}

function Body({ mine, waiting, role }) {
  const [first, ...more] = mine;
  return (
    <div className="space-y-3 text-sm">
      {first ? (
        <div data-testid="next-step-first">
          <p className="break-words font-semibold text-slate-900">{first.title}</p>
          {first.preview ? <p className="line-clamp-3 break-words text-slate-700">{first.preview}</p> : null}
          <p className="mt-1 text-xs text-slate-600">Who: you</p>
          <Link to={first.link} className="mt-2 inline-flex min-h-11 w-full items-center justify-center gap-1.5 rounded-lg bg-blue-700 px-4 font-semibold text-white hover:bg-blue-800 focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-600 lg:min-h-9">
            {first.button} <ArrowRight size={14} aria-hidden="true" />
          </Link>
        </div>
      ) : <p className="text-slate-700">Nothing needs you right now.</p>}
      {more.length ? (
        <ul className="space-y-1 border-t border-slate-100 pt-2" aria-label="Then">
          {more.slice(0, 3).map((r) => <li key={r.key}><Link to={r.link} className="break-words text-blue-800 underline underline-offset-2">{r.title}</Link></li>)}
        </ul>
      ) : null}
      {waiting.length ? (
        <div className="border-t border-slate-100 pt-2" data-testid="next-step-waiting">
          <p className="text-xs font-semibold text-slate-700">Waiting on someone else ({waiting.length})</p>
          <p className="break-words text-xs text-slate-700">{waiting[0].title}</p>
          <p className="break-words text-xs font-medium text-amber-900">Waiting for: {waiting[0].waits_for}</p>
        </div>
      ) : null}
      <Link to={myActionsPath(role)} className="inline-block text-xs font-semibold text-blue-800 underline underline-offset-2">Open My actions</Link>
    </div>
  );
}

export default function NextStepPanel({ role, open, onOpen }) {
  const id = useId();
  const { pathname, key } = useLocation();
  const { items, mine: count, ready } = useMyActions(role, key);
  const [mobileOpen, setMobileOpen] = useState(false);
  if (!ready || pathname === myActionsPath(role)) return null;
  const { mine, waiting } = nextSteps(items, pathname);
  if (!mine.length && !waiting.length) return null;
  const title = count ? `Next step (${count})` : "Next step";
  return (
    <>
      {open ? (
        <aside aria-labelledby={`${id}-t`} data-testid="next-step-panel"
          className="fixed bottom-6 right-4 top-[81px] z-20 hidden w-72 flex-col overflow-y-auto rounded-2xl border border-slate-200 bg-white p-4 shadow-lg lg:flex">
          <div className="mb-3 flex items-center justify-between gap-2">
            <h2 id={`${id}-t`} className="flex items-center gap-2 text-[15px] font-semibold text-slate-900"><ListChecks size={16} aria-hidden="true" className="text-blue-700" /> {title}</h2>
            <button type="button" onClick={() => onOpen(false)} aria-label="Collapse next step" className="rounded-lg p-2 text-slate-600 hover:bg-slate-100 focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-600"><X size={16} aria-hidden="true" /></button>
          </div>
          <Body mine={mine} waiting={waiting} role={role} />
        </aside>
      ) : (
        <button type="button" onClick={() => onOpen(true)} data-testid="next-step-tab" aria-expanded={false}
          className="fixed right-0 top-1/3 z-20 hidden h-auto min-h-28 w-7 items-center justify-center whitespace-nowrap rounded-l-lg bg-blue-700 py-3 text-xs font-semibold text-white shadow hover:bg-blue-800 focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-600 focus-visible:ring-offset-2 lg:flex [writing-mode:vertical-rl]">
          {title}
        </button>
      )}
      <section aria-labelledby={`${id}-m`} data-testid="next-step-mobile" className="mt-6 rounded-2xl border border-slate-200 bg-white lg:hidden">
        <h2 id={`${id}-m`}>
          <button type="button" onClick={() => setMobileOpen((v) => !v)} aria-expanded={mobileOpen} aria-controls={`${id}-b`}
            className="flex min-h-12 w-full items-center justify-between gap-2 px-4 text-left text-sm font-semibold text-slate-900 focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-600">
            <span className="flex items-center gap-2"><ListChecks size={16} aria-hidden="true" className="text-blue-700" /> {title}</span>
            <ChevronDown size={18} aria-hidden="true" className={mobileOpen ? "rotate-180" : ""} />
          </button>
        </h2>
        <div id={`${id}-b`} hidden={!mobileOpen} className="border-t border-slate-100 p-4"><Body mine={mine} waiting={waiting} role={role} /></div>
      </section>
    </>
  );
}
