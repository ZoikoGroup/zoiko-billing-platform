import { useEffect, useId, useRef, useState } from "react";
import { CalendarDays } from "lucide-react";

import { dateInWords, parseTypedDate, shortDate } from "../utils/dateText";

/* A date field nobody can misread (28 Dec 2026, item 66). It replaces <input type="date">, whose mm/dd/yyyy or dd/mm/yyyy
 * depends on the browser. Shows "28 Dec 2026", takes typing (a month as a word, or 2026-12-28) or the calendar, and says the
 * chosen date in words underneath. `value` and `onChange` keep the native contract: an ISO date, or "" for none, in
 * event.target.value. While the text is not a date the value is "", so an old date can never be sent by mistake.
 * `compact` leaves out the line underneath: for filter bars, and where the form already says the date in words. */
export default function DateInput({ value, onChange, min, max, className = "", compact = false, disabled, ...rest }) {
  const uid = useId();
  const inputRef = useRef(null);
  const pickerRef = useRef(null);
  const [draft, setDraft] = useState(null);           // the text as typed; null shows the value
  const [left, setLeft] = useState(true);             // problems are shown once the person leaves the field
  const iso = String(value || "").slice(0, 10);

  // A value set from outside (a preset, Clear filters, a reset form) replaces whatever was being typed; our own does not.
  const sent = useRef(iso);
  useEffect(() => { if (iso !== sent.current) { sent.current = iso; setDraft(null); setLeft(true); } }, [iso]);

  const typed = draft === null ? {} : parseTypedDate(draft);
  const range = iso && min && iso < min ? `Choose ${shortDate(min)} or later.` : iso && max && iso > max ? `Choose ${shortDate(max)} or earlier.` : null;
  const problem = typed.error || range;
  useEffect(() => { inputRef.current?.setCustomValidity?.(problem || ""); }, [problem]);

  const emit = (next, badInput = false) => {
    if (next === iso) return;
    sent.current = next;
    onChange?.({ target: { value: next, id: rest.id, name: rest.name, validity: { badInput } } });
  };
  const onType = (e) => {
    const got = parseTypedDate(e.target.value);
    setDraft(e.target.value); setLeft(false); emit(got.iso || "", Boolean(got.error));
  };
  const onLeave = (e) => { setLeft(true); if (!typed.error) setDraft(null); rest.onBlur?.(e); };
  const openCalendar = () => {
    const el = pickerRef.current;
    try { el.showPicker(); } catch { el?.focus(); }
  };

  const words = compact ? null : dateInWords(iso);
  // When the form marks the field itself, it already says what is wrong with the range: one message, not two.
  const shown = left && (typed.error || (rest["aria-invalid"] ? null : range)) || null;
  const describedBy = [rest["aria-describedby"], (shown || words) ? `${uid}-note` : null].filter(Boolean).join(" ") || undefined;
  return (
    <span className="block min-w-0">
      <span className="relative block">
        <input placeholder="Day Mon Year" autoComplete="off" {...rest} ref={inputRef} type="text" data-date-input="" disabled={disabled}
          className={`${className} !pr-10`} value={draft ?? shortDate(iso)} title={dateInWords(iso) || undefined}
          aria-describedby={describedBy} aria-invalid={shown ? true : rest["aria-invalid"]} onChange={onType} onBlur={onLeave} />
        <input ref={pickerRef} type="date" tabIndex={-1} aria-hidden="true" disabled={disabled} min={min} max={max} value={iso} data-date-picker=""
          onChange={(e) => { setDraft(null); setLeft(true); emit(e.target.value); }}
          className="pointer-events-none absolute bottom-0 right-0 h-px w-px border-0 p-0 opacity-0" />
        <button type="button" onClick={openCalendar} disabled={disabled} aria-label="Open calendar"
          className="absolute right-1 top-1/2 inline-flex h-8 w-8 -translate-y-1/2 items-center justify-center rounded-lg text-slate-600 hover:bg-slate-100 focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-600 disabled:cursor-not-allowed disabled:opacity-50">
          <CalendarDays size={16} aria-hidden="true" />
        </button>
      </span>
      {shown ? <span id={`${uid}-note`} role="alert" className="mt-1 block text-xs font-medium text-red-700">{shown}</span>
        : words ? <span id={`${uid}-note`} data-testid="date-in-words" className="mt-1 block text-xs text-slate-600">{words} · {iso}</span> : null}
    </span>
  );
}
