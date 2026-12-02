import { useEffect, useState } from "react";
import { getZoikoSubscriptionCached } from "../service/platformSelfServiceApi";

export const SUBSCRIPTION_PAGE = "/billing/workspace/zoiko-subscription";

// Roles that own the org's Zoiko subscription and can read/pay for it.
const PAYING_ROLES = new Set(["org_admin", "billing_admin"]);
// Any other org role is locked out entirely while the account is locked.
const ORG_ROLES = new Set(["org_admin", "billing_admin", "finance_approver", "auditor"]);

// After the free trial is over and nothing has been paid, the workspace is
// closed: the trial's read-only recovery window, a suspension, or a used
// trial with no subscription at all. Only the Zoiko Subscription page (to
// pay) stays reachable. Paying activates the plan and lifts the lock.
export function isLockedPayload(payload) {
  if (!payload) return false;
  const status = String(payload.subscription?.status || "").toLowerCase();
  if (status === "suspended" || status === "trial_recovery") return true;
  return !payload.subscription && Boolean(payload.account) && payload.account.trial_eligible === false;
}

/**
 * { checking, locked, canPay } for the signed-in org user. Shares the cached
 * zoiko-subscription read with TrialBanner and the subscription page, so it
 * adds no request. Super admins are never locked. A failed read never locks
 * anyone out (the backend's own access gate still blocks data).
 */
export default function useSubscriptionLock(role) {
  const applies = Boolean(role) && ORG_ROLES.has(role);
  const canPay = PAYING_ROLES.has(role);
  const [state, setState] = useState({ checking: applies && canPay, locked: false });

  useEffect(() => {
    if (!applies || !canPay) {
      setState({ checking: false, locked: false });
      return undefined;
    }
    let alive = true;
    getZoikoSubscriptionCached()
      .then((payload) => { if (alive) setState({ checking: false, locked: isLockedPayload(payload) }); })
      .catch(() => { if (alive) setState({ checking: false, locked: false }); });
    return () => { alive = false; };
  }, [applies, canPay]);

  return { ...state, canPay };
}
