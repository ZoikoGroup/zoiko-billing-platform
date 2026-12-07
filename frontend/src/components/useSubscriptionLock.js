import { useEffect, useState } from "react";
import { getZoikoSubscriptionCached } from "../service/platformSelfServiceApi";

export const SUBSCRIPTION_PAGE = "/billing/workspace/zoiko-subscription";

// Roles that own the org's Zoiko subscription and can read/pay for it.
const PAYING_ROLES = new Set(["org_admin", "billing_admin"]);
// Any other org role is locked out entirely while the account is locked.
const ORG_ROLES = new Set(["org_admin", "billing_admin", "finance_approver", "auditor"]);

// The workspace is closed only when the backend gate (require_active_subscription)
// would block it anyway: a SUSPENDED subscription. Only the Zoiko Subscription
// page (to pay) stays reachable; paying activates the plan and lifts the lock.
// During the trial's recovery window (trial_recovery) the org keeps read /
// export access and TrialBanner shows the countdown and the pay CTA. A used
// trial with no subscription is moved into trial_recovery by the backend when
// this payload is read, and a paid-then-cancelled org is deliberately left
// alone there, so neither is locked here.
export function isLockedPayload(payload) {
  if (!payload) return false;
  return String(payload.subscription?.status || "").toLowerCase() === "suspended";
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
