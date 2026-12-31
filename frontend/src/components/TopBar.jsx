import { useState, useRef, useEffect } from "react";
import { Link, useNavigate } from "react-router-dom";
import { Bell, ChevronDown, User, Building, ListChecks, LogOut, Menu, X, HelpCircle, Sparkles } from "lucide-react";
import { useAuth } from "../context/AuthContext";
import { useCommandCenter } from "../context/CommandCenterContext";
import { ROLE_LABELS } from "../config/roles";
import CompanyMark from "./CompanyMark";
import useCompany from "../hooks/useCompany";
import { Skeleton } from "./saas-ui";
import NotificationBell from "./notifications/NotificationBell";
import DisplayNameDialog from "./DisplayNameDialog";
import MyProfileDialog from "./MyProfileDialog";
import useMyActions from "../hooks/useMyActions";
import { hasMyActions, myActionsPath } from "../service/myActionsService";
import { displayNameOf, initialsOf, labelOf } from "../utils/userIdentity";

const NOTIFICATIONS_ROUTE_BY_ROLE = {
  billing_admin: "/billing/workspace/notifications",
  finance_approver: "/billing/workspace/notifications",
  org_admin: "/organization-admin/notifications",
  super_admin: "/super-admin/notifications",
};


// Item 356: the company the person works in, with its own logo and the person's role. Zoiko's staff work across companies, so they
// have none; the product's own logo is at the top of the menu (and here only while a staff member's menu is closed on a phone).
const HOME = { org_admin: "/organization-admin/dashboard", billing_admin: "/billing", finance_approver: "/billing/my-work", auditor: "/billing" };

function CompanyIdentity({ role }) {
  const { name, logo, loading } = useCompany();
  const shown = name || "Your company";
  return (
    <Link to={HOME[role] || "/billing"} data-testid="company-identity" aria-label={loading ? "Home" : `${shown}, ${ROLE_LABELS[role] || "member"}. Go to your home page`}
      className="flex min-h-11 min-w-0 items-center gap-2 rounded-lg pr-1 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-brand-500 sm:gap-3">
      {loading ? <Skeleton className="h-9 w-9 shrink-0" /> : <CompanyMark name={shown} logo={logo} />}
      <span className="min-w-0 leading-tight">
        {loading ? <Skeleton className="h-4 w-20 sm:w-28" /> : <span className="block truncate text-sm font-semibold text-slate-900 dark:text-slate-50" title={shown}>{shown}</span>}
        <span className="block truncate text-xs text-slate-600 dark:text-slate-300">
          {role === "org_admin" ? <><span className="sm:hidden">Org Admin</span><span className="hidden sm:inline">{ROLE_LABELS[role]}</span></> : ROLE_LABELS[role] || "Member"}
        </span>
      </span>
    </Link>
  );
}

/** My actions (item 221): how many things this person can decide or must do next. No number while it is not known. */
function MyActionsLink({ role }) {
  const { mine } = useMyActions(role);
  const name = role === "finance_approver" ? "My work" : "My actions";
  const label = mine > 0 ? `${name} (${mine} waiting for you)` : name;
  return (
    <Link to={myActionsPath(role)} aria-label={label} title={label}
      className="relative p-3 sm:p-2 rounded-full text-gray-600 hover:text-gray-900 hover:bg-gray-100 dark:text-slate-300 dark:hover:bg-slate-800 dark:hover:text-white transition-colors focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-brand-500">
      <ListChecks size={20} />
      {mine > 0 && (
        <span data-testid="my-actions-badge" aria-hidden="true"
          className="absolute -right-0.5 -top-0.5 flex h-[18px] min-w-[18px] items-center justify-center rounded-full bg-blue-700 px-1 text-[10px] font-bold leading-none text-white ring-2 ring-white">
          {mine > 99 ? "99+" : mine}
        </span>
      )}
    </Link>
  );
}

// Org users (org_admin / billing_admin) get the live in-app bell
// (components/notifications/NotificationBell: Server-Sent Events, dropdown,
// toasts). Super Admin's bell counts unread platform notifications instead.
const LIVE_BELL_ROLES = ["org_admin", "billing_admin", "finance_approver"];

export default function TopBar({ menuOpen = false, onMenuClick, sidebarCollapsed = false, onAssistantClick }) {
  const [isDropdownOpen, setIsDropdownOpen] = useState(false);
  const dropdownRef = useRef(null);
  const { user, role, logout } = useAuth();
  const [nameOpen, setNameOpen] = useState(false);
  const commandCenter = useCommandCenter({ required: false });
  // Super Admin bell: unread platform notifications (open attention items and
  // approvals waiting for this user) from /api/super-admin/notifications/unread-count,
  // polled by the Command Center shell and updated as soon as the
  // Notifications page marks items read.
  const superAdminUnread = role === "super_admin" ? Number(commandCenter?.notificationUnreadCount) || 0 : 0;
  const navigate = useNavigate();

  // Close dropdown when clicking outside
  useEffect(() => {
    const handleClickOutside = (event) => {
      if (dropdownRef.current && !dropdownRef.current.contains(event.target)) {
        setIsDropdownOpen(false);
      }
    };
    document.addEventListener("mousedown", handleClickOutside);
    return () => document.removeEventListener("mousedown", handleClickOutside);
  }, []);

  // Close dropdown on Escape
  useEffect(() => {
    const handleEscape = (event) => {
      if (event.key === "Escape") setIsDropdownOpen(false);
    };
    document.addEventListener("keydown", handleEscape);
    return () => document.removeEventListener("keydown", handleEscape);
  }, []);

  const closeDropdown = () => setIsDropdownOpen(false);

  const handleSignOut = () => {
    setIsDropdownOpen(false);
    const home = user?.role === "super_admin" ? "/super-admin/login" : "/login";   // staff sign in on their own page
    logout();
    navigate(home, { replace: true });
  };

  return (
    <header className={`fixed top-0 left-0 right-0 h-[65px] bg-white border-b border-gray-200 dark:bg-slate-900 dark:border-slate-700 flex items-center justify-between gap-1 sm:gap-3 px-4 sm:px-6 z-50 shadow-sm transition-[left] ${sidebarCollapsed ? "lg:left-[76px]" : "lg:left-72"}`}>
      {/* Left: Brand + Organization/Workspace Context */}
      <div className="flex min-w-0 items-center gap-2">
        {onMenuClick && (
          <button
            type="button"
            onClick={onMenuClick}
            className="lg:hidden -ml-2 inline-flex h-11 w-11 shrink-0 items-center justify-center rounded-2xl border border-[#E5E0D9] bg-white text-[#6B6560] shadow-[0_1px_3px_rgba(0,0,0,0.04)] transition hover:shadow-[0_8px_24px_rgba(0,0,0,0.06)] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-brand-500"
            aria-label="Toggle navigation"
            aria-expanded={menuOpen}
          >
            {menuOpen ? <X className="h-5 w-5" /> : <Menu className="h-5 w-5" />}
          </button>
        )}
        {role === "super_admin" ? (
          <>
            <Link to="/super-admin/dashboard"
              className="flex min-h-11 shrink-0 items-center rounded-lg bg-white focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-brand-500 lg:hidden">
              <img src="/zoiko-billing-logo-sm.png" alt="Zoiko Billing" width="101" height="36" className="h-9 w-auto" />
            </Link>
            <span className="hidden text-sm font-semibold text-slate-900 lg:block dark:text-slate-50">Zoiko staff</span>
          </>
        ) : <CompanyIdentity role={role} />}
      </div>

      {/* Right: Actions & User Dropdown */}
      <div className="flex shrink-0 items-center gap-0 sm:gap-4">
        {/* AI assistant launcher, at every width. It used to float at the
            bottom-right of the page, where it covered list rows, footer
            actions and "Next"/"Record Payment" buttons as pages scrolled. */}
        {onAssistantClick && (
          <button
            type="button"
            onClick={onAssistantClick}
            aria-label="Open AI Billing Assistant"
            title="AI Billing Assistant"
            className="inline-flex h-11 w-11 shrink-0 items-center justify-center rounded-full hover:bg-gray-100 dark:hover:bg-slate-800 transition-colors focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-brand-500"
          >
            <Sparkles size={20} aria-hidden="true" className="text-gray-600 dark:text-slate-300" />
          </button>
        )}

        {/* Help / support */}
        {role === "billing_admin" && (
          <Link
            to="/billing/workspace/help"
            className="hidden sm:inline-flex p-2 rounded-full text-gray-600 hover:text-gray-900 hover:bg-gray-100 dark:text-slate-300 dark:hover:bg-slate-800 dark:hover:text-white transition-colors focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-brand-500"
            aria-label="Help and documentation"
          >
            <HelpCircle size={20} />
          </Link>
        )}

        {hasMyActions(role) ? <MyActionsLink role={role} /> : null}

        {/* Notification Icon — links to each role's real (non-fabricated)
            notifications feed: the org-scoped billing feed for org_admin /
            billing_admin, and the platform feed (open attention items + approvals waiting
            for the user) for super_admin. The badge is the real unread in-app
            notification count for org users and the unread platform-notification
            count for super_admin; there is never a fake "unread" dot (ORG-01). Roles without a feed get an inert placeholder. */}
        {LIVE_BELL_ROLES.includes(role) ? (
          <NotificationBell feedHref={NOTIFICATIONS_ROUTE_BY_ROLE[role]} />
        ) : NOTIFICATIONS_ROUTE_BY_ROLE[role] ? (
          <Link
            to={NOTIFICATIONS_ROUTE_BY_ROLE[role]}
            className="relative p-3 sm:p-2 rounded-full text-gray-600 hover:text-gray-900 hover:bg-gray-100 dark:text-slate-300 dark:hover:bg-slate-800 dark:hover:text-white transition-colors focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-brand-500"
            aria-label={superAdminUnread > 0 ? `Notifications (${superAdminUnread} unread)` : "Notifications"}
            title={superAdminUnread > 0 ? `${superAdminUnread} unread notification${superAdminUnread === 1 ? "" : "s"}` : "Notifications"}
          >
            <Bell size={20} />
            {superAdminUnread > 0 && (
              <span
                data-testid="bell-badge"
                aria-hidden="true"
                className="absolute -right-0.5 -top-0.5 flex h-[18px] min-w-[18px] items-center justify-center rounded-full bg-red-600 px-1 text-[10px] font-bold leading-none text-white ring-2 ring-white"
              >
                {superAdminUnread > 99 ? "99+" : superAdminUnread}
              </span>
            )}
          </Link>
        ) : (
          <button
            type="button"
            disabled
            title="Notifications are not yet available for this workspace"
            aria-label="Notifications (not yet available)"
            className="p-3 sm:p-2 rounded-full text-gray-300 cursor-not-allowed"
          >
            <Bell size={20} />
          </button>
        )}

        {/* Divider */}
        <div className="hidden sm:block w-px h-7 bg-gray-200" />

        {/* User Menu Container */}
        <div className="relative" ref={dropdownRef}>
          <button
            type="button"
            onClick={() => setIsDropdownOpen((v) => !v)}
            className="flex items-center gap-3 p-1 sm:p-1.5 rounded-lg hover:bg-gray-50 dark:hover:bg-slate-800 transition-colors focus:outline-none focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-brand-500"
            aria-haspopup="menu"
            aria-expanded={isDropdownOpen}
            aria-label="Open account menu"
          >
            {/* User Avatar */}
            <div className="w-9 h-9 shrink-0 rounded-full bg-gradient-to-br from-[#1a0933] to-purple-800 text-white font-semibold text-sm flex items-center justify-center">
              {initialsOf(user)}
            </div>

            {/* User Details & Role Badge — collapses on narrow viewports */}
            <div className="hidden flex-col items-start text-left sm:flex">
              <span className="text-sm font-semibold text-gray-800 dark:text-slate-50 leading-tight">
                {labelOf(user) || "User"}
              </span>
              {/* Name with the email underneath (the sidebar footer shows name + role). */}
              {user?.email && displayNameOf(user) ? (
                <span className="text-[11px] text-gray-600 dark:text-slate-300 leading-tight mt-0.5" data-testid="topbar-email">{user.email}</span>
              ) : null}
            </div>

            <ChevronDown size={16} className="hidden text-gray-400 sm:block" />
          </button>

          {/* Dropdown Menu */}
          {isDropdownOpen && (
            <div className="absolute right-0 top-full mt-2 w-56 bg-white border border-gray-200 rounded-xl shadow-lg p-1.5 flex flex-col gap-1 z-50">
              {role === "super_admin" ? (
                <button
                  type="button"
                  onClick={() => { closeDropdown(); setNameOpen(true); }}
                  className="flex w-full items-center gap-2.5 px-3 py-2 text-left text-sm text-gray-700 rounded-lg hover:bg-gray-100 transition-colors"
                >
                  <User size={16} /> Change display name
                </button>
              ) : (
                <button
                  type="button"
                  onClick={() => { closeDropdown(); setNameOpen(true); }}
                  className="flex w-full items-center gap-2.5 px-3 py-2 text-left text-sm text-gray-700 rounded-lg hover:bg-gray-100 transition-colors"
                >
                  <User size={16} /> My profile
                </button>
              )}
              {role === "super_admin" ? null : role === "billing_admin" ? (
                <>
                  <Link
                    to="/billing/workspace/organization"
                    onClick={closeDropdown}
                    className="flex items-center gap-2.5 px-3 py-2 text-sm text-gray-700 rounded-lg hover:bg-gray-100 transition-colors"
                  >
                    <Building size={16} /> Organization Profile
                  </Link>
                  <Link
                    to="/billing/settings"
                    onClick={closeDropdown}
                    className="flex items-center gap-2.5 px-3 py-2 text-sm text-gray-700 rounded-lg hover:bg-gray-100 transition-colors"
                  >
                    <User size={16} /> Billing Settings
                  </Link>
                </>
              ) : (
                <Link
                  to="/organization-admin/organization"
                  onClick={closeDropdown}
                  className="flex items-center gap-2.5 px-3 py-2 text-sm text-gray-700 rounded-lg hover:bg-gray-100 transition-colors"
                >
                  <Building size={16} /> Organization
                </Link>
              )}

              <div className="h-px bg-gray-100 my-1" />

              {/* Sign Out Action */}
              <button
                onClick={handleSignOut}
                className="w-full flex items-center gap-2.5 px-3 py-2 text-sm text-red-600 rounded-lg hover:bg-red-50 transition-colors font-medium text-left"
              >
                <LogOut size={16} /> Sign Out
              </button>
            </div>
          )}
        </div>
      </div>
      {role === "super_admin" ? <DisplayNameDialog open={nameOpen} onClose={() => setNameOpen(false)} />
        : <MyProfileDialog open={nameOpen} onClose={() => setNameOpen(false)} />}
    </header>
  );
}
