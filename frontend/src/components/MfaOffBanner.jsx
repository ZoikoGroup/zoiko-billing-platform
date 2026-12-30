import { useState } from "react";
import { AlertTriangle, X } from "lucide-react";

import { useMfaSettings } from "../service/mfaSettings";
import { MFA_BANNER_KEY } from "../service/sessionStorage";

const TEXT = "MFA is turned off on this server. Turn it back on before go-live.";
/* Item 200 (29 Dec 2026): on the Tax Control Center the warning is a slim bar that can be collapsed until the next sign-in
 * (sessionStorage.js forgets it at each sign-in and sign-out). Its Overview and Pilot readiness always show it, and so does
 * every page outside the Tax Control Center. */
const ALWAYS = /^\/super-admin\/tax\/overview\/?$/;
const COLLAPSIBLE = /^\/super-admin\/tax(\/|$)/;

const isCollapsed = () => { try { return window.sessionStorage.getItem(MFA_BANNER_KEY) === "1"; } catch { return false; } };

/* Amber banner for Super Admins only (never customers): shown while either MFA server setting is false. */
export default function MfaOffBanner({ role, path = "" }) {
  const { tenantEnabled, staffRequired } = useMfaSettings();
  const [, redraw] = useState(0);
  if (role !== "super_admin" || (tenantEnabled && staffRequired)) return null;
  const collapsible = COLLAPSIBLE.test(path) && !ALWAYS.test(path);
  if (collapsible) {
    if (isCollapsed()) return null;
    const collapse = () => {
      try { window.sessionStorage.setItem(MFA_BANNER_KEY, "1"); } catch { /* it stays */ }
      redraw((n) => n + 1);
    };
    return (
      <div role="status" data-testid="mfa-off-banner" className="mb-3 flex items-center gap-2 rounded-lg border border-amber-300 bg-amber-50 py-0.5 pl-3 pr-1 text-xs font-medium text-amber-900">
        <AlertTriangle size={14} className="shrink-0" aria-hidden="true" />
        <span className="min-w-0 flex-1">{TEXT}</span>
        <button type="button" onClick={collapse} aria-label="Hide this warning until the next sign-in" title="Hide until the next sign-in"
          className="inline-flex h-7 w-7 shrink-0 items-center justify-center rounded-md hover:bg-amber-100 focus:outline-none focus-visible:ring-2 focus-visible:ring-amber-700 max-sm:h-11 max-sm:w-11">
          <X size={15} aria-hidden="true" />
        </button>
      </div>
    );
  }
  return (
    <p role="status" data-testid="mfa-off-banner" className="mb-4 rounded-lg border border-amber-300 bg-amber-50 px-3 py-2 text-sm font-medium text-amber-900">
      {TEXT}
    </p>
  );
}
