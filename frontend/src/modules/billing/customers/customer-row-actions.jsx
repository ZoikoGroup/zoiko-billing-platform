import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { MoreHorizontal, Eye, Pencil, Copy, UserCheck, UserX, PauseCircle, Trash2 } from "lucide-react";

const MENU_WIDTH = 208;

/**
 * Per-row "More actions" menu. Rendered in a portal with fixed positioning so
 * the table's horizontal scroll container can't clip it on the last rows.
 * Closes on outside click, Escape, scroll and resize; arrow keys move focus.
 */
export default function CustomerRowActions({ customer, name, onView, onEdit, onStatus, onDelete, onCopyEmail, size = "md" }) {
  const [open, setOpen] = useState(false);
  const [pos, setPos] = useState(null);
  const buttonRef = useRef(null);
  const menuRef = useRef(null);

  const status = String(customer.status || "").toLowerCase();
  const items = [
    { key: "view", label: "View details", icon: Eye, run: onView },
    { key: "edit", label: "Edit", icon: Pencil, run: onEdit },
    customer.email && { key: "copy", label: "Copy email", icon: Copy, run: onCopyEmail },
    { divider: true, key: "d1" },
    status !== "active" && { key: "activate", label: "Activate", icon: UserCheck, run: () => onStatus("activate"), tone: "text-emerald-700" },
    status !== "inactive" && { key: "deactivate", label: "Deactivate", icon: UserX, run: () => onStatus("deactivate") },
    status !== "suspended" && { key: "suspend", label: "Suspend", icon: PauseCircle, run: () => onStatus("suspend"), tone: "text-amber-700" },
    { divider: true, key: "d2" },
    { key: "delete", label: "Delete", icon: Trash2, run: onDelete, danger: true },
  ].filter(Boolean);

  const place = () => {
    const r = buttonRef.current?.getBoundingClientRect();
    if (!r) return;
    const height = menuRef.current?.offsetHeight || 280;
    const below = r.bottom + 6 + height <= window.innerHeight;
    setPos({
      top: below ? r.bottom + 6 : Math.max(8, r.top - 6 - height),
      left: Math.max(8, Math.min(r.right - MENU_WIDTH, window.innerWidth - MENU_WIDTH - 8)),
    });
  };

  useLayoutEffect(() => { if (open) place(); }, [open]);

  useEffect(() => {
    if (!open) return undefined;
    const close = () => setOpen(false);
    const onDown = (e) => {
      if (menuRef.current?.contains(e.target) || buttonRef.current?.contains(e.target)) return;
      close();
    };
    const onKey = (e) => { if (e.key === "Escape") { close(); buttonRef.current?.focus(); } };
    document.addEventListener("mousedown", onDown);
    document.addEventListener("keydown", onKey);
    window.addEventListener("scroll", close, true);
    window.addEventListener("resize", close);
    menuRef.current?.querySelector("[role=menuitem]")?.focus();
    return () => {
      document.removeEventListener("mousedown", onDown);
      document.removeEventListener("keydown", onKey);
      window.removeEventListener("scroll", close, true);
      window.removeEventListener("resize", close);
    };
  }, [open]);

  const onMenuKey = (e) => {
    if (e.key !== "ArrowDown" && e.key !== "ArrowUp") return;
    e.preventDefault();
    const els = [...menuRef.current.querySelectorAll("[role=menuitem]")];
    const i = els.indexOf(document.activeElement);
    els[(i + (e.key === "ArrowDown" ? 1 : -1) + els.length) % els.length]?.focus();
  };

  const btnSize = size === "lg" ? "h-11 w-11" : "h-8 w-8";

  return (
    <>
      <button
        ref={buttonRef}
        type="button"
        onClick={(e) => { e.stopPropagation(); setOpen((o) => !o); }}
        aria-haspopup="menu"
        aria-expanded={open}
        aria-label={`More actions for ${name}`}
        title="More actions"
        className={`inline-flex ${btnSize} items-center justify-center rounded-lg text-slate-500 transition-all hover:bg-white hover:text-slate-800 hover:shadow-sm hover:ring-1 hover:ring-slate-200 focus:outline-none focus-visible:ring-2 focus-visible:ring-brand/40 ${open ? "bg-white text-slate-800 shadow-sm ring-1 ring-slate-200" : ""}`}
      >
        <MoreHorizontal size={16} />
      </button>
      {open && createPortal(
        <div
          ref={menuRef}
          role="menu"
          aria-label={`Actions for ${name}`}
          onKeyDown={onMenuKey}
          style={{ position: "fixed", top: pos?.top ?? -9999, left: pos?.left ?? -9999, width: MENU_WIDTH }}
          className="z-[60] rounded-xl border border-slate-200 bg-white p-1.5 shadow-xl shadow-slate-900/10"
        >
          {items.map((it) => it.divider ? (
            <div key={it.key} role="separator" className="my-1 h-px bg-slate-100" />
          ) : (
            <button
              key={it.key}
              type="button"
              role="menuitem"
              onClick={() => { setOpen(false); it.run?.(); }}
              className={`group flex w-full items-center gap-2.5 rounded-lg px-2.5 py-2 text-left text-sm transition-colors focus:outline-none ${
                it.danger
                  ? "text-red-600 hover:bg-red-50 focus:bg-red-50"
                  : `${it.tone || "text-slate-700"} hover:bg-slate-50 focus:bg-slate-50`
              }`}
            >
              <it.icon size={15} className={`shrink-0 transition-transform group-hover:scale-110 ${it.danger ? "text-red-500" : "text-slate-400 group-hover:text-slate-600"}`} />
              {it.label}
            </button>
          ))}
        </div>,
        document.body,
      )}
    </>
  );
}
