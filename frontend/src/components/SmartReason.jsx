import { Sparkles, Undo2, X } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";

import { getReasonHelp } from "../service/reasonHelpService";
import { forgetReason, rememberReason } from "../service/reasonNote";

const FOCUS = "focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-600";
const SMALL = `inline-flex min-h-11 items-center gap-1.5 rounded-lg border border-slate-300 bg-white px-3 text-xs font-semibold text-slate-800 hover:bg-slate-50 sm:min-h-8 dark:border-slate-600 dark:bg-slate-900 dark:text-slate-100 dark:hover:bg-slate-800 ${FOCUS}`;
const PLACEHOLDER = "Type your reason, or use a suggestion below";
const MOST = 3;

/** Items 328 and 386, under a reason box: a sentence from the item's own facts, and the person's last reasons for the same action.
 *  The box starts empty and only a person fills it: "Use" on a suggestion, or Tab in the empty box for the first one. Undo (also
 *  Ctrl+Z) gives back what was there before; Clear empties the box. Never shown for a rejection. `ask`: what the reason is for
 *  ({ action, type, ids, staff, … }), or null. When the server has nothing to offer, nothing is shown. */
export default function SmartReason({ ask, value, onPick, label = "Suggested reason" }) {
  const key = ask ? JSON.stringify(ask) : "";
  const [help, setHelp] = useState(null);
  const [fill, setFill] = useState(null);                    // { before, words, suggested }: what "Use" put in the box
  const [asked, setAsked] = useState(false);                 // "Show suggestions" while there is text
  const root = useRef(null);
  useEffect(() => {
    let gone = false;
    setHelp(null); setFill(null); setAsked(false);
    if (!key) return undefined;
    (async () => {
      try {
        const r = await getReasonHelp(JSON.parse(key));
        if (!gone && r?.token) setHelp(r);
      } catch { /* a suggestion is a help, never a condition: the person types the reason as before */ }
    })();
    return () => { gone = true; };
  }, [key]);

  const raw = String(value ?? "");
  const text = raw.trim();
  const picked = Boolean(text && fill?.suggested);
  useEffect(() => { if (help) rememberReason(help.token, picked, text); else if (key) forgetReason(); }, [help, key, text, picked]);
  useEffect(() => { if (!text) { setFill(null); setAsked(false); } }, [text]);

  const words = help ? [...new Set([help.suggestion, ...(help.recent || [])].filter(Boolean))].slice(0, MOST) : [];
  const first = words[0];
  const open = words.length > 0 && (!text || asked);

  /** The box this belongs to: the nearest text field above it that shows the same text. */
  const field = useCallback(() => {
    for (let up = root.current?.parentElement, n = 0; up && n < 6; up = up.parentElement, n += 1) {
      const all = [...up.querySelectorAll("textarea, input")].filter((el) => el.value === raw && !/^(radio|checkbox|date|file|number|hidden)$/.test(el.type)
        && el.compareDocumentPosition(root.current) & Node.DOCUMENT_POSITION_FOLLOWING);
      if (all.length) return all[all.length - 1];
    }
    return null;
  }, [raw]);
  const put = (next, to) => { const el = field(); setFill(to); setAsked(false); onPick(next); el?.focus(); };
  const use = (w) => put(w, { before: raw, words: w, suggested: w === help.suggestion });
  const undo = () => put(fill.before, null);

  const keys = useRef(null);
  keys.current = (e) => {
    if (e.defaultPrevented || e.altKey || e.isComposing) return;
    const tab = e.key === "Tab" && !e.shiftKey && !e.ctrlKey && !e.metaKey && !raw && open;
    const back = (e.ctrlKey || e.metaKey) && !e.shiftKey && e.key.toLowerCase() === "z" && fill && raw === fill.words;   // later typing is undone by the browser first
    if ((!tab && !back) || e.target !== field()) return;
    e.preventDefault();
    if (tab) use(first); else undo();
  };
  const active = words.length > 0;
  useEffect(() => {
    if (!active) return undefined;
    const el = field();
    if (el && !el.placeholder) el.placeholder = PLACEHOLDER;
    const onKey = (e) => keys.current(e);
    document.addEventListener("keydown", onKey, true);
    return () => document.removeEventListener("keydown", onKey, true);
    // eslint-disable-next-line react-hooks/exhaustive-deps -- once, when the suggestions arrive
  }, [active]);

  if (!active) return null;
  return (
    <div ref={root} data-testid="smart-reason" className="mt-2 space-y-2 text-left text-sm font-normal">
      {text ? (
        <div className="flex flex-wrap items-center gap-2">
          {fill && raw === fill.words ? <span role="status" className="rounded-full bg-emerald-50 px-2.5 py-1 text-xs font-semibold text-emerald-800 dark:bg-emerald-950 dark:text-emerald-200">Used <span aria-hidden="true">✓</span></span> : null}
          {fill ? <button type="button" className={SMALL} onClick={undo}><Undo2 size={14} aria-hidden="true" /> Undo</button> : null}
          {fill ? <button type="button" className={SMALL} aria-label="Clear the reason" onClick={() => put("", null)}><X size={14} aria-hidden="true" /> Clear</button> : null}
          {asked ? null : <button type="button" onClick={() => setAsked(true)} className={SMALL}>Show suggestions</button>}
        </div>
      ) : null}
      {open ? (                                             /* its own background: some dialogs stay white in dark mode */
        <div className="rounded-lg border border-blue-200 bg-blue-50 p-2 text-blue-950 dark:border-blue-800 dark:bg-blue-950 dark:text-blue-100">
          <p className="flex flex-wrap items-center gap-x-1.5 px-1 text-xs font-semibold">
            <Sparkles size={14} aria-hidden="true" /> {label}{text ? null : <span className="hidden font-normal sm:inline">Press Tab in the empty box to use the first one.</span>}
          </p>
          <ul className="mt-1 divide-y divide-blue-200 dark:divide-blue-800">
            {words.map((w) => (
              <li key={w} className="flex items-center justify-between gap-2 px-1 py-1.5">
                <span className="min-w-0 wrap-anywhere" data-testid={w === help.suggestion ? "suggested-reason" : "recent-reason"}>{w}
                  {w === help.suggestion ? null : <span className="block text-xs text-blue-900 dark:text-blue-200">You used this before</span>}</span>
                <button type="button" aria-label={w === help.suggestion ? "Use this reason" : `Use: ${w}`} onClick={() => use(w)}
                  className={`min-h-11 shrink-0 rounded-lg border border-blue-300 bg-white px-3 text-xs font-semibold text-blue-900 hover:bg-blue-100 sm:min-h-8 dark:border-blue-700 dark:bg-slate-900 dark:text-blue-100 dark:hover:bg-slate-800 ${FOCUS}`}>Use</button>
              </li>
            ))}
          </ul>
        </div>
      ) : null}
    </div>
  );
}
