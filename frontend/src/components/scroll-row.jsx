import { useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";
import { ChevronLeft, ChevronRight } from "lucide-react";

/* A row that scrolls sideways (tab bars on phones). When more is hidden on a side, that edge fades out and a small chevron
 * hints at it; the current item (aria-current) is scrolled into view when `activeKey` changes. The chevrons are decorative
 * (aria-hidden, no pointer events): keyboard and screen-reader users reach every link in the normal tab order.
 * `arrows` (29 Dec 2026, item 193; the Tax Control Center only): no scrollbar line, and a real button beside the row on each side
 * instead, so nothing ever covers a tab. */
export function ScrollRow({ children, activeKey, className = "", scrollerClassName = "overflow-x-auto", arrows = false }) {
  const ref = useRef(null);
  const [edge, setEdge] = useState({ left: false, right: false });
  const measure = useCallback(() => {
    const el = ref.current;
    if (!el) return;
    const left = el.scrollLeft > 2;
    const right = el.scrollLeft + el.clientWidth < el.scrollWidth - 2;
    setEdge((e) => (e.left === left && e.right === right ? e : { left, right }));
  }, []);

  const showActive = useCallback(() => {
    const el = ref.current;
    const active = el?.querySelector('[aria-current="page"], [role="tab"][aria-selected="true"]');
    if (el && active) el.scrollLeft = Math.max(0, active.offsetLeft - (el.clientWidth - active.offsetWidth) / 2);
    measure();
  }, [measure]);

  // The arrow buttons take room when they appear, so the current tab is brought into view once more then.
  const withArrows = arrows && (edge.left || edge.right);
  useLayoutEffect(() => { showActive(); }, [activeKey, showActive, withArrows]);

  // A resize or a phone rotation changes what fits: keep the current tab in view again. (No ResizeObserver: scrollbars
  // appearing inside this row could resize it and re-trigger itself.)
  useEffect(() => {
    window.addEventListener("resize", showActive);
    return () => window.removeEventListener("resize", showActive);
  }, [showActive]);

  if (arrows) {
    const go = (way) => {
      const el = ref.current;
      const left = el.scrollLeft + way * Math.max(160, el.clientWidth * 0.7);
      const calm = window.matchMedia?.("(prefers-reduced-motion: reduce)")?.matches;
      if (el.scrollTo) el.scrollTo({ left, behavior: calm ? "auto" : "smooth" }); else el.scrollLeft = left;
    };
    const arrow = (way, Icon, label, on) => (
      <button type="button" aria-label={label} disabled={!on} onClick={() => go(way)}
        className="inline-flex w-10 shrink-0 items-center justify-center rounded-xl border border-slate-300 bg-white text-slate-700 hover:bg-slate-100 focus:outline-none focus-visible:ring-2 focus-visible:ring-brand/50 disabled:opacity-40 dark:border-slate-600 dark:bg-slate-800 dark:text-slate-100">
        <Icon size={18} aria-hidden="true" />
      </button>
    );
    return (
      <div className={`flex items-stretch gap-2 ${className}`} data-testid="scroll-row">
        {withArrows && arrow(-1, ChevronLeft, "Show earlier tabs", edge.left)}
        <div ref={ref} onScroll={measure} className={`relative min-w-0 flex-1 [scrollbar-width:none] [&::-webkit-scrollbar]:hidden ${scrollerClassName}`}>{children}</div>
        {withArrows && arrow(1, ChevronRight, "Show more tabs", edge.right)}
      </div>
    );
  }
  const fade = `linear-gradient(to right, ${edge.left ? "transparent, black 40px" : "black, black 0"}, ${edge.right ? "black calc(100% - 48px), transparent" : "black 100%, black"})`;
  return (
    <div className={`relative ${className}`} data-testid="scroll-row">
      <div ref={ref} onScroll={measure} className={scrollerClassName} style={edge.left || edge.right ? { WebkitMaskImage: fade, maskImage: fade } : undefined}>
        {children}
      </div>
      {edge.left ? <ChevronLeft size={18} aria-hidden="true" data-testid="scroll-hint-left" className="pointer-events-none absolute left-0 top-1/2 -translate-y-1/2 text-slate-600" /> : null}
      {edge.right ? <ChevronRight size={18} aria-hidden="true" data-testid="scroll-hint-right" className="pointer-events-none absolute right-0 top-1/2 -translate-y-1/2 text-slate-600" /> : null}
    </div>
  );
}
