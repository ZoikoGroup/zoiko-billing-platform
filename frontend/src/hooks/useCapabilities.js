import { useEffect, useState } from "react";
import { useAuth } from "../context/AuthContext";
import { getStoredUser } from "../api/client";
import { api } from "../service/api";

// What the signed-in user can do, from the server (GET /api/v1/me/capabilities). Screens use it to hide what the
// person cannot do instead of calling routes that refuse them. The server still enforces every route.
//
// Until the answer arrives (or if it cannot be fetched), the list is derived from the role with the same sets the
// server uses today, so a screen never flickers and never fires a request the role is certain to be refused.

const BILLING = ["org_admin", "billing_admin", "super_admin"];
const ROLE_DEFAULTS = {
  "invoice.issue": BILLING,
  "audit_log.read": BILLING,
  "einvoice.read": BILLING,
  "debit_note.create": BILLING,
  "tax_evidence.read": ["org_admin", "billing_admin", "finance_approver", "super_admin"],
  "tax_reports.read": ["org_admin", "finance_approver", "super_admin"],
  "finance_approval.decide": ["finance_approver"],
  "tax_registration.check": ["finance_approver"],
  "tax_activation.check": ["finance_approver"],
  "stripe_connect.manage": BILLING,
  "accounting_export.use": [...BILLING, "finance_approver"],
  "payout_reconciliation.manage": [...BILLING, "finance_approver"],
};

export function defaultCapabilities(role) {
  // No known role (no session): do not hide anything; the server decides.
  if (!role) return Object.fromEntries(Object.keys(ROLE_DEFAULTS).map((name) => [name, true]));
  return Object.fromEntries(Object.entries(ROLE_DEFAULTS).map(([name, roles]) => [name, roles.includes(role)]));
}

const cache = new Map(); // "<user id>:<role>" -> capabilities

export function clearCapabilitiesCache() {
  cache.clear();
}

export default function useCapabilities() {
  let auth = null;
  try { auth = useAuth(); } catch { /* rendered outside an AuthProvider: fall back to the stored session */ }  // eslint-disable-line react-hooks/rules-of-hooks
  const user = auth?.user ?? getStoredUser();
  const role = auth?.role ?? user?.role;
  const key = `${user?.id ?? "anon"}:${role}`;
  const [caps, setCaps] = useState(() => cache.get(key) || null);

  useEffect(() => {
    if (!auth || !user || !role || role === "super_admin") return undefined;
    if (cache.has(key)) { setCaps(cache.get(key)); return undefined; }
    let live = true;
    Promise.resolve()
      .then(() => api.get("/api/v1/me/capabilities"))
      .then((body) => {
        const list = body?.capabilities;
        if (list && typeof list === "object") { cache.set(key, list); if (live) setCaps(list); }
      })
      .catch(() => { /* keep the role defaults */ });
    return () => { live = false; };
  }, [key, user, role]);

  const merged = { ...defaultCapabilities(role), ...(caps || {}) };
  return { can: (name) => merged[name] === true, ready: caps !== null, capabilities: merged };
}
