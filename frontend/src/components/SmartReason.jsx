import { Check, Sparkles } from "lucide-react";
import { useEffect, useRef, useState } from "react";

import { getReasonHelp } from "../service/reasonHelpService";
import { forgetReason, rememberReason } from "../service/reasonNote";

const short = (text) => (text.length > 70 ? `${text.slice(0, 70).replace(/\s+\S*$/, "")}…` : text);
const FOCUS = "focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-600";

/** Item 328, under a reason box: a sentence from the item's own facts and the person's last reasons for the same action. A click only
 *  puts the words in the box; the person edits them and presses the button. Never shown for a rejection. `ask`: what the reason is
 *  for ({ action, type, ids, staff, … }), or null. When the server has nothing to offer, nothing is shown. */
export default function SmartReason({ ask, value, onPick, label = "Suggested reason" }) {
  const key = ask ? JSON.stringify(ask) : "";
  const [help, setHelp] = useState(null);
  const picked = useRef(false);
  useEffect(() => {
    let gone = false;
    setHelp(null);
    picked.current = false;
    if (!key) return undefined;
    (async () => {
      try {
        const r = await getReasonHelp(JSON.parse(key));
        if (!gone && r?.token) setHelp(r);
      } catch { /* a suggestion is a help, never a condition: the person types the reason as before */ }
    })();
    return () => { gone = true; };
  }, [key]);
  const text = String(value || "").trim();
  if (!text) picked.current = false;
  useEffect(() => { if (help) rememberReason(help.token, picked.current, text); else if (key) forgetReason(); }, [help, key, text]);
  if (!help || (!help.suggestion && !help.recent?.length)) return null;
  const pick = (words, suggested) => { picked.current = suggested; onPick(words); };
  const used = help.suggestion && text === help.suggestion;
  return (
    <div data-testid="smart-reason" className="mt-2 space-y-2 text-left text-sm font-normal">
      {help.suggestion ? (
        <div className="rounded-lg border border-blue-200 bg-blue-50 p-2.5 text-blue-950 dark:border-blue-800 dark:bg-blue-950 dark:text-blue-100">
          <p className="flex items-center gap-1.5 text-xs font-semibold"><Sparkles size={14} aria-hidden="true" /> {label}</p>
          <p data-testid="suggested-reason" className="mt-1 wrap-anywhere">{help.suggestion}</p>
          <button type="button" onClick={() => pick(help.suggestion, true)} disabled={used}
            className={`mt-2 inline-flex min-h-11 items-center gap-1.5 rounded-lg border border-blue-300 bg-white px-3 text-xs font-semibold text-blue-900 hover:bg-blue-100 disabled:bg-blue-50 sm:min-h-9 dark:border-blue-700 dark:bg-slate-900 dark:text-blue-100 dark:hover:bg-slate-800 dark:disabled:bg-slate-900 ${FOCUS}`}>
            {used ? <><Check size={14} aria-hidden="true" /> In the box. You can change it.</> : "Use this reason"}
          </button>
        </div>
      ) : null}
      {help.recent?.length ? (
        <div>
          <p className="text-xs text-slate-600 dark:text-slate-300">Your last reasons for this</p>
          <div className="mt-1 flex flex-wrap gap-1.5">
            {help.recent.map((r) => (
              <button key={r} type="button" title={r} onClick={() => pick(r, false)} aria-pressed={text === r}
                className={`min-h-11 rounded-full border border-slate-300 bg-white px-3 text-left text-xs font-medium text-slate-800 hover:bg-slate-50 aria-pressed:border-blue-600 aria-pressed:bg-blue-50 sm:min-h-8 dark:border-slate-600 dark:bg-slate-900 dark:text-slate-100 dark:hover:bg-slate-800 dark:aria-pressed:bg-slate-800 ${FOCUS}`}>
                {short(r)}
              </button>
            ))}
          </div>
        </div>
      ) : null}
    </div>
  );
}
