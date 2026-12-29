/**
 * customer-limit.jsx
 * ------------------
 * The plan's customer cap (billing.customer.max) on the Customers page
 * (BUG-05). The backend already refuses the customer past the cap (403
 * SUBSCRIPTION_LIMIT_REACHED on create, a failed row on import); this makes
 * the cap visible BEFORE the user fills in a form or uploads a file:
 *  - useCustomerLimit(): live usage vs. limit from GET /billing/workspace/
 *    plan-limits (the same read the Zoiko Subscription page uses). Fails
 *    silent: a viewer who can't read it, or an unlimited plan, gets null
 *    and the page behaves as before (the server still enforces the cap).
 *  - CustomerLimitBanner: "limit reached" (and an 80% "near limit" hint,
 *    the same threshold as the subscription page's usage bars) with a link
 *    to the Zoiko Subscription page.
 */

import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { AlertTriangle, Lock } from "lucide-react";
import { platformSelfServiceApi } from "../../../service/platformSelfServiceApi";
import { SUBSCRIPTION_PAGE } from "../../../components/useSubscriptionLock";
import { mayEditBilling } from "../../../components/EditorOnly";

export const CUSTOMER_LIMIT_KEY = "billing.customer.max";
// Same "near" threshold as WorkspaceZoikoSubscriptionPage's usage bars.
export const NEAR_LIMIT_PERCENT = 80;

/**
 * { limit, used, remaining, reached, near, trial } from a plan-limits payload, or
 * null when the plan has no customer cap (value null = unlimited /
 * contract-governed) or usage wasn't counted.
 */
export function customerLimitFromPlanLimits(payload) {
  const row = (payload?.entitlements || []).find((e) => e?.key === CUSTOMER_LIMIT_KEY);
  if (!row || row.value === null || row.value === undefined || row.value === "") return null;
  const limit = Number(row.value);
  const used = Number(row.current_usage);
  if (!Number.isFinite(limit) || limit < 0 || row.current_usage == null || !Number.isFinite(used)) return null;
  const reached = used >= limit;
  return {
    limit,
    used,
    remaining: Math.max(limit - used, 0),
    reached,
    trial: payload?.trial === true,
    near: !reached && limit > 0 && (used / limit) * 100 >= NEAR_LIMIT_PERCENT,
  };
}

/** The org's customer cap and live usage; `refresh()` re-reads it after a create/import. */
export function useCustomerLimit() {
  const [state, setState] = useState(null);
  const refresh = useCallback(() => {
    if (!mayEditBilling()) return undefined;        // only people who add customers need the cap; the server refuses the rest
    let alive = true;
    Promise.resolve()
      .then(() => platformSelfServiceApi.getPlanLimits())
      .then((payload) => { if (alive) setState(customerLimitFromPlanLimits(payload)); })
      // Fail silent: the banner is a hint, the server enforces the cap.
      .catch(() => {});
    return () => { alive = false; };
  }, []);
  useEffect(() => refresh(), [refresh]);
  return [state, refresh];
}

/**
 * The structured error SubscriptionLimitReached renders, built from the
 * live usage so the "New Customer" / "Import" buttons can show the same
 * panel the server's 403 produces, without a round trip.
 */
export function customerLimitError(customerLimit) {
  if (!customerLimit) return null;
  return {
    code: "SUBSCRIPTION_LIMIT_REACHED",
    entity: "customer",
    currentUsage: customerLimit.used,
    limit: customerLimit.limit,
    remaining: customerLimit.remaining,
    trial: customerLimit.trial,
  };
}

/** Page banner: limit reached (amber alert) or near it (quiet hint). Renders nothing otherwise. */
export function CustomerLimitBanner({ customerLimit, plural = "Customers" }) {
  if (!customerLimit || (!customerLimit.reached && !customerLimit.near)) return null;
  const { limit, used, remaining, reached, trial } = customerLimit;
  const noun = plural.toLowerCase();

  if (reached) {
    return (
      <div role="alert" data-testid="customer-limit-banner"
        className="mb-4 flex flex-wrap items-start gap-3 rounded-2xl border border-amber-300 bg-amber-50 px-4 py-3 text-sm text-amber-900">
        <Lock size={18} className="mt-0.5 shrink-0 text-amber-600" />
        <div className="min-w-0 flex-1">
          <p className="font-semibold">You've reached your {trial ? "free trial's" : "plan's"} limit of {limit} {noun}.</p>
          <p className="mt-0.5 text-amber-800/90">
            {used > limit
              ? `You have ${used} ${noun}, which is above your ${trial ? "free trial's" : "current plan's"} limit. `
              : ""}
            {trial ? "Activate a paid plan" : "Upgrade your plan"} to add more {noun}.
          </p>
        </div>
        <Link to={SUBSCRIPTION_PAGE}
          className="inline-flex shrink-0 items-center rounded-xl bg-amber-600 px-3.5 py-2 text-xs font-semibold text-white shadow-sm transition-all hover:bg-amber-700 hover:shadow-md">
          Upgrade plan
        </Link>
      </div>
    );
  }

  return (
    <div role="status" data-testid="customer-limit-banner"
      className="mb-4 flex flex-wrap items-start gap-3 rounded-2xl border border-sky-200 bg-sky-50 px-4 py-3 text-sm text-sky-900">
      <AlertTriangle size={18} className="mt-0.5 shrink-0 text-sky-600" />
      <p className="min-w-0 flex-1">
        You're using {used} of {limit} {noun} {trial ? "in your free trial" : "on your plan"} ({remaining} left).
        {" "}Upgrade before you reach the limit to keep adding {noun}.
      </p>
      <Link to={SUBSCRIPTION_PAGE} className="shrink-0 text-xs font-semibold text-sky-700 underline-offset-2 hover:underline">
        View plans
      </Link>
    </div>
  );
}
