import NoAccessNotice from "./NoAccessNotice";
import ReadOnlyNote from "./ReadOnlyNote";
import MfaOffBanner from "./MfaOffBanner";
import { useMfaSettings } from "../service/mfaSettings";
import { useId, useState, useEffect, useRef, lazy, Suspense } from "react";
import { prefetchHandlers } from "../routePrefetch";
import usePaymentCounts from "../service/paymentCounts";
import { lastTabOf } from "./lastTab";
import useApprovalCounts from "../hooks/useApprovalCounts";
import useWaitingTitle from "../hooks/useWaitingTitle";
import { FINANCE_APPROVER_NAV } from "./financeApproverNav";
import { createPortal } from "react-dom";
import { Link, Navigate, useLocation, useNavigate } from "react-router-dom";
import DisplayNameDialog from "./DisplayNameDialog";
import MyProfileDialog from "./MyProfileDialog";
import {
  X,
  ChevronDown,
  ShieldAlert,
  ShieldCheck,
  LayoutDashboard,
  FileText,
  TrendingUp,
  SlidersHorizontal,
  Users,
  History,
  Package,
  Tags,
  CreditCard,
  Layers,
  ListChecks,
  ListFilter,
  Percent,
  DollarSign,
  Landmark,
  FileSignature,
  CircleDollarSign,
  UserCheck,
  Plus,
  Calendar,
  ClipboardCheck,
  Receipt,
  WalletCards,
  Undo2,
  ScrollText,
  ClipboardList,
  HandCoins,
  Settings,
  Building2,
  UserCog,
  Power,
  Bell,
  Activity,
  Mail,
  HelpCircle,
  Gauge,
  Globe2,
  AlertTriangle,
  ChevronsLeft,
  ChevronsRight,
  LogOut,
  Link2,
  Scale,
  Shield,
  BadgeCheck,
  Repeat,
} from "lucide-react";
import { useAuth } from "../context/AuthContext";
import useCapabilities from "../hooks/useCapabilities";
import { loadGlobalBillingConfig, subscribeBillingConfigInvalidation } from "../service/billingConfigCache";
import { ROLE_LABELS, platformRolesOf, hasAnyPlatformRole } from "../config/roles";
import useCockpitStatus from "../hooks/useCockpitStatus";
import useIsDesktopViewport from "../hooks/useIsDesktopViewport";
import TopBar from "./TopBar";
import PrivilegedSessionBanner from "./PrivilegedSessionBanner";
import TriageStrip from "./TriageStrip";
import CommandPalette from "./CommandPalette";
import TrialBanner from "./TrialBanner";
import useSubscriptionLock, { SUBSCRIPTION_PAGE } from "./useSubscriptionLock";
import { PageHeaderAccentContext } from "./billing-ui";
import { displayNameOf, initialsOf, labelOf } from "../utils/userIdentity";

export const NAV_SECTIONS = [
  {
    label: "Overview",
    icon: LayoutDashboard,
    children: [
      { label: "Dashboard", href: "/billing", icon: LayoutDashboard },
      { label: "Reports", href: "/billing/reports", icon: FileText },
      { label: "Forecast", href: "/billing/reports/forecast", icon: TrendingUp },
      { label: "Settings", href: "/billing/settings", icon: SlidersHorizontal },
    ],
  },
  {
    label: "Customers",
    icon: Users,
    children: [
      { label: "Dashboard", href: "/billing/customers/dashboard", icon: LayoutDashboard },
      { label: "Customer List", href: "/billing/customers", icon: Users },
      { label: "Billing History", href: "/billing/customers/billing-history", icon: History },
      { label: "Reports", href: "/billing/customers/reports", icon: FileText },
      { label: "Profitability", href: "/billing/customers/profitability", icon: TrendingUp },
      { label: "Settings", href: "/billing/customers/settings", icon: SlidersHorizontal },
    ],
  },
  {
    label: "Products",
    icon: Package,
    children: [
      { label: "Dashboard", href: "/billing/products/dashboard", icon: LayoutDashboard },
      { label: "Product List", href: "/billing/products", icon: Package },
      { label: "Categories", href: "/billing/products/categories", icon: Tags },
      { label: "Per-unit products", href: "/billing/usage-billing", icon: TrendingUp },
      { label: "Product Pricing Plans", href: "/billing/products/pricing-plans", icon: CreditCard },
      { label: "Reports", href: "/billing/products/reports", icon: FileText },
      { label: "Settings", href: "/billing/products/settings", icon: SlidersHorizontal },
    ],
  },
  {
    label: "Pricing",
    icon: Tags,
    children: [
      { label: "Dashboard", href: "/billing/pricing/dashboard", icon: LayoutDashboard },
      { label: "Price Lists", href: "/billing/pricing/price-lists", icon: Tags },
      { label: "Pricing Plans", href: "/billing/pricing", icon: CreditCard },
      { label: "Tier Management", href: "/billing/pricing/tier-management", icon: Layers },
      { label: "Pricing Rules", href: "/billing/pricing/pricing-rules", icon: ListFilter },
      { label: "Discount Engine", href: "/billing/pricing/discounts", icon: Percent },
      { label: "Currency Pricing", href: "/billing/pricing/currency-pricing", icon: DollarSign },
      { label: "Tax Pricing", href: "/billing/pricing/tax-pricing", icon: Landmark },
      { label: "Reports", href: "/billing/pricing/reports", icon: FileText },
      { label: "Settings", href: "/billing/pricing/settings", icon: SlidersHorizontal },
    ],
  },
  {
    label: "Quotations",
    icon: FileText,
    children: [
      { label: "Dashboard", href: "/billing/quotations/dashboard", icon: LayoutDashboard },
      { label: "Quotation List", href: "/billing/quotations", icon: FileText },
      { label: "Reports", href: "/billing/quotations/reports", icon: FileText },
      { label: "Settings", href: "/billing/quotations/settings", icon: SlidersHorizontal },
    ],
  },
  {
    label: "Contracts",
    icon: FileSignature,
    children: [
      { label: "Dashboard", href: "/billing/contracts/dashboard", icon: LayoutDashboard },
      { label: "Contract List", href: "/billing/contracts", icon: FileSignature },
      { label: "Retainers", href: "/billing/retainers", icon: CircleDollarSign },
      { label: "Reports", href: "/billing/contracts/reports", icon: FileText },
      { label: "Settings", href: "/billing/contracts/settings", icon: SlidersHorizontal },
    ],
  },
  {
    label: "Subscriptions",
    icon: UserCheck,
    children: [
      { label: "Dashboard", href: "/billing/subscriptions/dashboard", icon: LayoutDashboard },
      { label: "Subscription List", href: "/billing/subscriptions", icon: UserCheck },
      { label: "Plans", href: "/billing/subscriptions/plans", icon: Package },
      { label: "Create Subscription", href: "/billing/subscriptions/create", icon: Plus },
      { label: "Reports", href: "/billing/subscriptions/reports", icon: FileText },
      { label: "Settings", href: "/billing/subscriptions/settings", icon: SlidersHorizontal },
    ],
  },
  {
    label: "Invoicing",
    icon: CreditCard,
    children: [
      { label: "Invoice Dashboard", href: "/billing/invoices/dashboard", icon: LayoutDashboard },
      { label: "Create Invoice", href: "/billing/invoices/create", icon: Plus },
      { label: "Invoice List", href: "/billing/invoices", icon: CreditCard },
      { label: "Invoice Schedule", href: "/billing/invoice-schedules", icon: Calendar },
      { label: "Credit Note Dashboard", href: "/billing/credit-notes/dashboard", icon: LayoutDashboard },
      { label: "Credit Notes", href: "/billing/credit-notes", icon: ClipboardCheck },
      { label: "Debit Notes", href: "/billing/debit-notes", icon: ClipboardCheck },
      { label: "Reports", href: "/billing/invoicing/reports", icon: FileText },
      { label: "Settings", href: "/billing/invoices/settings", icon: SlidersHorizontal },
    ],
  },
  {
    label: "Payments",
    icon: Receipt,
    children: [
      { label: "Payment Dashboard", href: "/billing/payments/dashboard", icon: LayoutDashboard },
      { label: "Payment List", href: "/billing/payments", icon: Receipt },
      // R3 follow-up 3: org_admin reaches the merged Stripe screen from the Payments & Integrations footer group;
      // billing_admin has no footer group, so the same screen is listed here for that role only.
      { label: "Stripe", href: "/billing/payments/stripe", icon: Link2, billingAdminOnly: true, match: ["/billing/payments/stripe-connect"] },
      // Item 372: two pages, one entry. It opens the tab used last (`tabs`, the first one to begin with).
      { label: "Receivables", href: "/billing/collections-receivables", icon: WalletCards, match: ["/billing/collections"], count: "receivables",
        tabs: ["/billing/collections/dashboard", "/billing/collections-receivables"] },
      { label: "Credits", href: "/billing/credits", icon: CircleDollarSign },
      { label: "Refunds", href: "/billing/refunds", icon: Undo2, count: "refunds", tabs: ["/billing/refunds/dashboard", "/billing/refunds"] },
      { label: "Write-offs", href: "/billing/write-offs", icon: ScrollText, count: "write-offs", tabs: ["/billing/write-offs/dashboard", "/billing/write-offs"] },
      { label: "Disputes", href: "/billing/disputes", icon: ShieldAlert, notForAuditor: true, count: "disputes" },
      { label: "Dunning", href: "/billing/dunning", icon: ClipboardList },
      { label: "Dunning Levels", href: "/billing/dunning/levels", icon: Layers },
      { label: "Promise to Pay", href: "/billing/promise-to-pay", icon: HandCoins, count: "promises" },
      { label: "Reports", href: "/billing/payments/reports", icon: FileText },
      { label: "Settings", href: "/billing/payments/settings", icon: SlidersHorizontal },
    ],
  },
  {
    label: "Tax",
    icon: CircleDollarSign,
    children: [
      // Also the nearest item for any /billing/tax page without a link of its own.
      // 23 Dec 2026: Tax overview (status + setup steps), then the manual (legacy) pages, then Governed tax. Same links as before.
      { label: "Tax overview", href: "/billing/tax/dashboard", icon: LayoutDashboard, match: ["/billing/tax", "/billing/tax/governance/overview"] },
      // Manual (legacy) tax: shown only while an entity of the organization is on the LEGACY regime.
      { label: "Manual tax rates", href: "/billing/tax", icon: CircleDollarSign, legacyTaxOnly: true, exact: true },
      { label: "Manual tax settings", href: "/billing/tax/configuration", icon: Settings, legacyTaxOnly: true },
      // The governed Overview page is "Tax overview" (above); Governed tax opens at its first Setup page, and stays current on every other governed page.
      { label: "Governed tax", href: "/billing/tax/governance/entities", icon: ShieldCheck, match: ["/billing/tax/governance"] },
      { label: "Exceptions", href: "/billing/tax/exceptions", icon: ShieldAlert },
      // The one place for tax reports; Governed tax > Reports links here.
      { label: "Reports", href: "/billing/tax/reports", icon: FileText },
      { label: "Settings", href: "/billing/tax/settings", icon: SlidersHorizontal },
    ],
  },
];

// Flat, non-collapsible super_admin sidebar (replaces the accordion
// treatment above, which org_admin/billing_admin still use unchanged).
// Consolidated from 34 accordion entries down to 8 direct links per the
// reviewed Section 0 plan — everything else moved into in-page tabs of
// the hub page it conceptually belongs to (routes were never deleted from
// App.jsx, only demoted from a direct sidebar link to a tab).
export const SUPER_ADMIN_NAV_SECTIONS = [
  {
    label: "Command Center",
    items: [
      { label: "My actions", href: "/super-admin/my-actions", icon: ListChecks },
      // The hub opens the governance, tenant-health, notifications and launch-readiness pages (its lenses and bell link).
      { label: "Command Center Hub", href: "/super-admin/command-center", icon: Gauge,
        match: ["/super-admin/governance", "/super-admin/tenant-health", "/super-admin/notifications", "/super-admin/launch-readiness"] },
    ],
  },
  {
    label: "Platform",
    items: [
      { label: "Organizations", href: "/super-admin/organizations", icon: Building2, match: ["/super-admin/platform/lifecycle"] },
      { label: "Plan Management", href: "/super-admin/plan-management", icon: Repeat },
      { label: "Users", href: "/super-admin/users", icon: UserCog },
      // 22 Dec 2026: invite Zoiko staff (maker-checker) and deactivate staff; the backend is the authority.
      {
        label: "Zoiko staff",
        href: "/super-admin/zoiko-staff",
        icon: UserCog,
        visibleTo: (user) => platformRolesOf(user).includes("platform_administrator"),
      },
      // R2-1: platform_role.manage (platform_administrator); the backend is the authority.
      {
        label: "Platform Roles",
        href: "/super-admin/platform-roles",
        icon: ShieldCheck,
        visibleTo: (user) => platformRolesOf(user).includes("platform_administrator"),
      },
      // R2-14 (D-R2-c): tax_certification.mode (platform_administrator); the backend is the authority.
      {
        label: "Certification modes",
        href: "/super-admin/certification-modes",
        icon: BadgeCheck,
        visibleTo: (user) => platformRolesOf(user).includes("platform_administrator"),
      },
      { label: "Support Access (JIT)", href: "/super-admin/support-access", icon: Shield },
      // D6: platform operations; the backend (webhook_inbox.read) is the authority.
      {
        label: "Webhook Inbox",
        href: "/super-admin/webhook-inbox",
        icon: Link2,
        visibleTo: (user) => platformRolesOf(user).includes("reliability_operator"),
      },
      // 17 Dec 2026: rollout.read (platform administrator, release signatory, auditor); the backend is the authority.
      {
        // 23 Dec 2026: Role alignment is now the "Summary" tab here, so this one item is visible to both groups of roles that saw either page.
        label: "Rollout controls",
        href: "/super-admin/rollout-controls",
        icon: BadgeCheck,
        match: ["/super-admin/role-alignment"],
        visibleTo: (user) => hasAnyPlatformRole(platformRolesOf(user), ["platform_administrator", "release_signatory", "auditor", "security_operator", "reliability_operator", "support_operator"]),
      },
      // Task 12: ops_health.read (reliability_operator, auditor); the backend is the authority.
      {
        label: "Operations health",
        href: "/super-admin/ops-health",
        icon: Activity,
        visibleTo: (user) => hasAnyPlatformRole(platformRolesOf(user), ["reliability_operator", "auditor"]),
      },
    ],
  },
  {
    label: "Finance",
    items: [
      { label: "Financial Operations Hub", href: "/super-admin/financial-operations", icon: CircleDollarSign, match: ["/super-admin/commercial/invoices"] },
      // Plans, subscriptions, entitlements, overrides, plan changes, evaluation programs and usage diagnostics are its tabs.
      { label: "Products & Pricing", href: "/super-admin/commercial/plans", icon: Package, match: ["/super-admin/commercial"] },
    ],
  },
  {
    // ZB-TAX-ARCH-001 Phase 5a: only Zoiko tax staff (TAX_REVIEWER /
    // TAX_PUBLISHER) see it; platform administrators have no tax access by
    // default (the backend's tax_registry.* capabilities are explicit-only).
    // D6 (renamed from "Tax"): each entry is visible only to its own roles; the
    // backend capabilities remain the authority.
    label: "Tax & Compliance",
    visibleTo: (user) => hasAnyPlatformRole(platformRolesOf(user), ["tax_reviewer", "tax_publisher", "tenant_tax_approver", "release_signatory", "auditor"]),
    items: [
      {
        label: "Tax Control Center", href: "/super-admin/tax/inbox", icon: Landmark, match: ["/super-admin/tax"],
        visibleTo: (user) => hasAnyPlatformRole(platformRolesOf(user), ["tax_reviewer", "tax_publisher"]),
      },
      {
        label: "Tenant Approvals", href: "/super-admin/tax-approvals", icon: UserCheck,
        visibleTo: (user) => platformRolesOf(user).includes("tenant_tax_approver"),
      },
      {
        label: "Compliance Dashboard", href: "/super-admin/tax-compliance", icon: ClipboardCheck,
        visibleTo: (user) => hasAnyPlatformRole(platformRolesOf(user), ["tenant_tax_approver", "tax_publisher", "auditor"]),
      },
      {
        label: "Certification & Release", href: "/super-admin/tax-certification", icon: BadgeCheck,
        visibleTo: (user) => hasAnyPlatformRole(platformRolesOf(user), ["release_signatory", "tax_publisher", "auditor"]),
      },
      {
        label: "Market capabilities", href: "/super-admin/market-capabilities", icon: Globe2,
        visibleTo: (user) => hasAnyPlatformRole(platformRolesOf(user), ["release_signatory", "tax_publisher", "auditor"]),
      },
      {
        label: "Would have blocked", href: "/super-admin/would-have-blocked", icon: ShieldAlert,
        visibleTo: (user) => hasAnyPlatformRole(platformRolesOf(user), ["release_signatory", "tax_publisher", "auditor"]),
      },
      {
        label: "Release evidence", href: "/super-admin/release-evidence", icon: BadgeCheck,
        visibleTo: (user) => hasAnyPlatformRole(platformRolesOf(user), ["release_signatory", "auditor"]),
      },
      {
        label: "Pilot readiness", href: "/super-admin/pilot-readiness", icon: BadgeCheck,
        visibleTo: (user) => hasAnyPlatformRole(platformRolesOf(user), ["release_signatory", "tax_publisher", "auditor"]),
      },
    ],
  },
  {
    label: "Reporting",
    items: [
      { label: "Audit & Evidence", href: "/super-admin/audit-logs", icon: ScrollText },
      { label: "System Health", href: "/super-admin/reliability", icon: Activity, match: ["/super-admin/production-readiness"] },
      { label: "Email Delivery", href: "/super-admin/email-delivery", icon: Mail },
      { label: "Email templates", href: "/super-admin/email-templates", icon: FileText },
    ],
  },
];

// Super Admin links that are not in SUPER_ADMIN_NAV_SECTIONS.
const SUPER_ADMIN_OVERVIEW_ITEM = { label: "Platform Overview", href: "/super-admin/dashboard" };
const SUPER_ADMIN_OPERATIONS_ITEMS = [
  { label: "Triage & Attention", href: "/super-admin/triage" },
  { label: "Kill Switch", href: "/super-admin/kill-switch" },
];

const TOP_NAV_ITEMS = [
  // Notifications has no item of its own for an Org Admin (the bell opens it): the Dashboard is the nearest.
  { label: "Dashboard", href: "/organization-admin/dashboard", icon: LayoutDashboard, orgAdminOnly: true, match: ["/organization-admin/notifications"] },
  { label: "My Organization", href: "/organization-admin/organization", icon: Building2, orgAdminOnly: true },
  { label: "User Management", href: "/organization-admin/users", icon: UserCog, orgAdminOnly: true },
  { label: "Zoiko Subscription", href: "/billing/workspace/zoiko-subscription", icon: CreditCard, orgAdminOnly: true },
];

const WORKSPACE_NAV_ITEMS = [
  { label: "Overview", href: "/billing/workspace/dashboard", icon: LayoutDashboard },
  { label: "Organization Profile", href: "/billing/workspace/organization", icon: Building2 },
  { label: "Billing Subscription", href: "/billing/workspace/subscription", icon: CreditCard },
  { label: "Zoiko Subscription", href: "/billing/workspace/zoiko-subscription", icon: CreditCard },
  { label: "Usage", href: "/billing/workspace/usage", icon: Gauge },
  { label: "Activity Timeline", href: "/billing/workspace/activity", icon: Activity },
  { label: "Notifications", href: "/billing/workspace/notifications", icon: Bell },
  { label: "Help & Documentation", href: "/billing/workspace/help", icon: HelpCircle },
];

export const FOOTER_NAV_ITEMS = [
  {
    label: "Payments & Integrations",
    icon: Landmark,
    children: [
      { label: "Accounting Export", href: "/organization-admin/accounting-export", icon: FileText },
      { label: "Stripe", href: "/organization-admin/stripe-onboarding", icon: Link2, match: ["/billing/payments/stripe-connect"] },
      { label: "Payout Reconciliation", href: "/organization-admin/payout-reconciliation", icon: Scale },
    ],
  },
  { label: "Platform Support Access", href: "/organization-admin/privileged-access-log", icon: Shield },
];

// Approvals inbox (16 Dec 2026): the Org Admin sees it, the Finance Approver decides in it. `badge` shows the waiting count.
export const APPROVALS_NAV_ITEM = { label: "Approvals", href: "/billing/approvals", icon: ClipboardCheck, badge: true, hint: "Every request and decision" };
// Period close and approval limits, shown only while the server says the person may use them.
export const MY_ACTIONS_NAV_ITEM = { label: "My actions", href: "/billing/my-actions", icon: ListChecks, hint: "What you do next" };
export const FINANCE_CONTROLS_NAV_ITEM = { label: "Finance controls", href: "/billing/finance/period-close", icon: Scale, match: ["/billing/finance"] };

function isActive(href, pathname, search = "") {
  if (!href) return false;
  const cleanHref = href.split(/[?#]/)[0];
  const hrefSearch = href.includes("?") ? `?${href.split("?")[1].split("#")[0]}` : "";
  if (cleanHref === "/billing") return pathname === "/billing" && (!hrefSearch || search === hrefSearch);
  if (hrefSearch) return pathname === cleanHref && search === hrefSearch;
  return pathname === cleanHref || pathname.startsWith(`${cleanHref}/`);
}

// An item may list extra route prefixes it owns in `match` (so it lights up for all of its sub-pages, e.g. every
// /billing/tax/governance/* page, not only the link target) and may be `exact` (only its own path, not the pages below it).
// Several items can match a route: the most specific one is the only one that is current (a tie goes to the exact item,
// then to the first in the list).
const cleanPath = (href) => (href || "").split(/[?#]/)[0];

export function matchSpecificity(item, pathname, search = "") {
  let best = -1;
  if (item.href) {
    if (item.exact) {
      if (pathname === cleanPath(item.href)) best = item.href.length + 0.5;
    } else if (isActive(item.href, pathname, search)) {
      best = item.href.length;
    }
  }
  for (const prefix of item.match || []) {
    if (isActive(prefix, pathname, search)) best = Math.max(best, prefix.length);
  }
  return best;
}

export function pickCurrent(items, pathname, search = "") {
  let best = null;
  for (const item of items || []) {
    const specificity = matchSpecificity(item, pathname, search);
    if (specificity >= 0 && (!best || specificity > best.specificity)) best = { item, specificity };
  }
  return best;
}

// Among sibling links, only the most specific match is current: on
// /billing/products/categories both "/billing/products" and
// "/billing/products/categories" prefix-match, but only Categories is active.
export function activeChildHref(children, pathname, search = "") {
  const best = pickCurrent(children, pathname, search);
  return best ? best.item.href : null;
}

// Sidebar sections are single-expand (BUG-11.1, approved product decision):
// at most one section is open. `choice` is the user's last explicit toggle,
// { label: string | null, route }, and only applies on the route where it was
// made -- after any navigation (link, back/forward, drawer reopen) the open
// section is again the one containing the current route, so open sections
// never pile up. The open/closed decision must be derived from the `choice`
// handed to the state updater, not from the render-time closure: two toggles
// queued in one render (fast double-click) must cancel out.
// Keyed on the path only: list pages rewrite their query string as filters
// change (useListUrlFilters), and that must not snap a section the user just
// opened shut. Which section owns the route still considers the query.
const routeKey = (pathname) => pathname;

// If links in two sections both prefix-match the route, the section holding
// the most specific link wins (same rule as activeChildHref within a section).
function routeSectionLabel(sections, pathname, search) {
  let best = null;
  for (const section of sections || []) {
    const found = pickCurrent(section.children, pathname, search);
    if (found && (!best || found.specificity > best.specificity)) best = { label: section.label, specificity: found.specificity };
  }
  return best ? best.label : null;
}

export function expandedSectionLabel(choice, sections, pathname, search) {
  if (choice && choice.route === routeKey(pathname, search)) return choice.label;
  return routeSectionLabel(sections, pathname, search);
}

export function sectionExpandedIn(choice, section, pathname, search, sections) {
  return expandedSectionLabel(choice, sections, pathname, search) === section.label;
}

export function toggleSectionIn(choice, section, pathname, search, sections) {
  const open = sectionExpandedIn(choice, section, pathname, search, sections);
  return { label: open ? null : section.label, route: routeKey(pathname, search) };
}

// Item 277: on a page that belongs to no section (Approvals, My actions, ...) the menu opens the section this person had open
// last, on this device; an Org Admin who never opened one sees Customers. Still one open section at a time.
const LAST_SECTION_KEY = "zoiko_sidebar_section";
// Item 320: what this person chose for the NAVIGATION group. Open when nothing (or nothing readable) is stored.
const NAVIGATION_OPEN_KEY = "zoiko.sidebar.navigation";
const readNavigationOpen = (owner) => { try { return window.localStorage.getItem(`${NAVIGATION_OPEN_KEY}:${owner}`) !== "closed"; } catch { return true; } };
const writeNavigationOpen = (owner, open) => { try { window.localStorage.setItem(`${NAVIGATION_OPEN_KEY}:${owner}`, open ? "open" : "closed"); } catch { /* not remembered */ } };
const readLastSection = (role) => { try { return window.localStorage.getItem(`${LAST_SECTION_KEY}:${role}`); } catch { return null; } };
const writeLastSection = (role, label) => { try { window.localStorage.setItem(`${LAST_SECTION_KEY}:${role}`, label || ""); } catch { /* not remembered */ } };

const sectionPanelId = (label) => `nav-section-${label.toLowerCase().replace(/[^a-z0-9]+/g, "-")}`;

function MenuItem({ item, pathname, search, onNavigate, expanded, onToggle, sectionStyle = false, current, badgeCount, currentHref }) {
  // currentHref: the one link of the whole sidebar that is current (see pickCurrent); without it the item decides alone.
  const count = usePaymentCounts()[item.count];
  const hasActiveChild = item.children
    ? item.children.some((child) => (currentHref !== undefined ? child.href === currentHref : matchSpecificity(child, pathname, search) >= 0))
    : false;

  const active = (currentHref !== undefined ? item.href === currentHref : matchSpecificity(item, pathname, search) >= 0) || hasActiveChild;
  const currentChildHref = item.children ? (currentHref !== undefined ? currentHref : activeChildHref(item.children, pathname, search)) : null;
  const selfActive = current ?? (currentHref !== undefined ? item.href === currentHref : matchSpecificity(item, pathname, search) >= 0);

  if (item.children) {
    return (
      <div>
        <button
          type="button"
          onClick={onToggle}
          aria-expanded={expanded}
          /* The panel is unmounted while collapsed; only reference it when it exists. */
          aria-controls={expanded ? sectionPanelId(item.label) : undefined}
          className={`group flex w-full items-center justify-between gap-3 rounded-xl border px-3.5 py-2.5 text-left text-sm font-medium transition duration-200 ${
            active
              ? "border-white/10 bg-white/10 text-white"
              : "border-transparent text-slate-300 hover:bg-white/[0.07] hover:text-white"
          }`}
        >
          <span className="inline-flex items-center gap-3">
            <span className={`flex h-7 w-7 shrink-0 items-center justify-center rounded-lg transition duration-200 ${active ? "bg-linear-to-br from-brand-500 to-brand-700 text-white shadow-[0_6px_14px_-4px_rgba(3,170,216,0.5)]" : "bg-white/[0.06] text-slate-400 group-hover:bg-white/10 group-hover:text-white"}`}>
              <item.icon className="h-4 w-4" />
            </span>
            <span>{item.label}</span>
          </span>
          <ChevronDown className={`h-4 w-4 transition-transform duration-200 ${expanded ? "rotate-180 text-white" : "text-slate-400"}`} />
        </button>
        {expanded ? (
          <div id={sectionPanelId(item.label)} className="mt-1.5 space-y-1 border-l border-white/10 pl-3 ml-[22px]">
            {item.children.map((child) => (
              <MenuItem key={child.label} item={child} pathname={pathname} search={search} onNavigate={onNavigate}
                current={child.href === currentChildHref} currentHref={currentHref} />
            ))}
          </div>
        ) : null}
      </div>
    );
  }

  // Item 372: an entry with two tabs opens the one used last.
  const to = item.tabs ? lastTabOf(item.href, item.tabs) : item.href ?? "/billing";
  const link = (
    <Link
      to={to}
      data-nav-current={selfActive ? "true" : undefined}
      aria-current={selfActive ? "page" : undefined}
      onClick={onNavigate}
      {...prefetchHandlers(to)}
      style={count ? { paddingRight: Math.round(28 + count.text.length * 5.7) } : undefined}
      className={`group flex items-center gap-3 text-sm transition duration-200 ${
        sectionStyle ? "rounded-xl border px-3.5 py-2.5 font-medium" : "rounded-lg border px-3 py-2"
      } ${
        selfActive
          ? "border-brand-cyan/40 bg-brand-700 bg-brand-gradient-strong font-semibold text-white shadow-[0_8px_20px_-8px_rgba(3,170,216,0.45)]"
          : sectionStyle
            ? "border-transparent text-slate-300 hover:bg-white/[0.07] hover:text-white"
            : "border-transparent text-slate-400 hover:border-white/10 hover:bg-white/5 hover:text-white"
      }`}
    >
      <item.icon className="h-4 w-4 shrink-0" />
      <span className="min-w-0 flex-1">
        <span className="block truncate">{item.label}</span>
        {item.hint ? <span aria-hidden="true" className={`block truncate text-[11px] font-normal ${selfActive ? "text-white" : "text-slate-400"}`}>{item.hint}</span> : null}
      </span>
      {item.badge && typeof badgeCount === "number" && badgeCount > 0 ? (
        <span data-testid="approvals-badge" aria-label={`${badgeCount} waiting`}
          className="ml-auto inline-flex min-w-[1.25rem] items-center justify-center rounded-full bg-amber-400 px-1.5 text-[11px] font-bold leading-5 text-slate-900">
          {badgeCount > 99 ? "99+" : badgeCount}
        </span>
      ) : null}
    </Link>
  );
  if (!item.count) return link;
  // Item 372: how many need attention. A link of its own, to those items. (Wrapped with or without one, so the entry keeps its focus.)
  return (
    <div className="relative">
      {link}
      {count ? <Link to={count.to} state={{ fromCount: true }} onClick={onNavigate} title={count.title} aria-label={`${count.title}. Show them`} data-testid={`count-${item.count}`}
        className="group/count absolute inset-y-0 right-0 flex items-center rounded-lg px-2 focus:outline-none focus-visible:ring-2 focus-visible:ring-white">
        <span className={`rounded-full px-2 text-[11px] font-bold leading-5 group-hover/count:underline ${count.tone === "red" ? "bg-red-600 text-white" : "bg-amber-400 text-slate-900"}`}>{count.text}</span>
      </Link> : null}
    </div>
  );
}

// Quiet active-state treatment for the flat super_admin sidebar — a subtle
// fill + left accent border, not the bold gradient pill MenuItem uses
// elsewhere in this file (org_admin/billing_admin keep that treatment
// unchanged; this redesign is scoped to super_admin only, see Section 3).
function FlatSectionLabel({ label }) {
  return (
    <h2 className="mb-1.5 mt-5 border-t border-white/10 px-3 pt-3 text-xs font-bold uppercase tracking-[0.14em] text-slate-300">
      {label}
    </h2>
  );
}

function FlatNavItem({ href, icon: Icon, label, active, onNavigate, collapsed }) {
  return (
    <Link
      to={href}
      data-nav-current={active ? "true" : undefined}
      aria-current={active ? "page" : undefined}
      onClick={onNavigate}
      {...prefetchHandlers(href)}
      title={collapsed ? label : undefined}
      className={`group flex items-center gap-3 rounded-xl border-l-2 py-2.5 text-sm transition-colors duration-150 ${
        collapsed ? "justify-center px-2" : "px-3"
      } ${
        active
          ? "border-brand-400 bg-brand-500/30 text-white"
          : "border-transparent text-slate-400 hover:bg-white/5 hover:text-slate-300"
      }`}
    >
      <Icon className={`h-[18px] w-[18px] shrink-0 ${active ? "text-brand-400" : "text-slate-400 group-hover:text-slate-300"}`} />
      {collapsed ? null : (
        <span className={`truncate ${active ? "font-semibold text-white" : ""}`}>{label}</span>
      )}
    </Link>
  );
}

function CockpitBadge({ variant, value }) {
  // No value yet (still loading) or nothing to report — an empty cockpit
  // item is a clean cockpit item, so render nothing rather than a "0".
  if (value === null || value === undefined) return null;
  if (variant === "dot") {
    return (
      <span
        className={`h-2 w-2 rounded-full ${value ? "bg-emerald-400" : "bg-red-500"}`}
        aria-hidden="true"
      />
    );
  }
  if (!value) return null;
  return (
    <span
      title={`${value} new since you last opened this page`}
      className="inline-flex min-w-[20px] items-center justify-center rounded-full bg-white/15 px-1.5 py-0.5 text-[11px] font-bold text-white"
    >
      {value}
    </span>
  );
}

function CockpitLink({ to, icon: Icon, label, badge, badgeVariant, active, onNavigate, collapsed }) {
  return (
    <Link
      to={to}
      data-nav-current={active ? "true" : undefined}
      aria-current={active ? "page" : undefined}
      onClick={onNavigate}
      {...prefetchHandlers(to)}
      title={collapsed ? label : undefined}
      className={`group flex items-center gap-3 rounded-xl border-l-2 py-2.5 text-sm transition-colors duration-150 ${
        collapsed ? "justify-center px-2" : "justify-between px-3"
      } ${
        active
          ? "border-brand-400 bg-brand-500/30 text-white"
          : "border-transparent text-slate-400 hover:bg-white/5 hover:text-slate-300"
      }`}
    >
      <span className={`inline-flex items-center gap-3 ${collapsed ? "" : "min-w-0"}`}>
        <Icon className={`h-[18px] w-[18px] shrink-0 ${active ? "text-brand-400" : "text-slate-400 group-hover:text-slate-300"}`} />
        {collapsed ? null : <span className={`truncate ${active ? "font-semibold text-white" : ""}`}>{label}</span>}
      </span>
      {!collapsed && badgeVariant ? <CockpitBadge variant={badgeVariant} value={badge} /> : null}
    </Link>
  );
}

// Billing Configuration -> Advanced feature switches (backend
// app/modules/billing/feature_flags.py): a switched-off feature's menu
// entries are hidden (its API answers 403). Whole sections by label,
// single entries by href.
const FEATURE_NAV = {
  enable_quotes: { sections: ["Quotations"] },
  enable_contracts: { sections: ["Contracts"] },
  enable_retainers: { hrefs: ["/billing/retainers"] },
  enable_usage_billing: { hrefs: ["/billing/usage-billing"] },
  enable_schedule_invoicing: { hrefs: ["/billing/invoice-schedules"] },
  enable_credit_notes: { hrefs: ["/billing/credit-notes", "/billing/credit-notes/dashboard"] },
  enable_refunds: { hrefs: ["/billing/refunds", "/billing/refunds/dashboard"] },
  enable_discounts: { hrefs: ["/billing/pricing/discounts"] },
};

export function filterNavByFeatures(sections, config) {
  if (!config) return sections;
  const hiddenSections = new Set();
  const hiddenHrefs = new Set();
  Object.entries(FEATURE_NAV).forEach(([flag, spec]) => {
    if (config[flag] !== false) return;
    (spec.sections || []).forEach((label) => hiddenSections.add(label));
    (spec.hrefs || []).forEach((href) => hiddenHrefs.add(href));
  });
  if (!hiddenSections.size && !hiddenHrefs.size) return sections;
  return sections
    .filter((section) => !hiddenSections.has(section.label))
    .map((section) => (section.children
      ? { ...section, children: section.children.filter((c) => !hiddenHrefs.has(c.href)) }
      : section));
}

function useBillingFeatureConfig() {
  const [config, setConfig] = useState(null);
  useEffect(() => {
    let alive = true;
    const load = () => loadGlobalBillingConfig().then((c) => { if (alive) setConfig(c || null); }).catch(() => {});
    load();
    const unsubscribe = subscribeBillingConfigInvalidation(load);
    return () => { alive = false; unsubscribe(); };
  }, []);
  return config;
}

export { displayNameOf };

// Pinned footer for every role's sidebar (Organization Admin, Billing Admin,
// Super Admin): user card (initials, full name, role), Sign out and
// "Powered by Zoiko Billing". The navigation above it scrolls; this never
// does. Collapsed: icons only (avatar and the sign-out icon). Below lg the user
// and Sign out share one row and the logo is left to the top bar, so the menu
// keeps the height of a phone screen (BUG-27).
export function SidebarFooter({ collapsed = false, onNavigate }) {
  const { user, role, logout } = useAuth();
  const navigate = useNavigate();
  const roleLabel = ROLE_LABELS[role] || ROLE_LABELS[user?.role] || "";
  const name = labelOf(user) || roleLabel || "Account";
  const [menuOpen, setMenuOpen] = useState(false);
  const [profileOpen, setProfileOpen] = useState(false);
  const accountRef = useRef(null);
  useEffect(() => {
    if (!menuOpen) return undefined;
    const away = (e) => { if (e.type === "keydown" ? e.key === "Escape" : !accountRef.current?.contains(e.target)) setMenuOpen(false); };
    document.addEventListener("mousedown", away);
    document.addEventListener("keydown", away);
    return () => { document.removeEventListener("mousedown", away); document.removeEventListener("keydown", away); };
  }, [menuOpen]);
  const menuItem = "flex w-full items-center gap-2.5 rounded-lg px-3 py-2 text-left text-sm text-gray-700 hover:bg-gray-100";

  const handleSignOut = () => {
    onNavigate?.();
    const home = user?.role === "super_admin" ? "/super-admin/login" : "/login";   // staff sign in on their own page
    logout();
    navigate(home, { replace: true });
  };

  return (
    <div data-testid="sidebar-footer" className="shrink-0 border-t border-white/10 pt-4 max-lg:pt-2">
      <div className={collapsed ? undefined : "max-lg:flex max-lg:items-center max-lg:gap-1"}>
      <div ref={accountRef} className={`relative ${collapsed ? "" : "max-lg:min-w-0 max-lg:flex-1"}`}>
      {menuOpen ? (
        <div role="menu" aria-label="Account" className="absolute bottom-full left-0 z-50 mb-2 w-48 rounded-xl border border-gray-200 bg-white p-1.5 shadow-lg">
          <button type="button" role="menuitem" className={menuItem} onClick={() => { setMenuOpen(false); setProfileOpen(true); }}>
            <UserCog size={16} aria-hidden="true" /> {role === "super_admin" ? "Change display name" : "My profile"}
          </button>
          <button type="button" role="menuitem" className={`${menuItem} text-red-600`} onClick={handleSignOut}>
            <LogOut size={16} aria-hidden="true" /> Sign out
          </button>
        </div>
      ) : null}
      <button type="button" aria-haspopup="menu" aria-expanded={menuOpen} aria-label={`${name}: open your account menu`} onClick={() => setMenuOpen((v) => !v)}
        className={`flex w-full items-center gap-3 rounded-xl px-1 py-1.5 text-left transition-colors hover:bg-white/5 ${collapsed ? "justify-center" : "max-lg:gap-2 max-lg:px-0"}`}
        title={collapsed ? `${name}${roleLabel ? ` — ${roleLabel}` : ""}` : undefined}>
        <div aria-hidden="true" className="flex h-9 w-9 shrink-0 items-center justify-center rounded-full bg-brand-500/20 text-sm font-bold text-brand-300">
          {initialsOf(user)}
        </div>
        {collapsed ? null : (
          <div className="min-w-0 flex-1">
            <p className="truncate text-sm font-semibold text-white">{name}</p>
            {roleLabel ? <p className="truncate text-[11px] font-medium text-slate-400">{roleLabel}</p> : null}
          </div>
        )}
      </button>
      </div>
      {profileOpen ? createPortal(role === "super_admin" ? <DisplayNameDialog open onClose={() => setProfileOpen(false)} />
        : <MyProfileDialog open onClose={() => setProfileOpen(false)} />, document.body) : null}

      <button
        type="button"
        onClick={handleSignOut}
        title={collapsed ? "Sign out" : undefined}
        aria-label="Sign out"
        className={`mt-2 flex w-full items-center gap-3 rounded-xl bg-white/5 py-2.5 text-sm text-slate-300 transition-colors hover:bg-white/10 hover:text-white ${
          collapsed ? "justify-center px-2" : "px-3 max-lg:mt-0 max-lg:min-h-10 max-lg:w-auto max-lg:shrink-0 max-lg:gap-1.5 max-lg:px-2 max-lg:py-2 max-lg:text-xs"
        }`}
      >
        <LogOut className={`h-[18px] w-[18px] shrink-0 ${collapsed ? "" : "max-lg:h-4 max-lg:w-4"}`} />
        {collapsed ? null : <span>Sign out</span>}
      </button>
      </div>

      {/* Same logo asset as the top-left brand; collapsed: the logo alone. */}
      <div data-testid="sidebar-powered-by" className="mt-4 flex flex-col items-center gap-1 max-lg:mt-1.5">
        <img src="/zoiko-billing-logo-sm.png" alt="Zoiko Billing" width="112" height="40"
          className={`rounded-md bg-white p-1 ${collapsed ? "h-7 w-auto" : "h-9 w-auto max-lg:hidden"}`} />
        {collapsed ? null : (
          <p className="text-center text-[10px] font-medium uppercase tracking-[0.2em] text-slate-400">Powered by Zoiko Billing</p>
        )}
      </div>
    </div>
  );
}

// Accordion sidebar for org_admin / billing_admin — unchanged by the
// super_admin flat-sidebar redesign (see SuperAdminSidebarContent below,
// which super_admin renders instead of this component entirely).
export function SidebarContent({ onNavigate, role, locked = false }) {
  const { pathname, search } = useLocation();
  const { can, usesLegacyTax } = useCapabilities();

  // NAV_SECTIONS no longer carries any superAdminOnly entries — those moved
  // to SUPER_ADMIN_NAV_SECTIONS entirely, so every remaining section here
  // applies to org_admin/billing_admin.
  const featureConfig = useBillingFeatureConfig();
  const visibleSections = filterNavByFeatures(NAV_SECTIONS, featureConfig).map((section) => (section.children
    ? { ...section, children: section.children.filter((c) => (!c.billingAdminOnly || (role === "billing_admin" && can("stripe_connect.manage"))) && (!c.legacyTaxOnly || usesLegacyTax) && (!c.notForAuditor || role !== "auditor")) }
    : section));

  const finance = role === "finance_approver";
  // A Finance Approver has a menu of their own (item 295), as short lists without anything to open first.
  const financeNav = finance ? filterNavByFeatures(FINANCE_APPROVER_NAV, featureConfig) : null;
  const sectionsForRole = finance ? [] : visibleSections;
  const showApprovals = can("approvals.view");
  const showFinanceControls = !finance && (can("period_close.view") || can("approval_threshold.propose") || can("approval_threshold.decide"));
  const { total: approvalsWaiting } = useApprovalCounts(showApprovals && !locked);
  useWaitingTitle(finance && !locked, approvalsWaiting, pathname);

  const visibleTop = TOP_NAV_ITEMS.filter((item) => !item.orgAdminOnly || role !== "billing_admin");

  const showWorkspace = role === "billing_admin";
  const showOrgNav = role === "org_admin";

  const visibleFooter = role === "org_admin" ? FOOTER_NAV_ITEMS : [];
  // Footer groups (Payments & Integrations) take part in the same single-expand accordion as the sections.
  const accordionSections = [...sectionsForRole, ...visibleFooter.filter((item) => item.children)];

  // ONE link of the whole sidebar is current: the most specific match over everything this role sees (top links,
  // approvals, workspace, every section, footer), so no page lights up two items or the wrong one.
  const currentHref = pickCurrent([
    ...(showOrgNav ? visibleTop : []),
    ...(finance ? financeNav.flatMap((g) => g.children) : []),
    ...(showApprovals && !finance ? [MY_ACTIONS_NAV_ITEM, APPROVALS_NAV_ITEM] : []),
    ...(showFinanceControls ? [FINANCE_CONTROLS_NAV_ITEM] : []),
    ...(showWorkspace ? WORKSPACE_NAV_ITEMS : []),
    ...sectionsForRole.flatMap((section) => section.children || [section]),
    ...visibleFooter.flatMap((item) => item.children || [item]),
  ], pathname, search)?.item.href ?? null;

  // Single-expand: opening a section closes the previously open one. With no
  // explicit toggle on the current route, the section containing the route
  // is the open one (see expandedSectionLabel).
  const [sectionChoice, setSectionChoice] = useState(null);
  // Any navigation (link, back/forward) hands the decision back to the route.
  // expandedSectionLabel already ignores a choice made on another route, so
  // this only stops an old choice resurfacing when the user returns to it.
  const currentRoute = routeKey(pathname, search);
  useEffect(() => { setSectionChoice(null); }, [currentRoute]);

  const ownSection = routeSectionLabel(accordionSections, pathname, search);
  useEffect(() => { if (ownSection) writeLastSection(role, ownSection); }, [role, ownSection, currentRoute]);
  const lastSection = ownSection ? null : readLastSection(role) ?? (role === "org_admin" ? "Customers" : null);
  // On a page without a section, the remembered one counts as this page's choice until the person makes another.
  const withLast = (choice) => (choice?.route === currentRoute || !lastSection ? choice : { label: lastSection, route: currentRoute });

  function isSectionExpanded(section) {
    return sectionExpandedIn(withLast(sectionChoice), section, pathname, search, accordionSections);
  }

  function toggleSection(section) {
    setSectionChoice((prev) => toggleSectionIn(withLast(prev), section, pathname, search, accordionSections));
  }
  const chosenLabel = sectionChoice?.route === currentRoute ? sectionChoice.label : undefined;
  useEffect(() => { if (chosenLabel !== undefined) writeLastSection(role, chosenLabel); }, [role, chosenLabel]);

  // Item 320: the whole NAVIGATION group of an Org Admin, open until this person closes it.
  const { user } = useAuth();
  const groupOwner = user?.id ?? role;
  const groupId = useId();
  const [groupChoice, setGroupChoice] = useState({});
  const groupOpen = role !== "org_admin" || (groupChoice[groupOwner] ?? readNavigationOpen(groupOwner));
  const toggleGroup = () => {
    writeNavigationOpen(groupOwner, !groupOpen);
    setGroupChoice((c) => ({ ...c, [groupOwner]: !groupOpen }));
  };

  // Trial over, nothing paid: the workspace is closed and only the Zoiko
  // Subscription page (to pay) is reachable — the navigation says so.
  if (locked) {
    return (
      <div className="flex h-full min-h-0 flex-col" data-testid="locked-sidebar">
        <div className="mb-6 flex shrink-0 flex-col gap-2 max-lg:mb-3">
          <span className="hidden w-fit items-center rounded-xl bg-white px-4 py-2.5 shadow-sm lg:inline-flex">
            <img src="/zoiko-billing-logo-sm.png" alt="Zoiko Billing" width="112" height="40" className="h-10 w-auto" />
          </span>
          {ROLE_LABELS[role] ? (
            <p className="text-xs font-semibold uppercase tracking-[0.3em] text-slate-400">{ROLE_LABELS[role]}</p>
          ) : null}
        </div>
        <div className="mb-4 rounded-2xl border border-red-400/30 bg-red-500/10 p-4 text-sm text-red-100">
          <p className="flex items-center gap-2 font-semibold text-white">
            <Shield className="h-4 w-4 text-red-300" /> Account locked
          </p>
          <p className="mt-1.5 text-xs leading-5 text-red-100/80">
            Your free trial is over. Pay for a plan to unlock every feature — your data is kept.
          </p>
        </div>
        <nav className="min-h-0 flex-1" aria-label="Locked account">
          <FlatNavItem href={SUBSCRIPTION_PAGE} icon={CreditCard} label="Zoiko Subscription" active={matchSpecificity({ href: SUBSCRIPTION_PAGE }, pathname, search) >= 0} onNavigate={onNavigate} />
        </nav>
        <SidebarFooter onNavigate={onNavigate} />
      </div>
    );
  }

  return (
    <div className="flex h-full min-h-0 flex-col">
      <div className="mb-6 flex shrink-0 items-center justify-between gap-3 max-lg:mb-3">
        <div className="flex flex-col gap-2">
          {/* Below lg the top bar, with the same logo, sits right above the drawer (BUG-27). */}
          <Link
            to={role === "org_admin" ? "/organization-admin/dashboard" : showWorkspace ? "/billing/workspace/dashboard" : finance ? "/billing/my-work" : "/billing"}
            onClick={onNavigate}
            className="hidden w-fit items-center rounded-xl bg-white px-4 py-2.5 shadow-sm lg:inline-flex"
          >
            <img src="/zoiko-billing-logo-sm.png" alt="Zoiko Billing" width="112" height="40" className="h-10 w-auto" />
          </Link>
          {ROLE_LABELS[role] ? (
            <p className="text-xs font-semibold uppercase tracking-[0.3em] text-slate-400">
              {ROLE_LABELS[role]}
            </p>
          ) : null}
        </div>
        <button
          type="button"
          onClick={onNavigate}
          aria-label="Close navigation"
          className="inline-flex h-9 w-9 items-center justify-center rounded-2xl border border-white/10 bg-white/5 text-white transition hover:border-white/20 hover:bg-white/10 lg:hidden"
        >
          <X className="h-4 w-4" />
        </button>
      </div>

      <nav aria-label="Main navigation" className="sidebar-nav flex-1 min-h-0 space-y-3 max-lg:space-y-2 overflow-y-auto overscroll-contain pb-4 pr-1">
        {showOrgNav && visibleTop.length > 0 ? (
          <div className="mb-6 space-y-3 border-b border-white/10 pb-6 max-lg:mb-3 max-lg:space-y-2 max-lg:pb-3">
            {visibleTop.map((item) => (
              <MenuItem
                key={item.label}
                item={item}
                currentHref={currentHref}
                pathname={pathname}
                search={search}
                onNavigate={onNavigate}
                sectionStyle
              />
            ))}
          </div>
        ) : null}

        {finance ? financeNav.map((group) => (
          <div key={group.label || "work"} role="group" aria-label={group.label || "My work and approvals"} data-testid={group.label ? undefined : "finance-nav"} className="space-y-0.5">
            {group.label ? <p aria-hidden="true" className="px-3 pt-2 pb-1 text-[11px] font-bold uppercase tracking-[0.2em] text-slate-400">{group.label}</p> : null}
            {group.children.map((item) => (
              <MenuItem key={item.href} item={item} currentHref={currentHref} pathname={pathname} search={search} onNavigate={onNavigate}
                sectionStyle={!group.label} badgeCount={approvalsWaiting} />
            ))}
          </div>
        )) : null}

        {!finance && (showApprovals || showFinanceControls) ? (
          <div className="mb-6 space-y-1.5" data-testid="finance-nav">
            {showApprovals ? (
              <MenuItem item={MY_ACTIONS_NAV_ITEM} currentHref={currentHref} pathname={pathname} search={search} onNavigate={onNavigate} sectionStyle />
            ) : null}
            {showApprovals ? (
              <MenuItem item={APPROVALS_NAV_ITEM} currentHref={currentHref} pathname={pathname} search={search} onNavigate={onNavigate} sectionStyle
                badgeCount={approvalsWaiting} />
            ) : null}
            {showFinanceControls ? (
              <MenuItem item={FINANCE_CONTROLS_NAV_ITEM} currentHref={currentHref} pathname={pathname} search={search} onNavigate={onNavigate} sectionStyle />
            ) : null}
          </div>
        ) : null}

        {showWorkspace ? (
          <div className="mb-6">
            <p className="mb-3 px-4 text-[10px] font-bold uppercase tracking-[0.32em] text-slate-400">
              My Organization
            </p>
            <div className="space-y-1.5">
              {WORKSPACE_NAV_ITEMS.map((item) => (
                <MenuItem
                  key={item.label}
                  item={item}
                  currentHref={currentHref}
                  pathname={pathname}
                  search={search}
                  onNavigate={onNavigate}
                />
              ))}
            </div>
          </div>
        ) : null}

        {showOrgNav ? (
          <button type="button" onClick={toggleGroup} aria-expanded={groupOpen} aria-controls={groupOpen ? groupId : undefined} data-testid="navigation-group"
            className="mb-1 flex min-h-9 w-full items-center justify-between rounded-lg px-4 pt-2 text-left text-[10px] font-bold uppercase tracking-[0.32em] text-slate-400 hover:text-white focus:outline-none focus-visible:ring-2 focus-visible:ring-white/60">
            Navigation
            <ChevronDown className={`h-3.5 w-3.5 transition-transform ${groupOpen ? "" : "-rotate-90"}`} aria-hidden="true" />
          </button>
        ) : finance ? null : (
          <p className="mb-1 px-4 pt-2 text-[10px] font-bold uppercase tracking-[0.32em] text-slate-400">
            {showWorkspace ? "Billing" : "Navigation"}
          </p>
        )}

        {groupOpen ? (
          <div id={groupId} className="space-y-3 max-lg:space-y-2">
            {sectionsForRole.map((section) => (
              <MenuItem
                key={section.label}
                item={section}
                currentHref={currentHref}
                pathname={pathname}
                search={search}
                onNavigate={onNavigate}
                expanded={isSectionExpanded(section)}
                onToggle={() => toggleSection(section)}
              />
            ))}
          </div>
        ) : null}

        {visibleFooter.length > 0 ? (
          <div className="mt-10 space-y-3 border-t border-white/10 pt-6 max-lg:mt-4 max-lg:space-y-2 max-lg:pt-4">
            {visibleFooter.map((item) => (
              <MenuItem
                key={item.label}
                item={item}
                currentHref={currentHref}
                pathname={pathname}
                search={search}
                onNavigate={onNavigate}
                sectionStyle
                expanded={item.children ? isSectionExpanded(item) : undefined}
                onToggle={item.children ? () => toggleSection(item) : undefined}
              />
            ))}
          </div>
        ) : null}
      </nav>

      <SidebarFooter onNavigate={onNavigate} />
    </div>
  );
}

// Flat, non-collapsible sidebar for super_admin only — no accordions, no
// bold gradient-pill active state (see FlatNavItem/CockpitLink's quiet
// treatment), a collapsible rail, and a real profile/sign-out footer.
// org_admin/billing_admin keep SidebarContent above, completely unchanged.
export function SuperAdminSidebarContent({ onNavigate, cockpit, collapsed, onToggleCollapsed }) {
  const { pathname, search } = useLocation();
  const { user } = useAuth();
  // One link is current: the most specific match over everything this person sees.
  const visibleSuperAdminSections = SUPER_ADMIN_NAV_SECTIONS.filter((section) => !section.visibleTo || section.visibleTo(user))
    .map((section) => ({ ...section, items: section.items.filter((item) => !item.visibleTo || item.visibleTo(user)) }));
  const currentHref = pickCurrent([
    SUPER_ADMIN_OVERVIEW_ITEM, ...visibleSuperAdminSections.flatMap((section) => section.items), ...SUPER_ADMIN_OPERATIONS_ITEMS,
  ], pathname, search)?.item.href ?? null;

  // The current page is in view in the menu, however far down it is (item 201).
  const navRef = useRef(null);
  useEffect(() => {
    navRef.current?.querySelector('[data-nav-current="true"]')?.scrollIntoView?.({ block: "nearest" });
  }, [currentHref]);

  return (
    <div className="flex h-full min-h-0 flex-col">
      <div className={`mb-4 flex shrink-0 items-center gap-3 max-lg:mb-3 ${collapsed ? "justify-center" : "justify-between"}`}>
        {collapsed ? null : (
          <div className="flex flex-col gap-2">
            <Link
              to="/super-admin/dashboard"
              onClick={onNavigate}
              className="hidden w-fit items-center rounded-xl bg-white px-4 py-2.5 shadow-sm lg:inline-flex"
            >
              <img src="/zoiko-billing-logo-sm.png" alt="Zoiko Billing" width="112" height="40" className="h-10 w-auto" />
            </Link>
            <p className="text-xs font-bold uppercase tracking-[0.3em] text-slate-400">
              {ROLE_LABELS.super_admin || "Super Admin"}
            </p>
          </div>
        )}
        <button
          type="button"
          onClick={onToggleCollapsed}
          title={collapsed ? "Expand sidebar" : "Collapse sidebar"}
          aria-label={collapsed ? "Expand sidebar" : "Collapse sidebar"}
          className="hidden h-8 w-8 shrink-0 items-center justify-center rounded-full border border-white/10 bg-white/5 text-slate-400 transition hover:border-white/20 hover:bg-white/10 hover:text-white lg:inline-flex"
        >
          {collapsed ? <ChevronsRight className="h-4 w-4" /> : <ChevronsLeft className="h-4 w-4" />}
        </button>
        <button
          type="button"
          onClick={onNavigate}
          aria-label="Close navigation"
          className="inline-flex h-9 w-9 items-center justify-center rounded-2xl border border-white/10 bg-white/5 text-white transition hover:border-white/20 hover:bg-white/10 lg:hidden"
        >
          <X className="h-4 w-4" />
        </button>
      </div>

      <nav ref={navRef} aria-label="Super Admin navigation" className="scroll-pb-10 sidebar-nav sidebar-nav-fade flex-1 min-h-0 space-y-1 overflow-y-auto overscroll-contain pb-8 pr-1.5">
        <div className="cockpit-strip space-y-1">
          <CockpitLink
            to="/super-admin/dashboard"
            icon={LayoutDashboard}
            label="Platform Overview"
            active={currentHref === SUPER_ADMIN_OVERVIEW_ITEM.href}
            onNavigate={onNavigate}
            collapsed={collapsed}
          />
        </div>

        {visibleSuperAdminSections.map((section) => (
          <div key={section.label}>
            {collapsed ? null : <FlatSectionLabel label={section.label} />}
            <div className="space-y-1">
              {section.items.map((item) => (
                <FlatNavItem
                  key={item.href}
                  href={item.href}
                  icon={item.icon}
                  label={item.label}
                  active={currentHref === item.href}
                  onNavigate={onNavigate}
                  collapsed={collapsed}
                />
              ))}
            </div>
          </div>
        ))}

        <div className={collapsed ? "mt-4 border-t border-white/10 pt-3" : ""}>
          {collapsed ? null : <FlatSectionLabel label="Operations" />}
          <div className="space-y-1">
            <CockpitLink
              to="/super-admin/triage"
              icon={AlertTriangle}
              label="Triage & Attention"
              badge={cockpit.openIncidents}
              badgeVariant="count"
              active={currentHref === "/super-admin/triage"}
              onNavigate={onNavigate}
              collapsed={collapsed}
            />
            <CockpitLink
              to="/super-admin/kill-switch"
              icon={Power}
              label="Kill Switch"
              badge={cockpit.killSwitchEnabled}
              badgeVariant="dot"
              active={currentHref === "/super-admin/kill-switch"}
              onNavigate={onNavigate}
              collapsed={collapsed}
            />
          </div>
        </div>
      </nav>

      <SidebarFooter collapsed={collapsed} onNavigate={onNavigate} />
    </div>
  );
}

const AssistantPanel = lazy(() => import("../modules/ai-assistant/AssistantPanel"));

const SIDEBAR_COLLAPSED_STORAGE_KEY = "superAdminSidebarCollapsed";

function readStoredCollapsed() {
  try {
    return localStorage.getItem(SIDEBAR_COLLAPSED_STORAGE_KEY) === "1";
  } catch {
    return false;
  }
}

// Content-area-only fallback: the sidebar/header stay painted while a lazy
// page chunk loads (the Suspense boundary sits below the shell frame).
export function ContentSkeleton() {
  return (
    <div role="status" aria-busy="true" aria-label="Loading page" className="animate-pulse space-y-5">
      <div className="h-8 w-64 rounded-lg bg-slate-200/70" />
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-4">
        {[0, 1, 2, 3].map((i) => (
          <div key={i} className="h-24 rounded-2xl bg-slate-200/60" />
        ))}
      </div>
      <div className="h-72 rounded-2xl bg-slate-200/50" />
    </div>
  );
}

export default function BillingShell({ children }) {
  const [sidebarOpen, setSidebarOpen] = useState(false);
  const [assistantOpen, setAssistantOpen] = useState(false);
  // The assistant's chunk (~220 KB with its markdown renderer) loads the first
  // time it is opened, not on every page load. It stays mounted after that so
  // closing and reopening keeps the conversation.
  const [assistantMounted, setAssistantMounted] = useState(false);
  useEffect(() => { if (assistantOpen) setAssistantMounted(true); }, [assistantOpen]);
  useEffect(() => {
    // Warm the chunk once the page has settled, so the first open is instant
    // without competing with the page's own code and data.
    const ric = typeof window !== "undefined" && window.requestIdleCallback;
    const warm = () => { import("../modules/ai-assistant/AssistantPanel").catch(() => {}); };
    const t = setTimeout(() => (ric ? ric(warm, { timeout: 5000 }) : warm()), 6000);
    return () => clearTimeout(t);
  }, []);
  const { role, user: authUser } = useAuth();
  const { staffRequired: staffMfaRequired } = useMfaSettings();      // SUPER_ADMIN_MFA_REQUIRED=false hides the "Set up MFA" prompt
  const { pathname: shellPath } = useLocation();
  const lock = useSubscriptionLock(role);
  const cockpit = useCockpitStatus(role === "super_admin", shellPath);
  const [collapsed, setCollapsed] = useState(readStoredCollapsed);

  const isSuperAdmin = role === "super_admin";
  const sidebarCollapsed = isSuperAdmin && collapsed;
  // Below lg the sidebar is an off-canvas drawer; at lg+ it is always shown.
  const isDesktopNav = useIsDesktopViewport(1024);
  const drawerOpen = sidebarOpen && !isDesktopNav;
  const asideRef = useRef(null);

  // The page you are on is never half hidden under the edge of the menu (item 119). Its group opens first, hence the short wait.
  useEffect(() => {
    if (!isDesktopNav) return undefined;
    const t = setTimeout(() => asideRef.current?.querySelector('[aria-current="page"]')?.scrollIntoView?.({ block: "nearest" }), 300);
    return () => clearTimeout(t);
  }, [shellPath, isDesktopNav]);

  // Drawer: Esc closes it, the page underneath can't scroll while it's open,
  // and the current page's link is scrolled into view. Overlay tap and
  // navigation (link click, browser back) already close it via onNavigate.
  useEffect(() => {
    if (!drawerOpen) return undefined;
    const onKey = (e) => {
      if (e.key === "Escape") setSidebarOpen(false);
    };
    document.addEventListener("keydown", onKey);
    const prevBodyOverflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    asideRef.current?.querySelector('[aria-current="page"]')?.scrollIntoView?.({ block: "nearest" });
    return () => {
      document.removeEventListener("keydown", onKey);
      document.body.style.overflow = prevBodyOverflow;
    };
  }, [drawerOpen]);

  function toggleCollapsed() {
    setCollapsed((prev) => {
      const next = !prev;
      try {
        localStorage.setItem(SIDEBAR_COLLAPSED_STORAGE_KEY, next ? "1" : "0");
      } catch {
        // localStorage unavailable (private mode, blocked storage) — the
        // toggle still works for this session, it just won't persist.
      }
      return next;
    });
  }

  return (
    // h-dvh, not h-screen: on mobile browsers 100vh is taller than the visible
    // area (it ignores the collapsing toolbar), which hid the bottom of <main>.
    <div className="h-dvh overflow-hidden app-shell bg-page">
      <div
        className={`fixed inset-0 z-30 bg-slate-950/40 transition-opacity lg:hidden ${
          sidebarOpen ? "opacity-100" : "pointer-events-none opacity-0"
        }`}
        onClick={() => setSidebarOpen(false)}
      />

      <TopBar
        menuOpen={sidebarOpen}
        onMenuClick={() => setSidebarOpen((open) => !open)}
        sidebarCollapsed={sidebarCollapsed}
        onAssistantClick={() => setAssistantOpen(true)}
      />

      {/* Content row: sidebar | main workspace | chatbot panel (when open) */}
      <div className="flex h-dvh">
        {/* Sidebar — full height, overlaps TopBar. While the mobile drawer is
            closed it is off-screen, so it is also made inert: its links must
            not be reachable with Tab when they can't be seen. */}
        <aside
          ref={asideRef}
          inert={!isDesktopNav && !sidebarOpen ? true : undefined}
          className={`fixed top-0 bottom-0 left-0 z-40 overflow-hidden border-r border-white/10 bg-gradient-to-b from-brand-navy to-brand-navy-deep px-4 py-6 max-lg:py-3 shadow-[4px_0_24px_-8px_rgba(2,6,23,0.35)] transition-[width,transform] lg:translate-x-0 ${
            sidebarCollapsed ? "w-[76px]" : "w-72"
          } ${sidebarOpen ? "translate-x-0" : "-translate-x-full"}`}
        >
          <div className="max-lg:pt-[65px] h-full">
            {isSuperAdmin ? (
              <SuperAdminSidebarContent
                onNavigate={() => setSidebarOpen(false)}
                cockpit={cockpit}
                collapsed={sidebarCollapsed}
                onToggleCollapsed={toggleCollapsed}
              />
            ) : (
              <SidebarContent onNavigate={() => setSidebarOpen(false)} role={role} locked={lock.locked} />
            )}
          </div>
        </aside>

        {/* Main billing workspace — flex-1, scrolls independently */}
        <main className={`relative flex-1 min-w-0 pt-[65px] ${drawerOpen ? "overflow-y-hidden" : "overflow-y-auto"} ${sidebarCollapsed ? "lg:pl-[76px]" : "lg:pl-72"}`}>
          {role === "super_admin" && (
            <>
              <PrivilegedSessionBanner />
              <TriageStrip />
            </>
          )}
          <TrialBanner />
          {/* Single source of truth for the sidebar-to-content gutter and page
              margins — every page renders here as {children} with no need to
              (and no longer any reason to) set its own horizontal padding. */}
          {/* pb-24 keeps breathing room under every page's last control (it
              was added for the old floating AI launcher, which now lives in
              the TopBar; kept so page endings don't shift). */}
          {/* overflow-x: clip avoids turning this element into a scroll container,
              which would prevent sticky page bars from pinning to <main>. */}
          <div className="min-w-0 max-w-full overflow-x-hidden supports-[overflow:clip]:overflow-x-clip px-4 pt-6 pb-24 sm:px-6 lg:px-8 lg:has-[[data-testid=next-step-panel]]:pr-[20.5rem]">
            {/* Super-admin page headers all take the sidebar's navy. */}
            <NoAccessNotice />
            <MfaOffBanner role={role} path={shellPath} />
            <ReadOnlyNote role={role} path={shellPath} />
            {role === "super_admin" && staffMfaRequired && authUser?.is_verified === false && authUser?.mfa_enrolment_required !== true ? (
              <p role="status" data-testid="mfa-prompt" className="mb-4 rounded-lg border border-amber-300 bg-amber-50 px-3 py-2 text-sm text-amber-900">
                Your account has no MFA yet. <Link to="/auth/mfa-required" className="font-semibold underline">Set up MFA now</Link>; you can keep working until you do.
              </p>
            ) : null}
            <PageHeaderAccentContext.Provider value={isSuperAdmin ? "navy" : null}>
              <Suspense fallback={<ContentSkeleton />}>
                {lock.locked && shellPath !== SUBSCRIPTION_PAGE ? (
                  <Navigate to={SUBSCRIPTION_PAGE} replace />
                ) : (
                  <>
                    {lock.checking && <ContentSkeleton />}
                    {/* The page mounts (hidden) while the subscription check
                        runs, so its code and data load in parallel instead of
                        waiting for the check first. A locked account is
                        redirected before anything is shown. */}
                    <div data-testid="shell-page" style={{ display: lock.checking ? "none" : "contents" }}>
                      {children}
                    </div>
                  </>
                )}
              </Suspense>
            </PageHeaderAccentContext.Provider>
          </div>
        </main>

        {/* AI Assistant panel — flex child on desktop, full-screen sheet on mobile */}
        {assistantMounted && (
          <Suspense fallback={null}>
            <AssistantPanel
              isOpen={assistantOpen}
              onClose={() => setAssistantOpen(false)}
            />
          </Suspense>
        )}
      </div>

      {/* The AI Assistant launcher lives in the TopBar at every width
          (onAssistantClick above). A floating bottom-right button sat on top
          of list rows, footer actions and primary buttons as pages scrolled. */}

      {role === "super_admin" && <CommandPalette />}
    </div>
  );
}
