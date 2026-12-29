import { useEffect, useId, useRef, useState } from "react";
import { Columns3 } from "lucide-react";

import useMediaQuery from "../../../hooks/useMediaQuery";

const read = (key) => { try { return JSON.parse(window.localStorage.getItem(key)) || null; } catch { return null; } };

/** Which optional columns a list shows (29 Dec 2026, item 138). Key columns always show. Until the person chooses, a wide screen
 *  shows `wide` and anything below 1280px shows only the key columns, so nothing is cut off. The choice stays in this browser. */
export default function useColumnChoice(storageKey, columns, wide) {
  const small = useMediaQuery("(max-width: 1279.98px)");
  const [chosen, setChosen] = useState(() => read(storageKey));
  const shown = new Set(Array.isArray(chosen) ? chosen : small ? [] : wide);
  const optional = columns.filter((c) => c.optional);
  const toggle = (key) => {
    const next = optional.map((c) => c.key).filter((k) => (k === key ? !shown.has(k) : shown.has(k)));
    setChosen(next);
    try { window.localStorage.setItem(storageKey, JSON.stringify(next)); } catch { /* not remembered */ }
  };
  return { visible: columns.filter((c) => !c.optional || shown.has(c.key)), picker: { options: optional.map((c) => ({ key: c.key, label: c.label, on: shown.has(c.key) })), toggle } };
}

export function ColumnPicker({ options, toggle }) {
  const id = useId();
  const [open, setOpen] = useState(false);
  const root = useRef(null);
  const button = useRef(null);
  useEffect(() => {
    if (!open) return undefined;
    const away = (e) => { if (!root.current?.contains(e.target)) setOpen(false); };
    const esc = (e) => { if (e.key === "Escape") { setOpen(false); button.current?.focus(); } };
    document.addEventListener("mousedown", away);
    document.addEventListener("keydown", esc);
    return () => { document.removeEventListener("mousedown", away); document.removeEventListener("keydown", esc); };
  }, [open]);
  return (
    <div ref={root} className="relative max-md:hidden">
      <button ref={button} type="button" aria-expanded={open} aria-controls={id} onClick={() => setOpen((v) => !v)}
        className="inline-flex min-h-10 items-center gap-2 rounded-xl border border-slate-200 bg-white px-3 text-sm font-medium text-slate-700 hover:bg-slate-50 focus:outline-none focus-visible:ring-2 focus-visible:ring-brand/50">
        <Columns3 size={16} aria-hidden="true" /> Columns
      </button>
      {open && (
        <fieldset id={id} className="absolute right-0 z-30 mt-1 w-56 rounded-2xl border border-slate-200 bg-white p-2 shadow-xl">
          <legend className="sr-only">Columns to show</legend>
          {options.map((o) => (
            <label key={o.key} className="flex min-h-9 cursor-pointer items-center gap-2 rounded-lg px-2 text-sm text-slate-800 hover:bg-slate-50">
              <input type="checkbox" checked={o.on} onChange={() => toggle(o.key)} className="h-4 w-4 accent-brand" /> {o.label}
            </label>
          ))}
        </fieldset>
      )}
    </div>
  );
}
