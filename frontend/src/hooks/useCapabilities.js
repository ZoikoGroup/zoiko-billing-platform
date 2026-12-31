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
  "settings_health.read": BILLING,
  "customer_import.use": BILLING,
  "tax_evidence.read": ["org_admin", "billing_admin", "finance_approver", "super_admin"],
  "tax_reports.read": ["org_admin", "finance_approver", "super_admin"],
  "finance_approval.decide": ["finance_approver"],
  "tax_registration.check": ["finance_approver"],
  "tax_activation.check": ["finance_approver"],
  "stripe_connect.manage": BILLING,
  "stripe_webhook.replay": BILLING,
  "provider_credentials.manage": BILLING,
  "tax_registration.write": BILLING,
  "tax_activation.propose": BILLING,
  "legal_basis.propose": BILLING,
  "customer.hard_delete": BILLING,
  "invoice.bulk_delete_drafts": BILLING,
  "product.bulk_delete": BILLING,
  "accounting_export.use": [...BILLING, "finance_approver"],
  "payout_reconciliation.manage": [...BILLING, "finance_approver"],
  // Finance Approver model (16 Dec 2026).
  "invoice.read": [...BILLING, "finance_approver", "auditor"],
  "customer.read": [...BILLING, "finance_approver", "auditor"],
  "billing_document.write": BILLING,
  "org_settings.write": ["org_admin", "super_admin"],
  "users.manage": ["org_admin", "super_admin"],
  "india_evidence.manage": ["org_admin", "finance_approver", "super_admin"],
  "approvals.view": ["org_admin", "finance_approver"],
  "approvals.decide": ["finance_approver"],
  // Period close and approval limits are behind their own switches (off by default): hidden until the server says so.
  "period_close.view": [],
  "period_close.request": [],
  "period_close.decide": [],
  "approval_threshold.propose": [],
  "approval_threshold.decide": [],
};

export function defaultCapabilities(role) {
  // No known role (no session): do not hide anything; the server decides.
  if (!role) return Object.fromEntries(Object.keys(ROLE_DEFAULTS).map((name) => [name, true]));
  return Object.fromEntries(Object.entries(ROLE_DEFAULTS).map(([name, roles]) => [name, roles.includes(role)]));
}

const cache = new Map(); // "<user id>:<role>" -> { capabilities, uses_legacy_tax, test_organization }

export function clearCapabilitiesCache() {
  cache.clear();
}

export default function useCapabilities() {
  let auth = null;
  try { auth = useAuth(); } catch { /* rendered outside an AuthProvider: fall back to the stored session */ }  // eslint-disable-line react-hooks/rules-of-hooks
  const user = auth?.user ?? getStoredUser();
  const role = auth?.role ?? user?.role;
  const key = `${user?.id ?? "anon"}:${role}`;
  const [answer, setAnswer] = useState(() => cache.get(key) || null);

  useEffect(() => {
    if (!auth || !user || !role || role === "super_admin") return undefined;
    if (cache.has(key)) { setAnswer(cache.get(key)); return undefined; }
    let live = true;
    Promise.resolve()
      .then(() => api.get("/api/v1/me/capabilities"))
      .then((body) => {
        const list = body?.capabilities;
        if (list && typeof list === "object") {
          const entry = { capabilities: list, uses_legacy_tax: body.uses_legacy_tax !== false, test_organization: body.test_organization === true };
          cache.set(key, entry);
          if (live) setAnswer(entry);
        }
      })
      .catch(() => { /* keep the role defaults */ });
    return () => { live = false; };
  }, [key, user, role]);

  const merged = { ...defaultCapabilities(role), ...(answer?.capabilities || {}) };
  // Legacy tax pages stay visible until the server says every seller entity is on the governed regime.
  return { can: (name) => merged[name] === true, role, ready: answer !== null, capabilities: merged,
           usesLegacyTax: answer ? answer.uses_legacy_tax : true,
           testOrganization: answer?.test_organization === true };
}
