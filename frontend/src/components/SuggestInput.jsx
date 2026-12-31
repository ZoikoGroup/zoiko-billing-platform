import { useId, useState } from "react";

/* Item 375: a text box with suggestions from a list. Whatever is typed is kept; the list only helps. Words that start with
 * what was typed come first. Arrow keys, Enter and Escape work, and so does a click. */
export default function SuggestInput({ id, value, onChange, options, className, max = 8, ...rest }) {
  const listId = useId();
  const [open, setOpen] = useState(false);
  const [active, setActive] = useState(-1);
  const [typed, setTyped] = useState(false);                 // the whole list on focus, the matches while typing
  const plain = (v) => v.normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase();
  const q = typed ? plain(String(value || "").trim()) : "";
  const hits = options.map((o) => [o, plain(o)]).filter(([, p]) => !q || p.includes(q));
  const shown = (q ? [...hits.filter(([, p]) => p.startsWith(q)), ...hits.filter(([, p]) => !p.startsWith(q))] : hits)
    .map(([o]) => o).filter((o) => o !== value || !typed).slice(0, q ? max : undefined);
  const visible = open && shown.length > 0;
  const close = () => { setOpen(false); setActive(-1); setTyped(false); };
  const choose = (o) => { onChange(o); close(); };
  const onKeyDown = (e) => {
    if (e.key === "ArrowDown") { e.preventDefault(); setOpen(true); setActive((i) => Math.min(i + 1, shown.length - 1)); }
    else if (e.key === "ArrowUp") { e.preventDefault(); setActive((i) => Math.max(i - 1, -1)); }
    else if (e.key === "Enter" && visible && shown[active]) { e.preventDefault(); choose(shown[active]); }
    else if (e.key === "Escape" && visible) { e.stopPropagation(); close(); }
  };
  return (
    <span className="relative block">
      <input id={id} type="text" role="combobox" aria-expanded={visible} aria-controls={listId} aria-autocomplete="list" autoComplete="off"
        aria-activedescendant={visible && shown[active] ? `${listId}-${active}` : undefined}
        className={className} value={value} {...rest}
        onFocus={() => setOpen(true)} onClick={() => setOpen(true)} onBlur={(e) => { close(); rest.onBlur?.(e); }}
        onChange={(e) => { setTyped(true); setActive(-1); setOpen(true); onChange(e.target.value); }} onKeyDown={onKeyDown} />
      {visible && (
        <ul id={listId} role="listbox" aria-label="Suggestions"
          className="absolute left-0 z-30 mt-1 max-h-64 w-full overflow-y-auto rounded-xl border border-slate-200 bg-white py-1 text-sm shadow-lg">
          {shown.map((o, i) => (
            <li key={o} id={`${listId}-${i}`} role="option" aria-selected={i === active} ref={i === active ? (el) => el?.scrollIntoView?.({ block: "nearest" }) : undefined}
              className={`flex min-h-11 cursor-pointer items-center px-3 py-1.5 text-slate-800 sm:min-h-9 ${i === active ? "bg-slate-100" : ""}`}
              onMouseEnter={() => setActive(i)} onMouseDown={(e) => { e.preventDefault(); choose(o); }}>{o}</li>
          ))}
        </ul>
      )}
    </span>
  );
}
