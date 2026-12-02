import { useCallback, useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import {
  AlertCircle,
  AlertTriangle,
  ArrowRight,
  CalendarClock,
  ChevronDown,
  CreditCard,
  Lock,
  Rocket,
  ShieldCheck,
  X,
} from "lucide-react";
import { useAuth } from "../context/AuthContext";
import {
  platformSelfServiceApi,
  getZoikoSubscriptionCached,
  invalidateZoikoSubscriptionCache,
} from "../service/platformSelfServiceApi";
import { formatDisplayDate } from "../utils/billing-helpers";

/**
 * Persistent subscription-state banner, mounted once in BillingShell so it is
 * app-wide for every org-facing view. It speaks for every state in which the
 * org is NOT on a paid, working plan:
 *
 *   trialing        free trial running (days left, upgrade CTA)
 *   trial_recovery  trial ended unpaid: read / export only until recovery ends
 *   suspended       account suspended (trial or invoice lapsed) — cannot be dismissed
 *   pending         plan chosen, first payment not made yet
 *   past_due / restricted  a payment failed
 *   no subscription the org never started one (start-trial CTA)
 *
 * Paid CTAs go through POST /billing/workspace/trial/convert (the backend
 * picks Stripe Checkout, a manual invoice or an assisted quote) or straight to
 * an existing payable invoice's checkout. Dismissal is per-session and scoped
 * to (status, subscription id), so a status change re-surfaces the banner.
 * Once the payment clears the subscription is ACTIVE and the banner is gone.
 */
const TRIAL_ROLES = new Set(["billing_admin", "org_admin"]);
const TRIAL_DAYS = 14;
const SUBSCRIPTION_PAGE = "/billing/workspace/zoiko-subscription";
const NON_PAYABLE = new Set(["draft", "paid", "voided", "credited"]);

function sessionDismissKey(status, subscriptionId) {
  return `zoiko_billing_trial_banner_dismissed:${status}:${subscriptionId}`;
}

function daysUntil(isoDate) {
  if (!isoDate) return null;
  const ms = Date.parse(isoDate) - Date.now();
  return Math.max(0, Math.ceil(ms / 86400000));
}

function fmtDate(isoDate) {
  return isoDate ? formatDisplayDate(isoDate) : null;
}

function payableInvoice(invoices = []) {
  const open = invoices.filter(
    (i) => Number(i.balance_due) > 0.005 && !NON_PAYABLE.has(String(i.status || "").toLowerCase()),
  );
  return open.find((i) => i.public_token) || null;
}

// Visual + copy for each state. `tone` drives colours; `kind` drives the CTA.
function describe(state, sub, days, dateLabel) {
  switch (state) {
    case "trialing":
      return {
        tone: days != null && days <= 3 ? "red" : "amber",
        icon: Rocket,
        shortTitle: "Free trial",
        title: "You're on the free trial",
        badge: days != null ? `${days} day${days === 1 ? "" : "s"} left` : null,
        detail: dateLabel
          ? `Your plan runs until ${dateLabel}. Conversion keeps everything — usage, data, and configuration are never reset.`
          : "Convert to a paid plan to keep using Billing after the trial.",
        note: "Quotes and invoices you create during the trial carry a “Free trial” banner until you upgrade.",
        cta: "Continue with paid plan",
        shortCta: "Upgrade",
        kind: "convert",
      };
    case "trial_recovery":
      return {
        tone: "red",
        icon: AlertCircle,
        shortTitle: "Trial ended",
        title: "Your free trial ended — you're in the recovery window",
        badge: "Read / Export only",
        detail: dateLabel
          ? `Recovery access until ${dateLabel} — convert to a paid plan to restore full access. After that date the account is suspended.`
          : "Convert to a paid plan to restore full access.",
        cta: "Restore full access",
        shortCta: "Restore",
        kind: "convert",
      };
    case "suspended":
      return {
        tone: "red",
        icon: Lock,
        shortTitle: "Account suspended",
        title: "Your account is suspended",
        badge: "Access blocked",
        detail: sub?.trial_ends_at || !sub?.current_period_start
          ? "Your free trial ended without payment, so billing features are blocked. Pay for a plan to reactivate instantly — your data is kept."
          : "A subscription invoice went unpaid, so billing features are blocked. Pay the outstanding invoice to reactivate instantly — your data is kept.",
        cta: "Pay & reactivate",
        shortCta: "Reactivate",
        kind: "pay",
        locked: true,
      };
    case "pending":
      return {
        tone: "amber",
        icon: CreditCard,
        shortTitle: "Payment pending",
        title: "Your plan is waiting for its first payment",
        badge: "Not active yet",
        detail: "Complete the payment to activate your plan and unlock every billing feature.",
        cta: "Complete payment",
        shortCta: "Pay",
        kind: "pay",
      };
    case "past_due":
    case "restricted":
      return {
        tone: "red",
        icon: AlertTriangle,
        shortTitle: "Payment failed",
        title: state === "restricted" ? "Payment overdue — new paid features are restricted" : "Your last subscription payment failed",
        badge: state === "restricted" ? "Restricted" : "Past due",
        detail: "Settle the outstanding Zoiko invoice to avoid suspension.",
        cta: "Pay invoice",
        shortCta: "Pay",
        kind: "invoice",
      };
    case "none_used":
      return {
        tone: "red",
        icon: Lock,
        shortTitle: "No active plan",
        title: "Your free trial is over and there is no active plan",
        badge: "Access blocked",
        detail: "Choose a paid plan to keep using Zoiko Billing — your data is kept.",
        cta: "Choose a plan",
        shortCta: "Plans",
        kind: "plans",
        locked: true,
      };
    case "none":
      return {
        tone: "blue",
        icon: Rocket,
        shortTitle: "No plan yet",
        title: "Your organization doesn't have a Zoiko plan yet",
        badge: null,
        detail: `Start a free ${TRIAL_DAYS}-day trial now — no payment needed — or pick a paid plan.`,
        cta: "Start free trial",
        shortCta: "Start trial",
        kind: "start",
      };
    default:
      return null;
  }
}

const TONES = {
  amber: { wrap: "border-amber-300 bg-amber-50", bar: "bg-amber-100", fill: "bg-amber-500", icon: "bg-amber-100 text-amber-700", badge: "bg-amber-600" },
  red: { wrap: "border-red-300 bg-red-50", bar: "bg-red-100", fill: "bg-red-500", icon: "bg-red-100 text-red-700", badge: "bg-red-600" },
  blue: { wrap: "border-blue-300 bg-blue-50", bar: "bg-blue-100", fill: "bg-blue-500", icon: "bg-blue-100 text-blue-700", badge: "bg-blue-600" },
};

function ActionMessage({ actionMsg, actionError, busy }) {
  if (busy) {
    return (
      <p className="text-xs font-medium text-blue-700 flex items-center gap-1.5">
        <span className="inline-block h-3.5 w-3.5 rounded-full border-2 border-blue-600 border-t-transparent animate-spin" />
        Preparing your payment…
      </p>
    );
  }
  if (actionError) {
    return (
      <p className="text-xs font-medium text-red-700 flex items-center gap-1.5">
        <AlertCircle className="w-3.5 h-3.5 shrink-0" />
        <span>{actionError} Nothing has changed — retry or review your subscription.</span>
      </p>
    );
  }
  if (actionMsg) {
    return (
      <p className="text-xs font-medium text-emerald-800 flex items-center gap-1.5">
        <ShieldCheck className="w-3.5 h-3.5 shrink-0" />
        <span>{actionMsg}</span>
      </p>
    );
  }
  return null;
}

export default function TrialBanner() {
  const { role } = useAuth();
  const navigate = useNavigate();
  const [payload, setPayload] = useState(null);
  const [loading, setLoading] = useState(true);
  const [dismissed, setDismissed] = useState(false);
  const [busy, setBusy] = useState(false);
  const [actionMsg, setActionMsg] = useState(null);
  const [actionError, setActionError] = useState(null);
  // Phones only: the details sit behind a toggle so the banner stays one
  // compact strip. From sm up they are always shown.
  const [showDetails, setShowDetails] = useState(false);

  const eligible = role && TRIAL_ROLES.has(role);
  const subscription = payload?.subscription || null;
  const status = String(subscription?.status || "").toLowerCase();
  const state = subscription
    ? status
    : payload?.account
      ? (payload.account.trial_eligible === false ? "none_used" : "none")
      : null;
  const dismissKey = state ? sessionDismissKey(state, subscription?.id ?? "none") : null;

  useEffect(() => {
    if (!eligible) {
      setLoading(false);
      return;
    }
    let alive = true;
    getZoikoSubscriptionCached()
      .then((res) => {
        if (alive) setPayload(res || null);
      })
      .catch(() => {
        // Banner is progressive enhancement — a failed read must never
        // block any billing page.
      })
      .finally(() => {
        if (alive) setLoading(false);
      });
    return () => {
      alive = false;
    };
  }, [eligible]);

  useEffect(() => {
    if (!dismissKey) return;
    try {
      if (sessionStorage.getItem(dismissKey) === "1") setDismissed(true);
    } catch { /* storage unavailable: just show the banner */ }
  }, [dismissKey]);

  const handleDismiss = () => {
    try { if (dismissKey) sessionStorage.setItem(dismissKey, "1"); } catch { /* ignore */ }
    setDismissed(true);
  };

  const followRoute = useCallback((route) => {
    if (route?.mode === "checkout" && route.checkout_url) {
      window.location.href = route.checkout_url;
      return;
    }
    if (route?.mode === "assisted_quote" && route.quote_url) {
      window.location.href = route.quote_url;
      return;
    }
    if (route?.mode === "invoice_due") {
      if (route.public_token) navigate(`/platform-invoice/${route.public_token}`);
      else setActionMsg("Your invoice is ready — a Super Admin records the payment once it clears.");
      return;
    }
    setActionMsg("Please review your subscription for the next step.");
  }, [navigate]);

  const handleAction = useCallback(async (kind) => {
    setActionError(null);
    setActionMsg(null);

    if (kind === "plans") {
      navigate(SUBSCRIPTION_PAGE);
      return;
    }
    if (kind === "invoice" || kind === "pay") {
      const inv = payableInvoice(payload?.invoices);
      if (inv) {
        navigate(`/platform-invoice/${inv.public_token}/checkout`);
        return;
      }
      if (kind === "invoice") {
        navigate(SUBSCRIPTION_PAGE);
        return;
      }
    }

    setBusy(true);
    try {
      if (kind === "start") {
        await platformSelfServiceApi.startTrial();
        invalidateZoikoSubscriptionCache();
        const fresh = await getZoikoSubscriptionCached();
        setPayload(fresh || null);
        setActionMsg("Your free trial has started.");
        return;
      }
      const route = await platformSelfServiceApi.convertTrialToPaid({ payment_method: "card" });
      invalidateZoikoSubscriptionCache();
      followRoute(route);
    } catch (err) {
      setActionError(err?.message || (kind === "start" ? "Could not start the trial." : "Could not start the payment."));
    } finally {
      setBusy(false);
    }
  }, [payload, navigate, followRoute]);

  // On the dashboards the banner is permanent — it can't be dismissed, so the
  // subscription state is always the first thing an admin sees there.
  const onDashboard = typeof window !== "undefined" && /\/dashboard\/?$/.test(window.location?.pathname || "");
  const recovery = state === "trial_recovery";
  const days = recovery ? daysUntil(subscription?.recovery_ends_at) : daysUntil(subscription?.trial_ends_at);
  const dateLabel = recovery ? fmtDate(subscription?.recovery_ends_at) : fmtDate(subscription?.trial_ends_at);
  const view = state ? describe(state, subscription, days, dateLabel) : null;

  if (loading || !eligible || !view) return null;
  const canDismiss = !view.locked && !onDashboard;
  if (dismissed && canDismiss) return null;

  const tone = TONES[view.tone];
  const Icon = view.icon;
  const used = state === "trialing" && days != null
    ? Math.min(100, Math.max(0, Math.round(((TRIAL_DAYS - days) / TRIAL_DAYS) * 100)))
    : 100;

  return (
    <div
      role="status"
      aria-label="Trial subscription banner"
      data-state={state}
      className={`relative overflow-hidden border-b sm:mx-6 sm:mt-4 sm:rounded-2xl sm:border-2 sm:shadow-md lg:mx-8 ${tone.wrap}`}
    >
      <div className={`h-1 w-full sm:h-1.5 ${tone.bar}`} aria-hidden="true">
        <div className={`h-full transition-all ${tone.fill}`} style={{ width: `${used}%` }} />
      </div>
      <div
        className={`flex items-center justify-between gap-3 px-4 py-1 sm:gap-4 sm:px-6 sm:py-4 ${
          showDetails ? "max-sm:flex-wrap max-sm:py-2" : ""
        }`}
      >
        <div className={`flex min-w-0 items-start gap-3.5 ${showDetails ? "max-sm:basis-full" : ""}`}>
          <div className={`hidden sm:flex h-12 w-12 shrink-0 items-center justify-center rounded-xl ${tone.icon}`}>
            <Icon className="h-6 w-6" />
          </div>
          <div className="min-w-0">
            <p className="flex flex-wrap items-center gap-x-2 gap-y-0.5 text-sm font-bold text-slate-900 sm:gap-2 sm:text-base">
              {/* Short title on phones keeps title + badge on one line. */}
              <span className="sm:hidden">{view.shortTitle}</span>
              <span className="hidden sm:inline">{view.title}</span>
              {view.badge && (
                <span className={`rounded-full px-2.5 py-0.5 text-[11px] font-bold uppercase tracking-wider text-white ${tone.badge}`}>
                  {view.badge}
                </span>
              )}
            </p>
            <p id="trial-banner-details" className={`mt-1 text-sm leading-5 text-slate-700 sm:block ${showDetails ? "block" : "hidden"}`}>
              <CalendarClock className="mr-1 inline h-4 w-4 text-slate-500" />
              {view.detail}
            </p>
            {view.note && (
              <p className={`mt-1 text-xs text-slate-600 sm:block ${showDetails ? "block" : "hidden"}`}>{view.note}</p>
            )}
          </div>
        </div>

        <div className={`flex shrink-0 flex-col items-stretch gap-2 sm:items-end ${showDetails ? "max-sm:ml-auto" : ""}`}>
          <ActionMessage actionMsg={actionMsg} actionError={actionError} busy={busy} />
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={() => handleAction(view.kind)}
              disabled={busy}
              className={`group inline-flex min-h-11 items-center gap-2 rounded-xl px-3 py-2.5 text-sm font-bold text-white shadow-sm transition disabled:cursor-not-allowed disabled:opacity-60 sm:min-h-0 sm:px-5 ${
                view.tone === "red" ? "bg-red-600 hover:bg-red-700" : "bg-blue-600 hover:bg-blue-700"
              }`}
            >
              <ShieldCheck className="hidden h-4 w-4 text-white/80 sm:block" />
              {/* Short visible label on phones; the full one from sm up. */}
              <span className="sm:hidden">{view.shortCta}</span>
              <span className="hidden sm:inline">{view.cta}</span>
              <ArrowRight className="hidden h-3.5 w-3.5 transition-transform group-hover:translate-x-0.5 sm:block" />
            </button>
            {view.kind !== "start" && view.kind !== "plans" && (
              <button
                type="button"
                onClick={() => navigate(SUBSCRIPTION_PAGE)}
                className="hidden rounded-xl border border-slate-300 bg-white px-3 py-2 text-xs font-semibold text-slate-700 transition hover:bg-slate-50 md:inline-flex"
              >
                View plans
              </button>
            )}
            <button
              type="button"
              onClick={() => setShowDetails((v) => !v)}
              aria-expanded={showDetails}
              aria-controls="trial-banner-details"
              aria-label={showDetails ? "Hide trial details" : "Show trial details"}
              className="inline-flex h-11 w-11 items-center justify-center rounded-xl text-slate-600 transition hover:bg-white/60 sm:hidden"
            >
              <ChevronDown className={`h-5 w-5 transition-transform ${showDetails ? "rotate-180" : ""}`} />
            </button>
            {canDismiss && (
              <button
                type="button"
                onClick={handleDismiss}
                aria-label="Dismiss trial banner for this session"
                className="inline-flex h-11 w-11 items-center justify-center rounded-xl border border-slate-300 bg-white text-slate-500 transition hover:bg-slate-50 hover:text-slate-800 sm:h-9 sm:w-9"
              >
                <X className="h-4 w-4" />
              </button>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
