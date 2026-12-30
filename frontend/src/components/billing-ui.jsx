/**
 * components/billing-ui.jsx
 * -------------------------
 * Enterprise UI primitives for the Zoiko Billing product. These are the
 * shared building blocks behind the premium SaaS redesign and implement the
 * design system defined in `index.css` (blue brand tokens plus per-domain
 * accent tokens, 8pt spacing, consistent radius/shadow). Every Billing page
 * should be composed from these primitives so the whole product renders as
 * one design language.
 *
 * Exports: Button, PageHeader, ExecutiveSummary, StatGroup, DataTable,
 *          Stepper, StickyFooter, Modal, FormModal, ListToolbar,
 *          SearchInput, Field, Select, ActivityTimeline, CommunicationHistory
 */

import { Children, cloneElement, createContext, isValidElement, useContext, useEffect, useId, useLayoutEffect, useMemo, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { Link, useInRouterContext } from "react-router-dom";
import useMediaQuery, { BELOW_MD, BELOW_SM } from "../hooks/useMediaQuery";
import { parseInstant } from "../utils/billing-helpers";
import { getStoredUser } from "../api/client";
import { mayFollowLink } from "../config/roles";
import {
  ArrowLeft,
  MoreHorizontal,
  ChevronRight,
  ChevronDown,
  ChevronUp,
  ChevronsUpDown,
  Search,
  X,
  Check,
  Inbox,
  ArrowUp,
  ArrowDown,
  Mail,
  CreditCard,
  RotateCcw,
  Undo2,
  Ban,
  MessageSquare,
  FileCheck,
  RefreshCw,
  Clock,
  Paperclip,
  Filter,
  Download,
  FileText,
  Plus,
  AlertCircle,
} from "lucide-react";

// ExecutiveSummary lives in its own recharts-free module (executive-summary.jsx)
// so shared chains do not pull billing-ui just for the insight strip. Re-exported
// here for backward compatibility — see the file docstring there.
export { ExecutiveSummary } from "./executive-summary";
export { EmptyState, Skeleton, StatCard, StatusPill, StepTrack } from "./saas-ui";

/* ------------------------------------------------------------------ *
 * Hub accents — one literal, Tailwind-scannable class set per hub, so
 * each hub reads as a distinguishable but harmonious variation of the
 * same product rather than a same-brand-blue everywhere ("PageHeader"),
 * or four unrelated skins. Classes are written out in full (never built
 * from a template string) because Tailwind's build-time scanner only
 * emits CSS for class names it can see literally in source.
 *
 *   brand  — Financial Operations (unchanged existing blue)
 *   violet — Products & Pricing (adjacent hue, echoes the existing
 *            billing_admin "tax" domain accent for cross-app cohesion)
 *   slate  — Audit & Evidence (restrained graphite, fits compliance)
 *   teal   — System Health (calm monitoring green, echoes the existing
 *            billing_admin "collections" domain accent)
 */
export const HUB_ACCENTS = {
  brand: {
    iconChip: "bg-brand-50 text-brand-600",
    heroBorder: "border-t-4 border-t-brand-500",
    tabActive: "border-brand-500 bg-brand-50 text-brand-700",
    ring: "ring-brand-500/30",
  },
  violet: {
    iconChip: "bg-violet-50 text-violet-600",
    heroBorder: "border-t-4 border-t-violet-500",
    tabActive: "border-violet-500 bg-violet-50 text-violet-700",
    ring: "ring-violet-500/30",
  },
  slate: {
    iconChip: "bg-slate-100 text-slate-600",
    heroBorder: "border-t-4 border-t-slate-400",
    tabActive: "border-slate-500 bg-slate-100 text-slate-700",
    ring: "ring-slate-500/30",
  },
  teal: {
    iconChip: "bg-teal-50 text-teal-600",
    heroBorder: "border-t-4 border-t-teal-500",
    tabActive: "border-teal-500 bg-teal-50 text-teal-700",
    ring: "ring-teal-500/30",
  },
  navy: {
    iconChip: "bg-white/10 text-white",
    heroBorder: "border-t-4 border-t-white/30",
    tabActive: "border-white/30 bg-white/10 text-white",
    ring: "ring-white/20",
  },
};

function resolveAccent(accent) {
  return HUB_ACCENTS[accent] || HUB_ACCENTS.brand;
}

/* ------------------------------------------------------------------ *
 * Button
 * ------------------------------------------------------------------ */

const BUTTON_VARIANTS = {
  primary:
    "bg-linear-to-b from-brand-500 to-brand-700 text-white border border-brand-700/60 shadow-[inset_0_1px_0_rgba(255,255,255,0.22),0_1px_2px_rgba(29,78,216,0.35)] hover:from-brand-600 hover:to-brand-800 hover:shadow-[inset_0_1px_0_rgba(255,255,255,0.22),0_10px_20px_-8px_rgba(37,99,235,0.6)]",
  secondary:
    "bg-white border border-slate-200 text-slate-700 shadow-[0_1px_2px_rgba(15,23,42,0.05)] hover:border-brand-300 hover:bg-brand-50/50 hover:text-brand-700",
  ghost: "bg-transparent border-transparent text-slate-600 hover:bg-slate-100",
  danger: "bg-red-50 border border-red-200 text-red-700 hover:bg-red-100",
  // Irreversible actions (permanent delete): the solid red of ConfirmDialog's
  // confirm button, stronger than `danger`.
  destructive: "bg-red-600 border border-transparent text-white shadow-sm hover:bg-red-700",
  // Confirming money received (e.g. Mark as Paid). Use variants for colour --
  // never colour classes via className, which lose to the variant's own
  // background/text utilities in the generated stylesheet.
  success: "bg-emerald-600 border border-transparent text-white shadow-sm hover:bg-emerald-700",
};

const BUTTON_SIZES = {
  // max-sm:min-h-11 — 44px tap height on phones; desktop sizes unchanged.
  sm: "px-3 py-1.5 text-xs gap-1.5 rounded-lg max-sm:min-h-11",
  md: "px-4 py-2.5 text-sm gap-2 rounded-xl max-sm:min-h-11",
};

export function Button({
  variant = "secondary",
  size = "md",
  icon: Icon,
  loading = false,
  disabled = false,
  children,
  className = "",
  ...rest
}) {
  // `disabled` is pulled out of `rest` so a caller's explicit disabled={false}
  // can't be spread over it and re-enable the button while `loading`.
  return (
    <button
      type="button"
      className={`inline-flex items-center justify-center font-semibold transition-all duration-150 active:scale-[0.98] focus:outline-none focus-visible:ring-2 focus-visible:ring-brand/50 focus-visible:ring-offset-2 disabled:opacity-50 disabled:cursor-not-allowed ${
        BUTTON_VARIANTS[variant] || BUTTON_VARIANTS.secondary
      } ${BUTTON_SIZES[size] || BUTTON_SIZES.md} ${className}`}
      {...rest}
      disabled={loading || disabled}
    >
      {loading ? (
        <span className="h-3.5 w-3.5 animate-spin rounded-full border-2 border-current border-t-transparent" />
      ) : Icon ? (
        <Icon size={size === "sm" ? 14 : 16} />
      ) : null}
      {children}
    </button>
  );
}

/* ------------------------------------------------------------------ *
 * OverflowMenu — "⋯" button + menu of secondary actions
 * ------------------------------------------------------------------ */

// Where a fixed menu goes: under its button, or above it when there is no room below, always inside the window.
export function menuPlace(button, menu, view, { align = "right", direction = "down" } = {}) {
  const gap = 8;
  const below = view.height - button.bottom - gap;
  const above = button.top - gap;
  const up = direction === "up" ? above >= menu.height || above >= below : below < menu.height && above > below;
  const top = up ? button.top - gap - menu.height : button.bottom + gap;
  const left = align === "left" ? button.left : button.right - menu.width;
  return { up, top: Math.max(gap, Math.min(top, Math.max(gap, view.height - menu.height - gap))),
           left: Math.max(gap, Math.min(left, Math.max(gap, view.width - menu.width - gap))) };
}

// items: [{ key?, label, icon?, onClick, disabled?, danger? }]. The menu is drawn in a portal above the page, so a table's
// scroll box or a card's rounded corners can never cut it off (28 Dec 2026, item 51); it opens upward when there is no room
// below (direction="up" prefers that). Esc and an outside tap close it; arrow keys, Home and End move between items; focus
// goes into the menu when it opens and back to the button when it closes. Used by PageHeader on phones and by pages.
export function OverflowMenu({ items = [], label = "More actions", align = "right", direction = "down", className = "" }) {
  const [open, setOpen] = useState(false);
  const [place, setPlace] = useState(null);
  const rootRef = useRef(null);
  const buttonRef = useRef(null);
  const menuRef = useRef(null);
  const menuId = useId();

  const close = (refocus = true) => {
    setOpen(false);
    if (refocus) buttonRef.current?.focus();
  };

  useLayoutEffect(() => {
    if (!open) { setPlace(null); return undefined; }
    const put = () => {
      const button = buttonRef.current?.getBoundingClientRect();
      const menu = menuRef.current;
      if (!button || !menu) return;
      setPlace(menuPlace(button, { width: menu.offsetWidth, height: menu.offsetHeight },
        { width: window.innerWidth, height: window.innerHeight }, { align, direction }));
    };
    put();
    window.addEventListener("resize", put);
    window.addEventListener("scroll", put, true);       // any scrolling box, not only the window
    return () => {
      window.removeEventListener("resize", put);
      window.removeEventListener("scroll", put, true);
    };
  }, [open, align, direction]);

  useEffect(() => {
    if (!open) return undefined;
    const onPointer = (e) => {
      if (!rootRef.current?.contains(e.target) && !menuRef.current?.contains(e.target)) close(false);
    };
    const onKey = (e) => {
      if (e.key === "Escape") { e.stopPropagation(); close(); }
    };
    document.addEventListener("mousedown", onPointer);
    document.addEventListener("touchstart", onPointer);
    document.addEventListener("keydown", onKey);
    menuRef.current?.querySelector('[role="menuitem"]:not([disabled])')?.focus({ preventScroll: true });
    return () => {
      document.removeEventListener("mousedown", onPointer);
      document.removeEventListener("touchstart", onPointer);
      document.removeEventListener("keydown", onKey);
    };
  }, [open]);

  const onMenuKeyDown = (e) => {
    if (e.key === "Tab") { e.preventDefault(); close(); return; }
    if (!["ArrowDown", "ArrowUp", "Home", "End"].includes(e.key)) return;
    e.preventDefault();
    const entries = Array.from(menuRef.current?.querySelectorAll('[role="menuitem"]:not([disabled])') || []);
    if (!entries.length) return;
    const at = entries.indexOf(document.activeElement);
    const next = { ArrowDown: (at + 1) % entries.length, ArrowUp: (at - 1 + entries.length) % entries.length, Home: 0,
      End: entries.length - 1 }[e.key];
    entries[next].focus();
  };

  if (!items.length) return null;
  return (
    <div ref={rootRef} className={`relative ${className}`}>
      <button
        ref={buttonRef}
        type="button"
        aria-label={label}
        aria-haspopup="menu"
        aria-expanded={open}
        aria-controls={open ? menuId : undefined}
        onClick={() => setOpen((v) => !v)}
        className="inline-flex h-11 w-11 items-center justify-center rounded-xl border border-slate-200 bg-white text-slate-600 transition-colors hover:bg-slate-50 focus:outline-none focus-visible:ring-2 focus-visible:ring-brand/50"
      >
        <MoreHorizontal size={18} />
      </button>
      {open && createPortal(
        <div
          id={menuId}
          ref={menuRef}
          role="menu"
          aria-label={label}
          data-direction={place?.up ? "up" : "down"}
          onKeyDown={onMenuKeyDown}
          onClick={(e) => e.stopPropagation()}
          style={{ top: place?.top ?? 0, left: place?.left ?? 0 }}
          className="fixed z-[120] max-h-[calc(100vh-1rem)] w-64 max-w-[calc(100vw-1rem)] overflow-y-auto rounded-2xl border border-slate-200 bg-white p-1.5 text-left shadow-xl"
        >
          {items.map((item) => {
            const ItemIcon = item.icon;
            return (
              <button
                key={item.key || item.label}
                type="button"
                role="menuitem"
                disabled={item.disabled}
                title={item.hint || undefined}
                onClick={() => {
                  close();                 // focus is back on the button first, so a dialog it opens returns there too
                  item.onClick?.();
                }}
                className={`flex min-h-11 w-full items-center gap-2.5 rounded-xl px-3 text-left text-sm font-medium transition-colors focus:outline-none focus-visible:ring-2 focus-visible:ring-brand/50 disabled:cursor-not-allowed disabled:opacity-50 ${
                  item.danger ? "text-red-600 hover:bg-red-50" : "text-slate-700 hover:bg-slate-100"
                }`}
              >
                {ItemIcon && <ItemIcon size={16} className="shrink-0" />}
                <span className="min-w-0 flex-1 truncate">{item.label}
                  {item.hint ? <span className="block whitespace-normal text-xs font-normal">{item.hint}</span> : null}</span>
              </button>
            );
          })}
        </div>,
        document.body,
      )}
    </div>
  );
}

/* ------------------------------------------------------------------ *
 * PageHeader — breadcrumb + title + description + actions + meta
 * ------------------------------------------------------------------ */

// Actions: either the legacy `actions` node (rendered as-is; it wraps on
// phones), or the structured `primaryAction` (a node, usually one primary
// <Button>) plus `moreActions` (OverflowMenu items). Structured actions show
// inline from sm up; below sm only the primary stays visible and the rest
// move into a "⋯" menu.
function HeaderActions({ actions, primaryAction, moreActions = [] }) {
  const isPhone = useMediaQuery(BELOW_SM);
  const structured = Boolean(primaryAction) || moreActions.length > 0;
  if (!actions && !structured) return null;
  return (
    <div className="flex min-w-0 max-w-full flex-wrap items-center gap-2 [&>div]:flex-wrap">
      {actions}
      {structured && isPhone && (
        <>
          {primaryAction}
          <OverflowMenu items={moreActions} />
        </>
      )}
      {structured && !isPhone && (
        <>
          {moreActions.map((item) => (
            <Button
              key={item.key || item.label}
              variant={item.danger ? "danger" : "secondary"}
              icon={item.icon}
              onClick={item.onClick}
              disabled={item.disabled}
            >
              {item.label}
            </Button>
          ))}
          {primaryAction}
        </>
      )}
    </div>
  );
}

// Lets a shell force one header treatment across every page it hosts (the
// super_admin shell sets "navy" so every page header matches its sidebar)
// without each page having to pass accent="navy". null = honor the page's own.
export const PageHeaderAccentContext = createContext(null);

// The sidebar's own gradient (BillingShell <aside>), shared so navy headers and
// hero banners are the exact same colour as the navigation beside them.
export const NAVY_SURFACE = "bg-linear-to-br from-[#0B1220] via-[#101B33] to-[#0A0F1F]";
// Breadcrumb link: client-side navigation inside the app's router (a real
// <a href>, so modifier-clicks and the unsaved-changes guard still work);
// a plain link where a component renders outside a router.
export function CrumbLink({ href, children, className = "" }) {
  // 44px tap height on phones (the breadcrumb row's bottom margin shrinks to match).
  const linkClass = `transition-colors hover:text-brand-600 ${className} max-sm:inline-flex max-sm:min-h-11 max-sm:items-center`;
  const routed = useInRouterContext();
  if (!mayFollowLink(getStoredUser()?.role, href)) return <span className={className}>{children}</span>;      // a page this role may not open
  return routed
    ? <Link to={href} className={linkClass}>{children}</Link>
    : <a href={href} className={linkClass}>{children}</a>;
}

export function PageHeader({
  crumbs = [],
  title,
  description,
  icon: Icon,
  actions,
  primaryAction,
  moreActions,
  meta,
  embedded = false,
  accent = "brand",
  className = "",
}) {
  const headerActions = <HeaderActions actions={actions} primaryAction={primaryAction} moreActions={moreActions} />;
  const hasActions = Boolean(actions || primaryAction || moreActions?.length);
  // A page mounted as a hub tab sits under the hub's own tab-aware header, so
  // repeating its title/description would stack two headers. Embedded mode
  // keeps only what the hub header can't carry: the page's count and actions.
  if (embedded) {
    if (!meta && !hasActions) return null;
    return (
      <div className={`flex flex-wrap items-center justify-between gap-3 ${className}`}>
        <div className="text-xs font-medium text-slate-500">{meta}</div>
        {hasActions && headerActions}
      </div>
    );
  }
  const forcedAccent = useContext(PageHeaderAccentContext);
  const effectiveAccent = forcedAccent || accent;
  const tone = resolveAccent(effectiveAccent);
  const isNavy = effectiveAccent === "navy";
  return (
    <div className={`rounded-3xl border p-4 card-shadow sm:p-6 ${isNavy ? `border-white/10 ${NAVY_SURFACE}` : "page-hero border-slate-200 bg-white"} ${className}`}>
      {crumbs.length > 0 && (
        <nav aria-label="Breadcrumb" className={`mb-1 flex items-center gap-1.5 text-xs font-medium sm:mb-3 ${isNavy ? "text-white/70" : "text-slate-500"}`}>
          {crumbs.map((crumb, idx) => {
            const isLast = idx === crumbs.length - 1;
            return (
              <span key={crumb.label + idx} className="inline-flex items-center gap-1.5">
                {idx > 0 && <ChevronRight size={13} className={`${isNavy ? "text-white/50" : "text-slate-300"}`} />}
                {!isLast && crumb.href ? (
                  <CrumbLink href={crumb.href} className={isNavy ? "hover:text-white" : "hover:text-brand-600"}>{crumb.label}</CrumbLink>
                ) : (
                  <span className={`font-semibold ${isLast ? (isNavy ? "text-white" : "text-slate-600") : ""}`}>{crumb.label}</span>
                )}
              </span>
            );
          })}
        </nav>
      )}
      <div className="flex flex-col gap-4 sm:gap-5 xl:flex-row xl:flex-nowrap xl:items-center xl:justify-between xl:gap-6">
        {/* Grid so that on phones the description runs full width under the
            icon + title row; from sm up it sits indented under the title as
            before. */}
        <div className={`grid min-w-0 items-start gap-x-3 sm:gap-x-4 ${Icon ? "grid-cols-[auto_minmax(0,1fr)]" : "grid-cols-1"}`}>
          {Icon && (
            // Calmer than the old solid brand-gradient chip — a soft accent
            // tint that can vary per hub instead of every page in the app
            // leading with an identical loud blue tile.
            <div className={`flex h-9 w-9 shrink-0 items-center justify-center rounded-xl sm:row-span-2 sm:h-11 sm:w-11 sm:rounded-2xl ${tone.iconChip}`}>
              <Icon size={21} className="h-4.5 w-4.5 sm:h-5.25 sm:w-5.25" />
            </div>
          )}
          <h1 className={`min-w-0 self-center wrap-break-word text-xl font-bold tracking-tight ${isNavy ? "text-white" : "text-slate-900"} sm:self-auto sm:text-2xl md:text-[1.75rem]`}>{title}</h1>
          {description && (
            <p className={`mt-1 max-w-2xl text-sm leading-relaxed ${isNavy ? "text-white/90" : "text-slate-500"} ${Icon ? "col-span-2 sm:col-span-1 sm:col-start-2" : ""}`}>{description}</p>
          )}
        </div>
        {/* Below xl the actions sit on their own row. Legacy `actions` (and
            their direct div children) wrap so nothing clips on phones;
            structured primaryAction/moreActions collapse into "⋯". */}
        {hasActions && headerActions}
      </div>
      {/* Secondary to the title by design — smaller, lighter weight, muted
          color — so a "Refreshed HH:MM:SS" stamp never competes with the
          page's actual title for attention. */}
      {meta && <div className={`mt-3 text-xs font-medium ${isNavy ? "text-white/70" : "text-slate-400"}`}>{meta}</div>}
    </div>
  );
}

/* ------------------------------------------------------------------ *
 * HubTabs — the tab row shared by every multi-section hub page
 * ------------------------------------------------------------------ */

// tabs: [{ key, label, icon }]. Each hub used to hand-roll this markup, and
// the copies had drifted (pill vs rounded shape, focus ring on some only).
// `accent` picks the hub's own tone for the active tab (see HUB_ACCENTS) so
// tabs read clearly as this hub's navigation, not a generic button row.
// role="tablist"/"tab"/aria-selected and the onClick contract are unchanged
// from the original hand-rolled markup — only the presentational classes
// were refined.
export function HubTabs({ tabs, active, onChange, label, accent = "brand", className = "mt-4" }) {
  const tone = resolveAccent(accent);
  const listRef = useRef(null);

  // Below md the row scrolls sideways instead of wrapping into several rows;
  // keep the selected tab in view (scrolls the row only, never the page).
  useEffect(() => {
    const list = listRef.current;
    const el = list?.querySelector('[aria-selected="true"]');
    if (!list || !el || list.scrollWidth <= list.clientWidth) return;
    const listRect = list.getBoundingClientRect();
    const elRect = el.getBoundingClientRect();
    if (elRect.left < listRect.left) list.scrollLeft -= listRect.left - elRect.left;
    else if (elRect.right > listRect.right) list.scrollLeft += elRect.right - listRect.right;
  }, [active, tabs.length]);

  return (
    <div
      ref={listRef}
      className={`flex max-w-full snap-x gap-1 overflow-x-auto rounded-2xl border border-slate-200 bg-white p-1 card-shadow md:inline-flex md:snap-none md:flex-wrap md:overflow-visible ${className}`}
      role="tablist"
      aria-label={label}
    >
      {tabs.map((tab) => {
        const Icon = tab.icon;
        const selected = active === tab.key;
        return (
          <button
            key={tab.key}
            type="button"
            role="tab"
            aria-selected={selected}
            onClick={() => onChange(tab.key)}
            className={`inline-flex min-h-11 shrink-0 snap-start items-center gap-1.5 whitespace-nowrap rounded-xl border px-3.5 py-2 text-sm font-semibold transition-colors focus:outline-none focus-visible:ring-2 focus-visible:ring-brand/50 md:min-h-0 md:whitespace-normal ${
              selected
                ? `${tone.tabActive} shadow-sm`
                : "border-transparent bg-transparent text-slate-500 hover:bg-slate-100 hover:text-slate-800"
            }`}
          >
            {Icon && <Icon size={15} />}
            {tab.label}
          </button>
        );
      })}
    </div>
  );
}

// The redesign brief's requested name for this same component — same
// implementation, so existing HubTabs call sites keep working unchanged
// while new code can reach for the more generic name.
export const TabBar = HubTabs;

/* ------------------------------------------------------------------ *
 * SectionCard — the standard section wrapper (title + description +
 * icon + actions slot + body), in three visual weights so a page can
 * finally distinguish "the number that matters most here" from "a
 * routine supporting table" instead of every section using the exact
 * same rounded-3xl/shadow/p-6 card regardless of importance:
 *
 *   hero     — the page's single most important panel: a hairline top
 *              accent in the hub's own tone, more generous padding, a
 *              slightly more considered shadow. Use at most once or
 *              twice per page.
 *   standard — everyday content: a real table, a form, a normal
 *              section. This is today's card, kept but tightened.
 *   quiet    — supporting/secondary material that should recede: a
 *              disclaimer, a "not integrated" notice, a dashed-border
 *              aside. No shadow, no solid border.
 *
 * Titles are normal-case semibold, not uppercase-tracked-wide — that
 * treatment is reserved for genuine metadata/labels (StatusBadge,
 * table headers), not repeated on every single section title in the
 * product.
 * ------------------------------------------------------------------ */

const SECTION_CARD_VARIANTS = {
  // p-4 on phones (team feedback T5: heavy padding wasted width); unchanged from sm up.
  hero: "rounded-3xl border border-slate-200 bg-white p-4 card-shadow sm:p-6 md:p-7",
  standard: "rounded-2xl border border-slate-200 bg-white p-4 card-shadow surface-hover sm:p-6",
  quiet: "rounded-2xl border border-dashed border-slate-200 bg-slate-50/60 p-4 sm:p-5",
};

const SECTION_CARD_TITLE_CLASSES = {
  hero: "text-lg font-bold text-slate-900",
  standard: "text-[15px] font-bold text-slate-900",
  quiet: "text-sm font-semibold text-slate-600",
};

const SECTION_CARD_ICON_CLASSES = {
  // hero's icon chip carries the hub accent (resolved below); standard and
  // quiet stay neutral so only the hero section pulls the eye toward color.
  standard: "bg-brand-50 text-brand-600 ring-1 ring-inset ring-brand-100",
  quiet: "bg-transparent text-slate-400",
};

export function SectionCard({
  title,
  description,
  icon: Icon,
  variant = "standard",
  accent = "brand",
  actions,
  meta,
  children,
  className = "",
  bodyClassName = "mt-4",
  // Desktop-only density for long form dialogs: from lg the card uses tighter
  // padding and a one-line header (icon, title, description). Phones are
  // unaffected.
  compact = false,
}) {
  const tone = resolveAccent(accent);
  const wrapperClasses = `${SECTION_CARD_VARIANTS[variant] || SECTION_CARD_VARIANTS.standard} ${
    variant === "hero" ? tone.heroBorder : ""
  } ${compact ? "lg:p-4" : ""} ${className}`;
  const hasHeader = Boolean(title || description || Icon || actions || meta);

  return (
    <div className={wrapperClasses}>
      {hasHeader && (
        <div className="flex flex-wrap items-start justify-between gap-3">
          {/* Grid: on phones description/meta run full width under the
              icon + title row (T5); from sm up they sit indented under the
              title as before. */}
          <div className={`grid min-w-0 items-start gap-x-3 ${Icon ? "grid-cols-[auto_minmax(0,1fr)]" : "grid-cols-1"} ${compact ? "lg:flex lg:flex-wrap lg:items-center lg:gap-x-2.5 lg:gap-y-0" : ""}`}>
            {Icon && (
              <div
                className={`flex h-8 w-8 shrink-0 items-center justify-center rounded-xl sm:row-span-3 sm:h-9 sm:w-9 ${compact ? "lg:h-7 lg:w-7 lg:rounded-lg" : ""} ${
                  variant === "hero" ? tone.iconChip : SECTION_CARD_ICON_CLASSES[variant] || SECTION_CARD_ICON_CLASSES.standard
                }`}
              >
                <Icon size={variant === "hero" ? 19 : 16} />
              </div>
            )}
            {title && <h3 className={`min-w-0 self-center wrap-break-word sm:self-auto ${SECTION_CARD_TITLE_CLASSES[variant] || SECTION_CARD_TITLE_CLASSES.standard}`}>{title}</h3>}
            {description && <p className={`mt-1 text-xs leading-relaxed text-slate-500 ${Icon ? "col-span-2 sm:col-span-1 sm:col-start-2" : ""} ${compact ? "lg:mt-0" : ""}`}>{description}</p>}
            {meta && <p className={`mt-1 text-xs font-medium text-slate-400 ${Icon ? "col-span-2 sm:col-span-1 sm:col-start-2" : ""}`}>{meta}</p>}
          </div>
          {actions && <div className="max-w-full shrink-0">{actions}</div>}
        </div>
      )}
      {children != null && <div className={hasHeader ? bodyClassName : ""}>{children}</div>}
    </div>
  );
}

/* ------------------------------------------------------------------ *
 * StatGroup — sectioned KPI panels
 * ------------------------------------------------------------------ */

export function StatGroup({ title, icon: Icon, children, gridClass = "kpi-rows grid gap-3 grid-cols-2 sm:gap-4 xl:grid-cols-4" }) {
  return (
    <section aria-label={title} className="space-y-3">
      <div className="flex items-center gap-2 px-1">
        {Icon && <Icon size={15} className="text-brand-500" />}
        <h2 className="text-sm font-bold uppercase tracking-wider text-slate-600">{title}</h2>
        <span className="h-px flex-1 bg-slate-200/70" />
      </div>
      <div className={gridClass}>{children}</div>
    </section>
  );
}

/* ------------------------------------------------------------------ *
 * DataTable — enterprise table
 * ------------------------------------------------------------------ */

const ALIGN_CLASSES = { left: "text-left", center: "text-center", right: "text-right" };

// Literal class strings so Tailwind v4's source scanner emits them. Building
// `${col.hideBelow}:table-cell` at runtime produced a bare `hidden` with no
// breakpoint override, so every hideBelow column was hidden at every width.
const HIDE_BELOW_CLASSES = {
  sm: "hidden sm:table-cell",
  md: "hidden md:table-cell",
  lg: "hidden lg:table-cell",
  xl: "hidden xl:table-cell",
  "2xl": "hidden 2xl:table-cell",
};

// Card roles for DataTable's phone layout. A column may set `mobileRole`
// explicitly ("title" | "badge" | "amount" | "meta" | "actions" | "hidden");
// otherwise: first column → title, first status-like column → badge, first
// numeric column → amount, unlabelled / "actions" columns → actions, rest →
// labelled meta. hideBelow is ignored here: cards have room for every field.
function resolveCardRoles(columns) {
  const roles = {};
  let hasBadge = false;
  let hasAmount = false;
  columns.forEach((col, idx) => {
    let role = col.mobileRole;
    if (!role) {
      const text = `${col.key} ${typeof col.label === "string" ? col.label : ""}`;
      if (idx === 0) role = "title";
      else if (col.label == null || col.label === "" || /\baction/i.test(text)) role = "actions";
      else if (!hasBadge && /status/i.test(text)) role = "badge";
      else if (!hasAmount && col.numeric) role = "amount";
      else role = "meta";
    }
    if (role === "badge") hasBadge = true;
    if (role === "amount") hasAmount = true;
    roles[col.key] = role;
  });
  return roles;
}

function DataTableCards({
  columns,
  data,
  loading,
  loadingRows,
  rowKey,
  onRowClick,
  selectedKeys,
  onSelectionChange,
  allSelected,
  someSelected,
  toggleAll,
  toggleRow,
  emptyTitle,
  emptyMessage,
  EmptyIcon,
  emptyAction,
  sortKey,
  sortDir,
  onSort,
}) {
  const roles = useMemo(() => resolveCardRoles(columns), [columns]);
  const sortableCols = columns.filter((col) => col.sortable);
  const byRole = (role) => columns.filter((col) => roles[col.key] === role);
  const cell = (col, row, idx) => (col.render ? col.render(row, idx) : row[col.key]);
  const titleCols = byRole("title");
  const badgeCols = byRole("badge");
  const amountCols = byRole("amount");
  const metaCols = byRole("meta");
  const actionCols = byRole("actions");

  if (loading) {
    return (
      <ul aria-busy="true" aria-label="Loading records" className="divide-y divide-slate-100">
        {Array.from({ length: Math.min(loadingRows, 4) }).map((_, i) => (
          <li key={`skeleton-${i}`} className="space-y-2.5 px-4 py-4" aria-hidden="true">
            <div className="h-4 w-2/3 animate-pulse rounded-md bg-slate-200/80" />
            <div className="h-3 w-1/2 animate-pulse rounded-md bg-slate-200/70" />
            <div className="grid grid-cols-2 gap-3">
              <div className="h-3 animate-pulse rounded-md bg-slate-200/60" />
              <div className="h-3 animate-pulse rounded-md bg-slate-200/60" />
            </div>
          </li>
        ))}
      </ul>
    );
  }

  if (data.length === 0) {
    return (
      <div className="flex flex-col items-center justify-center px-6 py-16 text-center">
        <EmptyIcon className="mb-3 h-10 w-10 text-slate-300" />
        <p className="mb-1 text-sm font-semibold text-slate-700">{emptyTitle}</p>
        {emptyMessage && <p className="max-w-sm text-xs text-slate-600">{emptyMessage}</p>}
        {emptyAction && <div className="mt-4">{emptyAction}</div>}
      </div>
    );
  }

  return (
    <>
      {onSelectionChange && (
        <label className="flex min-h-11 items-center gap-3 border-b border-slate-100 bg-slate-50/80 px-4 text-xs font-semibold uppercase tracking-wider text-slate-500">
          <input
            type="checkbox"
            aria-label="Select all rows"
            checked={allSelected}
            ref={(el) => { if (el) el.indeterminate = someSelected; }}
            onChange={toggleAll}
            className="h-5 w-5 rounded border-slate-300 accent-brand"
          />
          Select all
        </label>
      )}
      {/* Cards have no header row, so sortable columns get a sort menu and a
          direction toggle that call the same onSort as the table headers. */}
      {onSort && sortableCols.length > 0 && (
        <div className="flex items-center justify-end gap-2 border-b border-slate-100 px-4 py-2 text-sm text-slate-500">
          <label className="flex items-center gap-2">
            <span>Sort</span>
            <select
              value={sortKey ?? ""}
              onChange={(e) => { if (e.target.value) onSort(e.target.value); }}
              aria-label="Sort by"
              className="min-h-11 rounded-lg border border-slate-200 bg-white px-2 text-sm text-slate-700"
            >
              {!sortableCols.some((col) => col.key === sortKey) && <option value="">Default</option>}
              {sortableCols.map((col) => (
                <option key={col.key} value={col.key}>{typeof col.label === "string" ? col.label : col.key}</option>
              ))}
            </select>
          </label>
          <button
            type="button"
            onClick={() => { if (sortKey) onSort(sortKey); }}
            disabled={!sortableCols.some((col) => col.key === sortKey)}
            aria-label={sortDir === "asc" ? "Sort descending" : "Sort ascending"}
            className="inline-flex h-11 w-11 items-center justify-center rounded-lg border border-slate-200 bg-white text-slate-600 disabled:opacity-40"
          >
            {sortDir === "asc" ? <ArrowUp size={16} /> : <ArrowDown size={16} />}
          </button>
        </div>
      )}
      <ul className="divide-y divide-slate-100">
        {data.map((row, idx) => {
          const key = rowKey(row, idx);
          const selected = selectedKeys.includes(key);
          return (
            <li
              key={key}
              onClick={onRowClick ? () => onRowClick(row) : undefined}
              tabIndex={onRowClick ? 0 : undefined}
              onKeyDown={onRowClick ? (e) => {
                if (e.target !== e.currentTarget) return;
                if (e.key === "Enter" || e.key === " " || e.key === "Spacebar") {
                  e.preventDefault();
                  onRowClick(row);
                }
              } : undefined}
              className={`px-4 py-3.5 transition-colors ${
                onRowClick ? "cursor-pointer hover:bg-slate-50/70 focus:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-brand/50" : ""
              } ${selected ? "bg-brand-50/50" : ""}`}
            >
              <div className="flex items-start gap-3">
                {onSelectionChange && (
                  // 44x44 tap area around the 20px box; the click stays off the row.
                  <label className="-ml-3 -mt-3 flex h-11 w-11 shrink-0 items-center justify-center" onClick={(e) => e.stopPropagation()}>
                    <input
                      type="checkbox"
                      aria-label="Select row"
                      checked={selected}
                      onChange={() => toggleRow(key)}
                      onClick={(e) => e.stopPropagation()}
                      className="h-5 w-5 rounded border-slate-300 accent-brand"
                    />
                  </label>
                )}
                <div className="min-w-0 flex-1">
                  {/* [&_*]:min-w-0 lets cell renders built for wide table cells (icon +
                      text flex rows, max-w truncation) shrink to the card width. */}
                  <div className="flex items-start justify-between gap-3">
                    <div className="min-w-0 flex-1 text-sm font-semibold text-slate-900 wrap-anywhere [&_*]:min-w-0">
                      {titleCols.map((col) => <div key={col.key}>{cell(col, row, idx)}</div>)}
                    </div>
                    {badgeCols.length > 0 && (
                      <div className="flex shrink-0 flex-col items-end gap-1">
                        {badgeCols.map((col) => <div key={col.key}>{cell(col, row, idx)}</div>)}
                      </div>
                    )}
                  </div>
                  {amountCols.map((col) => (
                    <p key={col.key} className="mt-1.5 flex items-baseline gap-2">
                      <span className="text-base font-semibold tabular-nums text-slate-900">{cell(col, row, idx)}</span>
                      {typeof col.label === "string" && <span className="text-xs text-slate-500">{col.label}</span>}
                    </p>
                  ))}
                  {metaCols.length > 0 && (
                    <dl className="mt-2.5 grid grid-cols-2 gap-x-4 gap-y-2">
                      {metaCols.map((col) => (
                        <div key={col.key} className="min-w-0">
                          <dt className="text-xs font-medium text-slate-500">{col.label}</dt>
                          <dd className={`mt-0.5 text-sm text-slate-700 wrap-anywhere [&_*]:min-w-0 ${col.numeric ? "tabular-nums" : ""}`}>{cell(col, row, idx)}</dd>
                        </div>
                      ))}
                    </dl>
                  )}
                  {actionCols.length > 0 && (
                    // Row actions keep their own click handlers; stop the
                    // click here so it never also opens the row.
                    <div className="mt-3 flex flex-wrap items-center justify-end gap-2" onClick={(e) => e.stopPropagation()}>
                      {actionCols.map((col) => <div key={col.key}>{cell(col, row, idx)}</div>)}
                    </div>
                  )}
                </div>
              </div>
            </li>
          );
        })}
      </ul>
    </>
  );
}

export function DataTable({
  columns = [],
  data = [],
  loading = false,
  loadingRows = 8,
  rowKey = (row, idx) => row?.id ?? idx,
  onRowClick,
  selectedKeys = [],
  onSelectionChange,
  bulkActions = [],
  sortKey,
  sortDir,
  onSort,
  emptyTitle = "No records found",
  emptyMessage = "No records match your current filters.",
  emptyIcon: EmptyIcon = Inbox,
  emptyAction,
  // Optional accessible name for the table (visually hidden).
  caption,
  minWidth = 720,
  mobile = "auto",
  stickyHeader = true,
  striped = false,
  dense = false,
  footer,
  tableClassName = "",
  className = "",
}) {
  const allSelected = data.length > 0 && data.every((row) => selectedKeys.includes(rowKey(row)));
  const someSelected = selectedKeys.length > 0 && !allSelected;

  const toggleAll = () => {
    if (!onSelectionChange) return;
    if (allSelected) onSelectionChange([]);
    else onSelectionChange(data.map((row) => rowKey(row)));
  };

  const toggleRow = (key) => {
    if (!onSelectionChange) return;
    onSelectionChange(
      selectedKeys.includes(key) ? selectedKeys.filter((k) => k !== key) : [...selectedKeys, key]
    );
  };

  const SortIcon = ({ col }) => {
    if (!col.sortable) return null;
    const active = sortKey === col.key;
    if (!active) return <ChevronsUpDown size={13} className="ml-1 text-slate-300" />;
    return sortDir === "asc" ? (
      <ArrowUp size={13} className="ml-1 text-brand-500" />
    ) : (
      <ArrowDown size={13} className="ml-1 text-brand-500" />
    );
  };

  // Phones/small tablets: tables with more than 4 meaningful columns render as
  // stacked cards (see DataTableCards). `mobile="scroll"` keeps the table,
  // `mobile="cards"` forces cards; columns can opt out with mobileRole:"hidden".
  const isNarrow = useMediaQuery(BELOW_MD);
  const meaningfulColumns = columns.filter((col) => col.mobileRole !== "hidden").length;
  const useCards = isNarrow && (mobile === "cards" || (mobile === "auto" && meaningfulColumns > 4));

  return (
    <div className={`overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-[0_4px_20px_rgba(0,0,0,0.02)] ${className}`}>
      {selectedKeys.length > 0 && bulkActions.length > 0 && (
        <div className="flex flex-wrap items-center gap-2 border-b border-brand-100 bg-brand-50/60 px-4 py-2.5">
          <span className="text-xs font-semibold text-brand-700">{selectedKeys.length} selected</span>
          <span className="h-4 w-px bg-brand-200/70" />
          {bulkActions.map((action, idx) => (
            <Button key={idx} size="sm" variant="secondary" icon={action.icon} onClick={() => action.onClick(selectedKeys)}>
              {action.label}
            </Button>
          ))}
          <Button size="sm" variant="ghost" icon={X} onClick={() => onSelectionChange?.([])} aria-label="Clear selection">
            Clear
          </Button>
        </div>
      )}

      {useCards ? (
        <DataTableCards
          columns={columns}
          data={data}
          loading={loading}
          loadingRows={loadingRows}
          rowKey={rowKey}
          onRowClick={onRowClick}
          selectedKeys={selectedKeys}
          onSelectionChange={onSelectionChange}
          allSelected={allSelected}
          someSelected={someSelected}
          toggleAll={toggleAll}
          toggleRow={toggleRow}
          emptyTitle={emptyTitle}
          emptyMessage={emptyMessage}
          EmptyIcon={EmptyIcon}
          emptyAction={emptyAction}
          sortKey={sortKey}
          sortDir={sortDir}
          onSort={onSort}
        />
      ) : (
        <div
          className={`overflow-x-auto ${stickyHeader ? "max-h-[560px] overflow-y-auto" : ""}`}
          role={stickyHeader ? "region" : undefined}
          aria-label={stickyHeader ? "Data table, scrollable" : undefined}
          tabIndex={stickyHeader ? 0 : undefined}
        >
          {/* Below lg, minWidth keeps columns readable: the table scrolls
              sideways inside this container instead of squeezing columns.
              From lg up it is not applied, so desktop layout is unchanged. */}
          <table
            className={`w-full text-left text-sm max-lg:min-w-(--dt-min-w) ${tableClassName}`}
            style={minWidth ? { "--dt-min-w": `${minWidth}px` } : undefined}
            aria-busy={loading}
          >
            {caption && <caption className="sr-only">{caption}</caption>}
            <thead className={stickyHeader ? "sticky top-0 z-10" : ""}>
              <tr className="border-b border-slate-200 bg-slate-50/95 backdrop-blur text-[11px] font-semibold uppercase tracking-wider text-slate-500">
                {onSelectionChange && (
                  <th className="w-10 px-4 py-3">
                    <input
                      type="checkbox"
                      aria-label="Select all rows"
                      checked={allSelected}
                      ref={(el) => { if (el) el.indeterminate = someSelected; }}
                      onChange={toggleAll}
                      className="h-4 w-4 rounded border-slate-300 accent-brand"
                    />
                  </th>
                )}
                {columns.map((col) => {
                  // `numeric: true` right-aligns the column (unless the caller
                  // already set an explicit `align`) and puts tabular figures
                  // on its cells so stacked numbers line up on the digit
                  // instead of ragging left like prose.
                  const align = col.align || (col.numeric ? "right" : "left");
                  return (
                  <th
                    key={col.key}
                    scope="col"
                    style={col.width ? { width: col.width } : undefined}
                    className={`whitespace-normal px-4 py-3 ${ALIGN_CLASSES[align] || ALIGN_CLASSES.left} ${col.headerClassName || ""}${col.hideBelow ? ` ${HIDE_BELOW_CLASSES[col.hideBelow] || ""}` : ""}`}
                  >
                    {col.sortable ? (
                      <button
                        type="button"
                        onClick={() => onSort?.(col.key)}
                        className="inline-flex items-center gap-0.5 uppercase tracking-wider transition-colors hover:text-slate-600 focus:outline-none focus-visible:ring-2 focus-visible:ring-brand/50"
                        aria-label={`Sort by ${col.label}`}
                      >
                        {col.label}
                        <SortIcon col={col} />
                      </button>
                    ) : (
                      col.label
                    )}
                  </th>
                  );
                })}
              </tr>
            </thead>
            <tbody>
              {loading
                ? Array.from({ length: loadingRows }).map((_, i) => (
                    <tr key={`skeleton-${i}`} className="border-b border-slate-100 last:border-0" aria-hidden="true">
                      {onSelectionChange && <td className="px-4 py-3.5" />}
                      {columns.map((col) => (
                        <td key={col.key} className="px-4 py-3.5">
                          <div className="h-4 animate-pulse rounded-md bg-slate-200/80" style={{ width: `${60 + ((i * 7 + col.key.length * 13) % 34)}%` }} />
                        </td>
                      ))}
                    </tr>
                  ))
                : data.length === 0
                ? (
                    <tr>
                      <td colSpan={(columns.length + (onSelectionChange ? 1 : 0))}>
                        <div className="flex flex-col items-center justify-center px-6 py-16 text-center">
                          <EmptyIcon className="mb-3 h-10 w-10 text-slate-300" />
                          <p className="mb-1 text-sm font-semibold text-slate-700">{emptyTitle}</p>
                          {emptyMessage && <p className="max-w-sm text-xs text-slate-600">{emptyMessage}</p>}
                          {emptyAction && <div className="mt-4">{emptyAction}</div>}
                        </div>
                      </td>
                    </tr>
                  )
                : data.map((row, idx) => {
                    const key = rowKey(row, idx);
                    const selected = selectedKeys.includes(key);
                    return (
                      <tr
                        key={key}
                        onClick={onRowClick ? () => onRowClick(row) : undefined}
                        // Clickable rows must also be reachable/activatable by
                        // keyboard. Only react to keys pressed on the row itself
                        // so Enter/Space inside a cell's own control (checkbox,
                        // action button) keeps its native behaviour.
                        tabIndex={onRowClick ? 0 : undefined}
                        onKeyDown={onRowClick ? (e) => {
                          if (e.target !== e.currentTarget) return;
                          if (e.key === "Enter" || e.key === " " || e.key === "Spacebar") {
                            e.preventDefault();
                            onRowClick(row);
                          }
                        } : undefined}
                        className={`border-b border-slate-100 last:border-0 transition-colors ${
                          onRowClick ? "cursor-pointer focus:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-brand/50" : ""
                        } ${striped && idx % 2 === 1 ? "bg-slate-50/40" : ""} ${selected ? "bg-brand-50/50" : ""}`}
                      >
                        {onSelectionChange && (
                          <td className="px-4 py-3.5">
                            <input
                              type="checkbox"
                              aria-label="Select row"
                              checked={selected}
                              onChange={() => toggleRow(key)}
                              onClick={(e) => e.stopPropagation()}
                              className="h-4 w-4 rounded border-slate-300 accent-brand"
                            />
                          </td>
                        )}
                        {columns.map((col) => (
                          <td
                            key={col.key}
                            className={`whitespace-normal px-4 text-slate-700 ${dense ? "py-2.5" : "py-3.5"} ${ALIGN_CLASSES[col.align || (col.numeric ? "right" : "left")] || ALIGN_CLASSES.left}${col.numeric ? " tabular-nums" : ""}${col.hideBelow ? ` ${HIDE_BELOW_CLASSES[col.hideBelow] || ""}` : ""}`}
                          >
                            {col.render ? col.render(row, idx) : row[col.key]}
                          </td>
                        ))}
                      </tr>
                    );
                  })}
            </tbody>
          </table>
        </div>
      )}
      {footer && <div className="border-t border-slate-100">{footer}</div>}
    </div>
  );
}

/* ------------------------------------------------------------------ *
 * Stepper — multi-step wizard progress
 * ------------------------------------------------------------------ */

export function Stepper({ steps = [], current = 0, onSelect, className = "" }) {
  const listRef = useRef(null);
  const activeRef = useRef(null);
  const isPhone = useMediaQuery(BELOW_SM);

  // Keep the active step visible when the step row is wider than its card
  // (7 labelled steps overflow below ~1,400px). Scrolls the list
  // horizontally only — never the page — so pressing Next from the footer
  // doesn't jump the viewport.
  useEffect(() => {
    const list = listRef.current;
    const el = activeRef.current;
    if (!list || !el || list.scrollWidth <= list.clientWidth) return;
    const listRect = list.getBoundingClientRect();
    const elRect = el.getBoundingClientRect();
    if (elRect.left < listRect.left) list.scrollLeft -= listRect.left - elRect.left;
    else if (elRect.right > listRect.right) list.scrollLeft += elRect.right - listRect.right;
  }, [current, steps.length]);

  if (!steps.length) return null;

  // Phones: compact "Label · Step X of Y" with a segmented progress bar
  // instead of a sideways-scrolling row of labelled steps.
  if (isPhone) {
    const active = steps[Math.min(Math.max(current, 0), steps.length - 1)];
    return (
      <div className={className} role="group" aria-label="Wizard progress">
        <div className="flex items-baseline justify-between gap-3">
          <p className="min-w-0 truncate text-sm font-semibold text-slate-900" aria-current="step">{active?.label}</p>
          <p className="shrink-0 text-xs font-medium text-slate-500">
            Step {Math.min(current + 1, steps.length)} of {steps.length}
          </p>
        </div>
        <div className="mt-2 flex gap-1" aria-hidden="true">
          {steps.map((step, idx) => (
            <span
              key={step.key || step.label}
              className={`h-1.5 flex-1 rounded-full ${idx < current ? "bg-brand-300" : idx === current ? "bg-brand" : "bg-slate-200"}`}
            />
          ))}
        </div>
      </div>
    );
  }

  // overflow-x-auto + min-w-0: step labels never wrap, so on narrower
  // viewports the row scrolls instead of being clipped by the shell's
  // overflow-x-hidden (which hid the right-hand steps). -m-1/p-1 leaves room
  // for the focus ring inside the scroll container without shifting layout.
  return (
    <ol ref={listRef} tabIndex={0} className={`-m-1 flex min-w-0 items-center overflow-x-auto p-1 focus:outline-none focus-visible:ring-2 focus-visible:ring-brand/40 ${className}`} aria-label="Wizard progress">
      {steps.map((step, idx) => {
        const isDone = idx < current;
        const isActive = idx === current;
        const clickable = isDone && onSelect;
        return (
          <li
            key={step.key || step.label}
            ref={isActive ? activeRef : undefined}
            className="flex flex-[1_0_0%] items-center last:flex-none"
          >
            <button
              type="button"
              disabled={!clickable}
              onClick={clickable ? () => onSelect(idx) : undefined}
              className={`flex shrink-0 items-center gap-2.5 transition-colors focus:outline-none focus-visible:ring-2 focus-visible:ring-brand/50 rounded-xl ${
                clickable ? "cursor-pointer hover:opacity-80" : "cursor-default"
              }`}
              aria-current={isActive ? "step" : undefined}
            >
              <span
                className={`flex h-8 w-8 shrink-0 items-center justify-center rounded-full border-2 text-xs font-bold transition-all ${
                  isActive
                    ? "border-brand bg-brand text-white shadow-md"
                    : isDone
                    ? "border-brand-200 bg-brand-50 text-brand-600"
                    : "border-slate-200 bg-white text-slate-500"
                }`}
              >
                {isDone ? <Check size={14} /> : idx + 1}
              </span>
              <span className={`whitespace-nowrap text-sm font-semibold ${isActive ? "text-slate-900" : isDone ? "text-slate-600" : "text-slate-500"}`}>
                {step.label}
              </span>
            </button>
            {idx < steps.length - 1 && (
              <span className={`mx-3 h-px min-w-6 flex-1 ${idx < current ? "bg-brand-300" : "bg-slate-200"}`} aria-hidden="true" />
            )}
          </li>
        );
      })}
    </ol>
  );
}

/* ------------------------------------------------------------------ *
 * StickyFooter — fixed bottom action bar that reserves its own scroll
 * space. Renders an in-flow spacer sized to its own measured height (plus
 * a small breathing-room buffer) immediately before the fixed bar itself,
 * so whatever content precedes it in the page is never hidden underneath —
 * no per-page padding-bottom guesswork required.
 * ------------------------------------------------------------------ */

const STICKY_FOOTER_FALLBACK_HEIGHT = 96;
const STICKY_FOOTER_BREATHING_ROOM = 24;

export function StickyFooter({ children, className = "", contentClassName = "mx-auto flex max-w-6xl flex-wrap items-center justify-between gap-3" }) {
  const barRef = useRef(null);
  const [spacerHeight, setSpacerHeight] = useState(STICKY_FOOTER_FALLBACK_HEIGHT + STICKY_FOOTER_BREATHING_ROOM);

  useEffect(() => {
    const node = barRef.current;
    if (!node || typeof ResizeObserver === "undefined") return;
    const root = document.documentElement;
    const observer = new ResizeObserver((entries) => {
      const measured = entries[0]?.contentRect?.height;
      if (measured) setSpacerHeight(Math.ceil(measured) + STICKY_FOOTER_BREATHING_ROOM);
      // Publish the bar's full height so other fixed chrome (the AI
      // assistant launcher) can sit above it instead of on its actions.
      root.style.setProperty("--sticky-footer-h", `${Math.ceil(node.getBoundingClientRect().height)}px`);
    });
    observer.observe(node);
    return () => {
      observer.disconnect();
      root.style.removeProperty("--sticky-footer-h");
    };
  }, []);

  // The bar is position:fixed, so `right-0` pins it to the viewport edge even
  // when the AI assistant panel (a flex sibling of the shell's <main>) is open
  // and narrows the workspace — the bar then slid underneath the assistant
  // and covered its composer. End the bar at the right edge of the outermost
  // <main> instead. Without a measurable layout (tests, no shell) the
  // class-based right-0 stays in effect.
  const [barRight, setBarRight] = useState(null);
  useEffect(() => {
    const bar = barRef.current;
    if (!bar || typeof window === "undefined") return undefined;
    let workspace = null;
    for (let el = bar.parentElement; el; el = el.parentElement) {
      if (el.tagName === "MAIN") workspace = el;
    }
    if (!workspace) return undefined;
    const update = () => {
      const rect = workspace.getBoundingClientRect();
      setBarRight(rect.width > 0 ? Math.max(0, Math.round(window.innerWidth - rect.right)) : null);
    };
    update();
    window.addEventListener("resize", update);
    const observer = typeof ResizeObserver !== "undefined" ? new ResizeObserver(update) : null;
    observer?.observe(workspace);
    return () => {
      window.removeEventListener("resize", update);
      observer?.disconnect();
    };
  }, []);

  return (
    <>
      <div aria-hidden="true" style={{ height: spacerHeight }} />
      <div
        ref={barRef}
        className={`fixed inset-x-0 bottom-0 z-40 border-t border-slate-200 bg-white/95 px-4 pt-3 pb-[calc(0.75rem+env(safe-area-inset-bottom))] shadow-[0_-4px_24px_rgba(0,0,0,0.06)] backdrop-blur lg:left-72 ${className}`}
        style={barRight ? { right: barRight } : undefined}
      >
        <div className={contentClassName}>{children}</div>
      </div>
    </>
  );
}

/* ------------------------------------------------------------------ *
 * Modal — consistent, accessible overlay
 * ------------------------------------------------------------------ */

const MODAL_SIZES = { sm: "max-w-md", md: "max-w-lg", lg: "max-w-2xl", "3xl": "max-w-3xl", xl: "max-w-4xl" };
// size="drawer": a full-height sheet on the right, 1040px wide from lg and the whole screen below it.
const DRAWER_PANEL = "h-dvh max-h-dvh lg:max-w-[1040px]";
const DIALOG_PANEL = "max-h-[92dvh] rounded-t-3xl sm:rounded-3xl";
// Open Modals, oldest first (see the keyboard effect in Modal).
const OPEN_MODALS = [];
// Sizes that become a full-screen sheet on phones (forms and long content).
const FULLSCREEN_ON_PHONE = new Set(["lg", "3xl", "xl"]);

function getFocusableElements(container) {
  if (!container) return [];
  return Array.from(
    container.querySelectorAll(
      'a[href], button:not([disabled]), textarea:not([disabled]), input:not([disabled]), select:not([disabled]), [tabindex]:not([tabindex="-1"])'
    )
  ).filter((el) => el.offsetParent !== null);
}

export function Modal({
  open,
  onClose,
  title,
  description,
  icon: Icon,
  children,
  footer,
  size = "md",
  closeOnBackdrop = true,
  ariaLabel,
  // Optional, for form dialogs: a node shown in the header (e.g. a
  // "Section 2 of 4" chip), a back arrow instead of the close button on
  // phones, and a ref to the scrolling body (see useActiveSection).
  headerAside,
  // "danger" tints the icon chip red for destructive dialogs, "warning" amber.
  tone = "default",
  mobileBack = false,
  backLabel = "Back",
  bodyRef,
  // Form dialogs: from lg, the same denser fields as FormSection (shorter
  // controls, tighter label gap). Phones unchanged.
  dense = false,
}) {
  const panelRef = useRef(null);
  const isPhone = useMediaQuery(BELOW_SM);
  const showBack = mobileBack && isPhone;
  const triggerRef = useRef(null);
  // onClose is normally a fresh inline arrow function on every render of the
  // caller. Reading it through a ref (instead of putting it in the effect's
  // dependency array) keeps the effect below from tearing down and
  // re-running on every keystroke typed into the modal -- its cleanup
  // refocuses the original trigger element, which was previously stealing
  // focus away from whatever field the user was typing into after the very
  // first character (SUB-02: "Create Plan form loses input after typing").
  const onCloseRef = useRef(onClose);
  useEffect(() => { onCloseRef.current = onClose; }, [onClose]);

  // A layout effect, not a passive one: the Esc / Tab handlers must exist in
  // the same commit that puts the dialog on screen. With useEffect there was a
  // window where the dialog was visible but Esc did nothing (it made the
  // "closes on Esc" quotation test flaky on slow CI runners).
  useLayoutEffect(() => {
    if (!open) return;
    // Remember whatever had focus before the modal opened so it can be
    // restored on close (e.g. the "New Organization" button that triggered it).
    triggerRef.current = document.activeElement;
    // Stacked dialogs (e.g. Tax Groups → Members): only the top-most one
    // handles Esc / Tab, and the page stays scroll-locked until the last closes.
    const stackId = {};
    OPEN_MODALS.push(stackId);

    const onKey = (e) => {
      if (OPEN_MODALS[OPEN_MODALS.length - 1] !== stackId) return;
      if (e.key === "Escape") {
        onCloseRef.current?.();
        return;
      }
      if (e.key !== "Tab") return;
      // Minimal focus trap: keep Tab/Shift+Tab cycling within the panel.
      const focusable = getFocusableElements(panelRef.current);
      if (focusable.length === 0) return;
      const first = focusable[0];
      const last = focusable[focusable.length - 1];
      if (e.shiftKey && document.activeElement === first) {
        e.preventDefault();
        last.focus();
      } else if (!e.shiftKey && document.activeElement === last) {
        e.preventDefault();
        first.focus();
      }
    };
    document.addEventListener("keydown", onKey);
    document.body.style.overflow = "hidden";
    return () => {
      document.removeEventListener("keydown", onKey);
      OPEN_MODALS.splice(OPEN_MODALS.indexOf(stackId), 1);
      if (OPEN_MODALS.length === 0) document.body.style.overflow = "";
      if (triggerRef.current && typeof triggerRef.current.focus === "function") {
        triggerRef.current.focus();
      }
    };
    // Deliberately NOT depending on onClose -- see onCloseRef above.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open]);

  useEffect(() => {
    if (open) panelRef.current?.focus();
  }, [open]);

  if (!open) return null;

  return createPortal(
    <div
      className={`fixed inset-0 z-[100] flex p-0 ${size === "drawer" ? "items-stretch justify-end" : "items-end justify-center sm:items-center sm:p-6"}`}
      role="dialog"
      aria-modal="true"
      aria-label={ariaLabel || title}
    >
      <div
        className="absolute inset-0 bg-slate-900/50 backdrop-blur-sm"
        onClick={closeOnBackdrop ? onClose : undefined}
        aria-hidden="true"
      />
      <div
        ref={panelRef}
        tabIndex={-1}
        // Phones: a bottom sheet (sm/md sizes) or a full-screen sheet (lg/xl),
        // with the header and footer fixed and only the body scrolling, so the
        // footer's primary action is always visible. Unchanged from sm up.
        className={`relative flex w-full flex-col overflow-hidden bg-white shadow-2xl outline-none ${size === "drawer" ? DRAWER_PANEL : `${DIALOG_PANEL} ${
          FULLSCREEN_ON_PHONE.has(size) ? "max-sm:h-dvh max-sm:max-h-dvh max-sm:rounded-none" : ""
        } ${MODAL_SIZES[size] || MODAL_SIZES.md}`}`}
      >
        <div className="flex items-start justify-between gap-3 border-b border-slate-100 px-4 py-3 pt-[max(0.75rem,env(safe-area-inset-top))] sm:gap-4 sm:px-6 sm:py-5">
          <div className={`flex min-w-0 gap-3 ${showBack ? "items-center self-center" : "items-start"}`}>
            {showBack && (
              <button
                type="button"
                onClick={onClose}
                aria-label={backLabel}
                className="-ml-2 inline-flex h-11 w-11 shrink-0 items-center justify-center rounded-lg text-slate-600 transition-colors hover:bg-slate-100 focus:outline-none focus-visible:ring-2 focus-visible:ring-brand/50"
              >
                <ArrowLeft size={20} />
              </button>
            )}
            {Icon && (
              <span className={`flex h-9 w-9 shrink-0 items-center justify-center rounded-xl sm:h-10 sm:w-10 ${tone === "danger" ? "bg-red-50 text-red-600" : tone === "warning" ? "bg-amber-50 text-amber-500" : "bg-brand-50 text-brand-600"}`}>
                <Icon size={20} />
              </span>
            )}
            <div className="min-w-0">
              <h2 className="wrap-break-word text-base font-bold text-slate-900 sm:text-lg">{title}</h2>
              {description && <p className="mt-0.5 text-sm text-slate-500">{description}</p>}
            </div>
          </div>
          {headerAside && <div className="ml-auto flex shrink-0 items-center self-center">{headerAside}</div>}
          {!showBack && (
            <button
              type="button"
              onClick={onClose}
              aria-label="Close dialog"
              className="-mr-2 inline-flex h-11 w-11 shrink-0 items-center justify-center rounded-lg text-slate-500 transition-colors hover:bg-slate-100 hover:text-slate-600 focus:outline-none focus-visible:ring-2 focus-visible:ring-brand/50 sm:mr-0 sm:h-auto sm:w-auto sm:p-1.5"
            >
              <X size={18} />
            </button>
          )}
        </div>
        <div ref={bodyRef} className={`flex-1 overflow-y-auto overscroll-contain px-4 py-4 sm:px-6 sm:py-5 ${footer ? "" : "pb-[calc(1rem+env(safe-area-inset-bottom))] sm:pb-5"} ${dense ? FORM_SECTION_DENSE : ""}`}>{children}</div>
        {footer && (
          <div className="flex flex-wrap items-center justify-end gap-2 border-t border-slate-100 bg-slate-50/60 px-4 pt-3 pb-[calc(0.75rem+env(safe-area-inset-bottom))] max-sm:[&>*]:min-h-11 max-sm:[&>*]:flex-1 sm:gap-3 sm:px-6 sm:py-4">
            {footer}
          </div>
        )}
      </div>
    </div>,
    document.body
  );
}

/* ------------------------------------------------------------------ *
 * FormModal — opinionated Modal wrapper for create/resolve/cancel
 * flows. Adds a labelled form body, an error banner slot, and a busy
 * footer (Cancel + primary submit). Escape and backdrop-close are
 * suppressed while `busy` so in-flight submissions can't be dismissed.
 * ------------------------------------------------------------------ */

export function FormModal({
  open,
  onClose,
  onSubmit,
  title,
  description,
  icon,
  size = "md",
  busy = false,
  error = null,
  errorId,
  submitLabel = "Save",
  submitDisabled = false,
  submitIcon: SubmitIcon = Check,
  cancelLabel = "Cancel",
  children,
}) {
  const guardedClose = busy ? undefined : onClose;
  const formId = useId();
  return (
    <Modal
      open={open}
      onClose={guardedClose}
      closeOnBackdrop={!busy}
      title={title}
      description={description}
      icon={icon}
      size={size}
      ariaLabel={title}
      // Actions live in the Modal footer (always visible; only the fields
      // scroll). The submit button is tied to the form via form={formId}.
      footer={
        <>
          <Button variant="secondary" onClick={guardedClose} disabled={busy}>
            {cancelLabel}
          </Button>
          <Button variant="primary" type="submit" form={formId} loading={busy} disabled={submitDisabled} icon={busy ? undefined : SubmitIcon}>
            {submitLabel}
          </Button>
        </>
      }
    >
      {error && (
        <div
          role="alert"
          id={errorId}
          className="mb-4 flex items-start gap-2 rounded-lg border border-red-200 bg-red-50 p-3 text-sm text-red-700"
        >
          <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" />
          <span>{error}</span>
        </div>
      )}
      <form
        id={formId}
        onSubmit={(e) => {
          e.preventDefault();
          if (!busy && !submitDisabled) onSubmit?.(e);
        }}
      >
        <fieldset disabled={busy} className="space-y-4">
          {children}
        </fieldset>
      </form>
    </Modal>
  );
}

/* ------------------------------------------------------------------ *
 * ListToolbar — the standard list-page action bar: search, filter
 * toggle, refresh on the left; export actions, arbitrary extras, and
 * one primary CTA on the right. Replaces per-page hand-rolled button
 * stacks in refunds/write-offs/collections-receivables/promise-to-pay.
 * ------------------------------------------------------------------ */

export function ListToolbar({
  search,
  onSearchChange,
  searchPlaceholder = "Search…",
  filtersOpen = false,
  onToggleFilters,
  showFilters = true,
  onRefresh,
  refreshing = false,
  onExportCsv,
  onExportJson,
  primaryLabel,
  onPrimary,
  primaryIcon: PrimaryIcon = Plus,
  filterSheet,
  activeFilterCount = 0,
  filterSheetTitle = "Filters",
  children,
}) {
  // Optional filter sheet: when a page passes `filterSheet` (its filter
  // controls), phones/small tablets open them in a bottom sheet from the
  // Filters button; desktop keeps the page's inline toggle (onToggleFilters).
  const isNarrow = useMediaQuery(BELOW_MD);
  const [sheetOpen, setSheetOpen] = useState(false);
  const useSheet = Boolean(filterSheet) && isNarrow;
  const filterActive = useSheet ? sheetOpen : filtersOpen;
  const onFilterClick = useSheet ? () => setSheetOpen(true) : onToggleFilters;
  const iconButton = "inline-flex min-h-11 min-w-11 items-center justify-center rounded-xl border p-2.5 transition-colors focus:outline-none focus-visible:ring-2 focus-visible:ring-brand/50 sm:min-h-0 sm:min-w-0";
  return (
    <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
      <div className="flex min-w-0 flex-1 basis-full items-center gap-2 sm:basis-auto sm:gap-3">
        <SearchInput value={search} onChange={onSearchChange} placeholder={searchPlaceholder} className="min-w-0 flex-1 sm:max-w-md" />
        {showFilters && onFilterClick && (
          <button
            type="button"
            onClick={onFilterClick}
            aria-label={`${filterActive ? "Hide filters" : "Show filters"}${activeFilterCount > 0 ? ` (${activeFilterCount} active)` : ""}`}
            aria-expanded={filterActive}
            className={`relative ${iconButton} ${
              filterActive || activeFilterCount > 0
                ? "border-brand-200 bg-brand-50 text-brand-600"
                : "border-slate-200 text-slate-500 hover:bg-slate-50"
            }`}
          >
            <Filter size={18} />
            {activeFilterCount > 0 && (
              <span className="absolute -right-1.5 -top-1.5 flex h-5 min-w-5 items-center justify-center rounded-full bg-brand-600 px-1 text-xs font-bold leading-none text-white">
                {activeFilterCount}
              </span>
            )}
          </button>
        )}
        {onRefresh && (
          <button
            type="button"
            onClick={onRefresh}
            disabled={refreshing}
            aria-label="Refresh"
            className={`${iconButton} border-slate-200 text-slate-500 hover:bg-slate-50 disabled:opacity-50`}
          >
            <RefreshCw size={18} className={refreshing ? "animate-spin" : ""} />
          </button>
        )}
      </div>
      <div className="flex items-center gap-2">
        {onExportJson && (
          <button
            type="button"
            onClick={onExportJson}
            aria-label="Export as JSON"
            title="Export JSON"
            className={`${iconButton} border-slate-200 text-slate-500 hover:bg-slate-50`}
          >
            <Download size={18} />
          </button>
        )}
        {onExportCsv && (
          <button
            type="button"
            onClick={onExportCsv}
            aria-label="Export as CSV"
            title="Export CSV"
            className={`${iconButton} border-slate-200 text-slate-500 hover:bg-slate-50`}
          >
            <FileText size={18} />
          </button>
        )}
        {children}
        {primaryLabel && onPrimary && (
          <Button variant="primary" onClick={onPrimary} icon={PrimaryIcon}>
            {primaryLabel}
          </Button>
        )}
      </div>
      {useSheet && (
        <Modal
          open={sheetOpen}
          onClose={() => setSheetOpen(false)}
          title={filterSheetTitle}
          icon={Filter}
          size="md"
          footer={
            <Button variant="primary" onClick={() => setSheetOpen(false)}>
              Done
            </Button>
          }
        >
          <div className="space-y-4">{filterSheet}</div>
        </Modal>
      )}
    </div>
  );
}

/* ------------------------------------------------------------------ *
 * SearchInput — instant / debounced search
 * ------------------------------------------------------------------ */

export function SearchInput({ value, onChange, placeholder = "Search…", className = "", debounceMs = 300, ...rest }) {
  const [display, setDisplay] = useState(value ?? "");
  const first = useRef(true);

  useEffect(() => {
    if (value !== display) setDisplay(value ?? "");
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [value]);

  useEffect(() => {
    if (first.current) {
      first.current = false;
      return;
    }
    if (!debounceMs) {
      onChange(display);
      return;
    }
    const t = setTimeout(() => onChange(display), debounceMs);
    return () => clearTimeout(t);
  }, [display, debounceMs]); // eslint-disable-line react-hooks/exhaustive-deps

  return (
    <div className={`relative ${className}`}>
      <Search size={16} className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-slate-500" />
      <input
        type="search"
        value={display}
        onChange={(e) => setDisplay(e.target.value)}
        placeholder={placeholder}
        aria-label={placeholder}
        className="w-full rounded-xl border border-slate-200 bg-white py-2.5 pl-9 pr-8 text-sm text-slate-800 placeholder:text-slate-500 transition-colors focus:border-brand-300 focus:outline-none focus:ring-2 focus:ring-brand/30 [&::-webkit-search-cancel-button]:hidden [&::-webkit-search-decoration]:hidden"
        {...rest}
      />
      {display && (
        <button
          type="button"
          onClick={() => {
            setDisplay("");
            onChange?.("");
          }}
          aria-label="Clear search"
          className="absolute right-2.5 top-1/2 -translate-y-1/2 rounded-md p-0.5 text-slate-500 hover:text-slate-600 focus:outline-none focus:ring-2 focus:ring-brand/30"
        >
          <X size={14} />
        </button>
      )}
    </div>
  );
}

/* ------------------------------------------------------------------ *
 * Field + Select — form primitives
 * ------------------------------------------------------------------ */

// Shared look for text inputs/textarea. Disabled controls read as clearly
// unavailable (muted fill, dashed border, not-allowed cursor) instead of
// looking almost filled in (team feedback T6).
export const FORM_CONTROL_CLASS =
  "block w-full rounded-xl border border-slate-200 bg-white px-3.5 py-2.5 text-sm text-slate-800 placeholder:text-slate-500 transition-colors focus:border-brand-300 focus:outline-none focus:ring-2 focus:ring-brand/30 disabled:cursor-not-allowed disabled:border-dashed disabled:border-slate-300 disabled:bg-slate-100 disabled:text-slate-500";

// Field: `required` adds the single "*" marker (pair with one <RequiredNote />
// per form — no "(optional)" labels, T7).
export function Field({ label, htmlFor, required, error, hint, children, className = "" }) {
  return (
    <div className={className}>
      {label && (
        <label htmlFor={htmlFor} className="mb-1.5 block text-xs font-semibold uppercase tracking-wider text-slate-600">
          {label}
          {required && <span className="ml-0.5 text-red-500">*</span>}
        </label>
      )}
      {children}
      {error ? (
        <p className="mt-1.5 text-xs font-medium text-red-600" role="alert">{error}</p>
      ) : hint ? (
        <p className="mt-1.5 text-xs text-slate-500">{hint}</p>
      ) : null}
    </div>
  );
}

// A chosen label longer than this may not fit one line of a narrow field, so it is wrapped (28 Dec 2026, item 65).
const LONG_LABEL = 20;

export function Select({ value, onChange, options = [], placeholder = "All", className = "", ...rest }) {
  const chosen = options.find((o) => String(o.value) === String(value ?? ""))?.label ?? placeholder;
  const label = typeof chosen === "string" ? chosen : "";
  // A native select shows one cut-off line. For a long label the same text is drawn, wrapped, by the box behind it (as CSS
  // content, so it is not read out twice) and the select lies over it with see-through text. The full text is also the title.
  const long = label.length > LONG_LABEL;
  return (
    <div data-label={long ? label : undefined}
      className={`relative ${className} ${long ? `rounded-xl bg-white before:block before:min-h-[2.625rem] before:whitespace-normal before:wrap-break-word before:py-2.5 before:pl-3.5 before:pr-9 before:text-sm before:content-[attr(data-label)] ${rest.disabled ? "before:text-slate-500" : "before:text-slate-700"}` : ""}`}>
      <select
        title={label || undefined}
        value={value ?? ""}
        onChange={(e) => onChange?.(e.target.value)}
        className={`${long ? "absolute inset-0 h-full !bg-transparent !text-transparent [&>option]:text-slate-800" : ""} w-full cursor-pointer appearance-none rounded-xl border border-slate-200 bg-white py-2.5 pl-3.5 pr-9 text-sm text-slate-700 transition-colors focus:border-brand-300 focus:outline-none focus:ring-2 focus:ring-brand/30 disabled:cursor-not-allowed disabled:border-dashed disabled:border-slate-300 disabled:bg-slate-100 disabled:text-slate-500`}
        {...rest}
      >
        {placeholder && <option value="">{placeholder}</option>}
        {options.map((opt) => (
          <option key={opt.value} value={opt.value} disabled={opt.disabled}>
            {opt.label}
          </option>
        ))}
      </select>
      <ChevronDown size={15} className="pointer-events-none absolute right-3 top-1/2 -translate-y-1/2 text-slate-500" />
    </div>
  );
}

export { ChevronUp, ChevronDown };

/* ------------------------------------------------------------------ *
 * Form layout + mobile form-page pattern
 * ------------------------------------------------------------------ */

// One column on phones, two from sm (three from lg with cols={3}). Rows align
// to the top so a wrapping label never drags its neighbour's input (T1).
const FORM_GRID_COLS = {
  4: "grid-cols-1 sm:grid-cols-2 lg:grid-cols-4",
  1: "grid-cols-1",
  2: "grid-cols-1 sm:grid-cols-2",
  3: "grid-cols-1 sm:grid-cols-2 lg:grid-cols-3",
};

// `dense`: from lg, rows sit closer (gap-y-3). Phones unchanged.
export function FormGrid({ cols = 2, dense = false, className = "", children }) {
  return <div className={`grid items-start gap-4 ${dense ? "lg:gap-y-3" : ""} ${FORM_GRID_COLS[cols] || FORM_GRID_COLS[2]} ${className}`}>{children}</div>;
}

// One section of a long form dialog (the customer-form pattern): a
// SectionCard marked for useActiveSection. Phones: the standard card (p-4,
// full-width description). From lg: compact padding and a one-line header so
// sectioned forms stay close to their unsectioned height.
// From lg the fields inside are slightly denser too: shorter controls and
// label spacing (desktop only; phones keep the 44px+ touch sizes).
export const FORM_SECTION_DENSE =
  "lg:[&_label]:mb-1 lg:[&_input:not([type=checkbox]):not([type=radio])]:py-2 lg:[&_select]:py-2 lg:[&_textarea]:py-2";

export function FormSection({ title, description, icon, children, className = "" }) {
  return (
    <div data-form-section className={`${FORM_SECTION_DENSE} ${className}`}>
      <SectionCard title={title} description={description} icon={icon} compact className="lg:py-3" bodyClassName="mt-4 lg:mt-3">
        {children}
      </SectionCard>
    </div>
  );
}

// For long forms split into sections: which section (1-based) is at the top
// of the scrolling container, and how many there are. Sections are the
// container's descendants marked with data-form-section.
export function useActiveSection(scrollRef) {
  const [state, setState] = useState({ index: 1, total: 0 });
  useEffect(() => {
    const el = scrollRef.current;
    if (!el) return undefined;
    const update = () => {
      const sections = Array.from(el.querySelectorAll("[data-form-section]"));
      const edge = el.getBoundingClientRect().top + 24;
      let index = 1;
      sections.forEach((section, i) => {
        if (section.getBoundingClientRect().top <= edge) index = i + 1;
      });
      // At the very end the last section may be too short to reach the top.
      if (sections.length && el.scrollTop + el.clientHeight >= el.scrollHeight - 2) index = sections.length;
      setState((prev) => (prev.index === index && prev.total === sections.length ? prev : { index, total: sections.length }));
    };
    update();
    el.addEventListener("scroll", update, { passive: true });
    return () => el.removeEventListener("scroll", update);
  });
  return state;
}

// The one "* Required" note a form shows (T7).
export function RequiredNote({ className = "" }) {
  return (
    <p className={`text-xs text-slate-600 ${className}`}>
      <span className="text-red-500">*</span> Required
    </p>
  );
}

// Sticky context bar for create/edit pages on phones: back, title and
// "Step X of Y", pinned under the app top bar while the form scrolls (T4).
// Hidden from sm up, where the page's own header stays in view.
// No negative top margin: inside the padded <main>, sticky top-0 resolves at
// the padding edge, so pulling the bar into the padding made it overlap the
// next element once pinned.
export function FormPageBar({ title, onBack, backLabel = "Back", step, totalSteps, className = "" }) {
  return (
    <div
      className={`sticky top-0 z-30 -mx-4 mb-4 flex min-h-14 items-center gap-1 border-b border-slate-200 bg-white/95 px-2 backdrop-blur sm:hidden ${className}`}
    >
      {onBack && (
        <button
          type="button"
          onClick={onBack}
          aria-label={backLabel}
          className="inline-flex h-11 w-11 shrink-0 items-center justify-center rounded-xl text-slate-600 transition-colors hover:bg-slate-100 focus:outline-none focus-visible:ring-2 focus-visible:ring-brand/50"
        >
          <ArrowLeft size={20} />
        </button>
      )}
      <p className="min-w-0 flex-1 truncate px-1 text-base font-semibold text-slate-900">{title}</p>
      {step != null && totalSteps != null && (
        <span className="shrink-0 rounded-full bg-slate-100 px-2.5 py-1 text-xs font-semibold text-slate-600">
          Step {step} of {totalSteps}
        </span>
      )}
    </div>
  );
}

// Sticky Cancel + primary action bar for create/edit pages, built on
// StickyFooter (safe-area padding; publishes --sticky-footer-h). Buttons
// share the width on phones and sit right-aligned from sm up.
export function FormActionBar({
  onCancel,
  cancelLabel = "Cancel",
  primaryLabel = "Save",
  onPrimary,
  primaryIcon,
  form,
  busy = false,
  disabled = false,
  secondary,
}) {
  return (
    <StickyFooter contentClassName="mx-auto flex max-w-6xl items-center justify-end gap-2 sm:gap-3 max-sm:[&>*]:flex-1 max-sm:[&>*]:min-h-11">
      {secondary}
      {onCancel && (
        <Button variant="secondary" onClick={onCancel} disabled={busy}>
          {cancelLabel}
        </Button>
      )}
      <Button
        variant="primary"
        type={form ? "submit" : "button"}
        form={form}
        onClick={onPrimary}
        loading={busy}
        disabled={disabled}
        icon={busy ? undefined : primaryIcon}
      >
        {primaryLabel}
      </Button>
    </StickyFooter>
  );
}

// Page frame for module settings pages: the shared PageHeader plus the
// page's sections, inside the shell's own padding (no second padded layer).
// One settings card for every module Settings page (was copied into each
// page). The card title is the visible <label> of the first native control.
export function SettingsField({ label, icon: Icon, children, description }) {
  const uid = useId();
  const labelId = `${uid}-label`;
  let controlId = null;
  const content = Children.map(children, (child) => {
    if (!isValidElement(child) || !["input", "select", "textarea"].includes(child.type)) return child;
    if (controlId) return child;
    controlId = child.props.id || `${uid}-control`;
    return child.props.id ? child : cloneElement(child, { id: controlId });
  });
  return (
    <div role={controlId ? undefined : "group"} aria-labelledby={controlId ? undefined : labelId}
      className="bg-white border border-slate-200 rounded-3xl p-6">
      <div className="flex items-center gap-3 mb-4">
        <div className="h-10 w-10 rounded-xl bg-gradient-to-r from-brand to-brand-hover text-white flex items-center justify-center">
          <Icon size={20} />
        </div>
        <div>
          <h3 className="text-base font-semibold text-slate-800">
            <label id={labelId} htmlFor={controlId || undefined}>{label}</label>
          </h3>
          {description && <p className="text-xs text-slate-500 mt-0.5">{description}</p>}
        </div>
      </div>
      {content}
    </div>
  );
}

// Subscriptions / Payments settings saved before their rules were enforced
// carry no "_settings_version" (the server stamps it on every save). Those
// rules stay off until the page is saved again; until then this banner asks
// the admin to review the page (it disappears after the first save).
export const SETTINGS_REVIEW_VERSION = 2;

export function needsSettingsReview(blob) {
  if (!blob || typeof blob !== "object") return false;
  const saved = Object.keys(blob).some((k) => k !== "_settings_version");
  return saved && !(Number(blob._settings_version) >= SETTINGS_REVIEW_VERSION);
}

export function SettingsReviewBanner({ show, children }) {
  if (!show) return null;
  return (
    <div role="status" className="mb-6 rounded-lg border border-amber-200 bg-amber-50 p-4 text-sm text-amber-800">
      <p className="font-semibold">Review your settings</p>
      <p className="mt-1">{children}</p>
    </div>
  );
}

export function SettingsPageShell({ title, description, icon, crumbs = [], children }) {
  return (
    <div className="space-y-6">
      <PageHeader crumbs={crumbs} title={title} description={description} icon={icon} />
      <div>{children}</div>
    </div>
  );
}

// Pinned save bar for settings pages, which save the whole page at once:
// the page's own actions (Refresh / Discard / Save, passed as children)
// plus whether anything is unsaved, so Save stays in reach from every
// section. Buttons are 44px on phones; `compactStatus` hides the status
// text on phones when a page has three actions.
export function SettingsSaveBar({ hasChanges, saved = false, compactStatus = false, children }) {
  return (
    <StickyFooter contentClassName="mx-auto flex max-w-6xl items-center gap-2 sm:gap-3 max-sm:[&_button]:min-h-11">
      <p role="status" aria-live="polite" className={`min-w-0 flex-1 text-sm font-medium max-sm:line-clamp-2 max-sm:text-xs sm:truncate ${compactStatus ? "max-sm:hidden" : ""}`}>
        {saved ? (
          <span className="text-emerald-700">Saved</span>
        ) : hasChanges ? (
          <span className="text-amber-700">Unsaved changes</span>
        ) : (
          <span className="text-slate-500">No changes</span>
        )}
      </p>
      {/* Wraps rather than overflowing if the actions ever outgrow the bar. */}
      <div className={`flex min-w-0 flex-wrap items-center justify-end gap-2 ${compactStatus ? "max-sm:ml-auto" : ""}`}>{children}</div>
    </StickyFooter>
  );
}

// Actions row for a hand-rolled scrolling dialog panel: sticks to the bottom
// of the panel so Save/Create is always visible while the fields scroll.
// The default bleed matches a `p-5 sm:p-8` panel; pass className to adjust.
// Sticky offsets are measured inside the scroll container's padding, so the
// negative bottom (= panel padding) is what makes the bar sit flush.
export function DialogActions({
  children,
  className = "-bottom-5 -mx-5 -mb-5 px-5 pb-[calc(1.25rem+env(safe-area-inset-bottom))] sm:-bottom-8 sm:-mx-8 sm:-mb-8 sm:px-8 sm:pb-8",
}) {
  return (
    <div
      className={`sticky z-10 mt-6 flex flex-wrap items-center justify-end gap-2 border-t border-slate-100 bg-white pt-4 max-sm:[&>*]:flex-1 sm:gap-3 ${className}`}
    >
      {children}
    </div>
  );
}

// Unsaved-changes guard for create/edit forms. While `dirty`:
//  - reload / tab close / external navigation shows the browser's prompt;
//  - clicking an in-app link (sidebar, breadcrumbs, cards) asks first.
// The app uses <BrowserRouter> (no data router), so React Router's
// useBlocker is unavailable and the browser Back button is not intercepted.
export function useUnsavedChangesGuard(dirty, message = "You have unsaved changes. Leave this page and discard them?") {
  const messageRef = useRef(message);
  messageRef.current = message;

  useEffect(() => {
    if (!dirty) return undefined;
    const onBeforeUnload = (e) => {
      e.preventDefault();
      e.returnValue = "";
    };
    const onClickCapture = (e) => {
      if (e.defaultPrevented || e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
      const link = e.target.closest?.("a[href]");
      if (!link || link.target === "_blank" || link.hasAttribute("download")) return;
      const url = new URL(link.href, window.location.href);
      if (url.origin !== window.location.origin) return;
      if (url.pathname === window.location.pathname && url.search === window.location.search) return;
      if (!window.confirm(messageRef.current)) {
        e.preventDefault();
        e.stopPropagation();
      }
    };
    window.addEventListener("beforeunload", onBeforeUnload);
    document.addEventListener("click", onClickCapture, true);
    return () => {
      window.removeEventListener("beforeunload", onBeforeUnload);
      document.removeEventListener("click", onClickCapture, true);
    };
  }, [dirty]);
}

/* ------------------------------------------------------------------ *
 * ActivityTimeline + CommunicationHistory — normalized enterprise
 * activity/communication feeds. Callers map their own already-fetched
 * data (status history, a timeline API, audit logs, email history,
 * etc.) into the flat entry shapes below; these components own icon/
 * tone resolution, dedup, same-timestamp grouping, and the empty
 * state, so every detail page renders activity and communications the
 * same way instead of each re-implementing its own timeline markup.
 * ------------------------------------------------------------------ */

function formatTimelineTimestamp(value) {
  if (!value) return "—";
  const date = parseInstant(value);               // server times without a zone are UTC
  if (!date) return "—";
  return date.toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });
}

const TIMELINE_ICON_RULES = [
  [/email|reminder|open/, Mail],
  [/payment|paid/, CreditCard],
  [/refund/, RotateCcw],
  [/credit/, Undo2],
  [/write.?off|cancel|void/, Ban],
  [/note/, MessageSquare],
  [/creat|draft|sav/, FileCheck],
  [/status/, RefreshCw],
];

function resolveTimelineIcon(eventType = "") {
  const key = String(eventType).toLowerCase();
  const rule = TIMELINE_ICON_RULES.find(([pattern]) => pattern.test(key));
  return rule ? rule[1] : Clock;
}

const TIMELINE_TONE_RULES = [
  [/paid|delivered|allocated|approved|issued/, "bg-emerald-100 text-emerald-700 border-emerald-200"],
  [/sent|email|open/, "bg-blue-100 text-blue-700 border-blue-200"],
  [/overdue|failed|bounced|rejected/, "bg-red-100 text-red-700 border-red-200"],
  [/reminder|partial/, "bg-amber-100 text-amber-700 border-amber-200"],
  [/cancel|void|write.?off/, "bg-slate-100 text-slate-600 border-slate-200"],
];

function resolveTimelineTone(status = "", eventType = "") {
  const key = String(status || eventType).toLowerCase();
  const rule = TIMELINE_TONE_RULES.find(([pattern]) => pattern.test(key));
  return rule ? rule[1] : "bg-brand-50 text-brand-700 border-brand-100";
}

/**
 * entries: Array<{ id, eventType, title, description, timestamp, actor,
 * status, recipient, amount }>. Newest first; entries sharing the exact
 * same timestamp render as one visual group.
 */
export function ActivityTimeline({ entries = [], emptyMessage = "No activity recorded yet." }) {
  const groups = useMemo(() => {
    const seen = new Set();
    const deduped = entries.filter((entry) => {
      if (!entry || seen.has(entry.id)) return false;
      seen.add(entry.id);
      return true;
    });
    const sorted = [...deduped].sort((a, b) => parseInstant(b.timestamp || 0) - parseInstant(a.timestamp || 0));
    const out = [];
    sorted.forEach((entry) => {
      const last = out[out.length - 1];
      if (last && entry.timestamp && last.timestamp === entry.timestamp) {
        last.items.push(entry);
      } else {
        out.push({ timestamp: entry.timestamp, items: [entry] });
      }
    });
    return out;
  }, [entries]);

  if (groups.length === 0) {
    return (
      <div className="rounded-xl border border-dashed border-slate-200 bg-slate-50/60 p-8 text-center">
        <Clock size={28} className="mx-auto mb-2 text-slate-300" />
        <p className="text-sm font-medium text-slate-500">{emptyMessage}</p>
      </div>
    );
  }

  return (
    <ol className="space-y-4">
      {groups.map((group, gi) => (
        <li key={group.timestamp || gi} className="space-y-2">
          {group.items.map((entry) => {
            const Icon = resolveTimelineIcon(entry.eventType);
            const tone = resolveTimelineTone(entry.status, entry.eventType);
            return (
              <div key={entry.id} className="flex items-start gap-3">
                <span className={`mt-0.5 flex h-8 w-8 shrink-0 items-center justify-center rounded-full border ${tone}`}>
                  <Icon size={14} />
                </span>
                <div className="min-w-0 flex-1 rounded-xl border border-slate-100 bg-white px-3.5 py-2.5">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <p className="text-sm font-semibold text-slate-800">{entry.title}</p>
                    <span className="whitespace-nowrap text-xs text-slate-500">{formatTimelineTimestamp(entry.timestamp)}</span>
                  </div>
                  {entry.description && <p className="mt-0.5 text-xs text-slate-500">{entry.description}</p>}
                  {(entry.actor || entry.recipient || entry.amount !== undefined) && (
                    <div className="mt-1 flex flex-wrap items-center gap-x-3 gap-y-0.5 text-xs text-slate-500">
                      {entry.actor && <span>By {entry.actor}</span>}
                      {entry.recipient && <span>To {entry.recipient}</span>}
                      {entry.amount !== undefined && entry.amount !== null && entry.amount !== "" && <span>{entry.amount}</span>}
                    </div>
                  )}
                </div>
              </div>
            );
          })}
        </li>
      ))}
    </ol>
  );
}

const COMMUNICATION_STATUS_TONE = {
  delivered: "bg-emerald-100 text-emerald-700 border-emerald-200",
  sent: "bg-blue-100 text-blue-700 border-blue-200",
  opened: "bg-violet-100 text-violet-700 border-violet-200",
  failed: "bg-red-100 text-red-700 border-red-200",
  recorded: "bg-slate-100 text-slate-600 border-slate-200",
};

function resolveCommunicationTone(status) {
  return COMMUNICATION_STATUS_TONE[String(status || "").toLowerCase()] || COMMUNICATION_STATUS_TONE.recorded;
}

/**
 * entries: Array<{ id, type, recipient, subject, status, createdAt,
 * sentAt, deliveredAt, openedAt, failedAt, reminderNumber, attachments,
 * providerResponse, preview }>. Fields the backend doesn't populate are
 * simply omitted from the row rather than shown as empty placeholders.
 */
export function CommunicationHistory({ entries = [], emptyMessage = "No communications sent yet." }) {
  if (!entries || entries.length === 0) {
    return (
      <div className="rounded-xl border border-dashed border-slate-200 bg-slate-50/60 p-8 text-center">
        <Mail size={28} className="mx-auto mb-2 text-slate-300" />
        <p className="text-sm font-medium text-slate-500">{emptyMessage}</p>
      </div>
    );
  }

  return (
    <ul className="space-y-3">
      {entries.map((entry) => {
        const status = String(entry.status || "recorded").toLowerCase();
        const tone = resolveCommunicationTone(status);
        return (
          <li key={entry.id} className="rounded-xl border border-slate-100 bg-white p-3.5">
            <div className="flex flex-wrap items-start justify-between gap-2">
              <div className="min-w-0">
                <div className="flex flex-wrap items-center gap-2">
                  <span className={`inline-flex items-center rounded-full border px-2 py-0.5 text-[11px] font-semibold capitalize ${tone}`}>
                    {status}
                  </span>
                  <span className="text-xs font-medium text-slate-500">{entry.type || "Communication"}</span>
                  {entry.reminderNumber && (
                    <span className="inline-flex items-center rounded-full border border-amber-200 bg-amber-50 px-2 py-0.5 text-[11px] font-semibold text-amber-700">
                      Reminder #{entry.reminderNumber}
                    </span>
                  )}
                </div>
                <p className="mt-1 truncate text-sm font-semibold text-slate-800" title={entry.subject || ""}>{entry.subject || "—"}</p>
                <p className="text-xs text-slate-500">To {entry.recipient || "—"}</p>
              </div>
              <span className="whitespace-nowrap text-xs text-slate-500">{formatTimelineTimestamp(entry.createdAt)}</span>
            </div>

            {(entry.sentAt || entry.deliveredAt || entry.openedAt || entry.failedAt) && (
              <div className="mt-2 flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-slate-500">
                {entry.sentAt && <span>Sent {formatTimelineTimestamp(entry.sentAt)}</span>}
                {entry.deliveredAt && <span>Delivered {formatTimelineTimestamp(entry.deliveredAt)}</span>}
                {entry.openedAt && <span>Opened {formatTimelineTimestamp(entry.openedAt)}</span>}
                {entry.failedAt && <span className="font-medium text-red-600">Failed {formatTimelineTimestamp(entry.failedAt)}</span>}
              </div>
            )}

            {entry.preview && <p className="mt-2 text-xs text-slate-500">{entry.preview}</p>}
            {entry.providerResponse && (
              <p className="mt-2 rounded-lg bg-slate-50 px-2.5 py-1.5 text-xs text-slate-500">Provider: {entry.providerResponse}</p>
            )}
            {Array.isArray(entry.attachments) && entry.attachments.length > 0 && (
              <div className="mt-2 flex flex-wrap items-center gap-1.5">
                {entry.attachments.map((att, i) => (
                  <span key={i} className="inline-flex items-center gap-1 rounded-md border border-slate-200 bg-slate-50 px-2 py-0.5 text-[11px] text-slate-600">
                    <Paperclip size={11} /> {typeof att === "string" ? att : att?.name || `Attachment ${i + 1}`}
                  </span>
                ))}
              </div>
            )}
          </li>
        );
      })}
    </ul>
  );
}

/** A main button that is never silently off: when `reason` is set it is disabled and the reason stands next to it, on hover
 *  and in its description (item 142). */
export function ReasonButton({ reason, children, ...rest }) {
  const uid = useId();
  return (
    <span className="flex min-w-0 flex-wrap items-center gap-x-3 gap-y-1" title={reason || undefined}>
      <Button variant="primary" disabled={!!reason} aria-describedby={reason ? uid : undefined} {...rest}>{children}</Button>
      {reason ? <span id={uid} data-testid="disabled-reason" className="text-xs font-medium text-slate-700">{reason}</span> : null}
    </span>
  );
}
