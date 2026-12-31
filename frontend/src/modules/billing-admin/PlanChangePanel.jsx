import { useCallback, useEffect, useState } from "react";
import {
  AlertCircle,
  AlertTriangle,
  ArrowDownRight,
  ArrowRight,
  ArrowUpRight,
  CalendarClock,
  Check,
  CheckCircle2,
  Loader2,
  ShieldCheck,
  X,
} from "lucide-react";
import { platformSelfServiceApi, invalidateZoikoSubscriptionCache } from "../../service/platformSelfServiceApi";
import { formatOrgMoney } from "./workspace-format";
import { Button, Modal } from "../../components/billing-ui";
import { formatDisplayDate } from "../../utils/billing-helpers";
import { useCurrency } from "../billing/utils/CurrencyContext";
import { PLAN_ORDER, PLAN_CATALOG, PLAN_ACCENTS, POPULAR_PLAN, FEATURE_META, catalogKeyFor } from "./zoikoPlanCatalog";

// The server refuses with this same sentence (contract_features.py).
export const CONTRACT_PLAN_CHANGE_MESSAGE = "Your plan is agreed in a contract. Contact your Zoiko representative to change it.";

const num = (n) => Number(n).toLocaleString("en-US");

// The standard plans, for display when live prices can't be loaded. Never
// purchasable (no plan id / no real price) — the CTA stays disabled.
const CATALOG_CARDS = PLAN_ORDER.filter((k) => k !== "enterprise").map((k) => ({
  id: null,
  plan_code: k,
  plan_name: PLAN_CATALOG[k].name,
  price_amount: String(PLAN_CATALOG[k].price),
  currency: "USD",
  billing_interval: "monthly",
  max_users: PLAN_CATALOG[k].maxUsers,
  fromCatalog: true,
}));
const ENTERPRISE_CARD = { id: null, plan_code: "enterprise", plan_name: "Enterprise", enterprise: true };

function fmtDate(iso) {
  return formatDisplayDate(iso);
}

const money = (amount, currency) => formatOrgMoney(amount, { default_currency: currency || "USD" });
// Zoiko plans are priced and charged in the plan's own currency (USD), not in
// the organization's invoicing currency. "$" alone is ambiguous next to an
// INR/CAD/AUD org, so every amount we ask the org to pay carries its code.
const codeOf = (currency) => (currency || "USD").toUpperCase();
const moneyWithCode = (amount, currency) => {
  const formatted = money(amount, codeOf(currency));
  return formatted === "—" ? formatted : `${formatted} ${codeOf(currency)}`;
};

/**
 * Upgrade / downgrade UI for the org's own Zoiko plan.
 *
 * Upgrade  -> server raises a prorated invoice; we hand the browser to Stripe
 *             Checkout (or the invoice page when Stripe isn't configured). The
 *             plan only changes once that payment clears.
 * Downgrade-> scheduled for the next renewal by default; immediate only when the
 *             server's compatibility checklist has no blockers.
 * Contract -> no buttons: only Zoiko changes a contract customer's plan.
 */
export default function PlanChangePanel({ subscription, pendingChange, onChanged, navigate, trial = false, contract = false, title = null, unavailableNote = null }) {
  const [plans, setPlans] = useState(null); // null = loading/unavailable
  const [plansLoading, setPlansLoading] = useState(true);
  const [selected, setSelected] = useState(null);
  const [preview, setPreview] = useState(null);
  const [previewError, setPreviewError] = useState(null);
  const [previewing, setPreviewing] = useState(false);
  const [immediate, setImmediate] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [actionError, setActionError] = useState(null);
  const [notice, setNotice] = useState(null);
  const [cancelling, setCancelling] = useState(false);

  useEffect(() => {
    let cancelled = false;
    setPlansLoading(true);
    Promise.resolve()
      .then(() => platformSelfServiceApi.getAvailablePlans())
      .then((res) => {
        if (!cancelled) setPlans(Array.isArray(res?.plans) ? res.plans : null);
      })
      .catch(() => {
        if (!cancelled) setPlans(null);
      })
      .finally(() => {
        if (!cancelled) setPlansLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [subscription?.plan_code, pendingChange?.id]);

  // The org's own invoicing currency, only to explain that it doesn't apply here.
  const { baseCurrency: orgCurrencyRaw, loading: orgCurrencyLoading } = useCurrency();
  const orgCurrency = !orgCurrencyLoading && typeof orgCurrencyRaw === "string" ? orgCurrencyRaw.toUpperCase() : "";

  const current = plans?.find((p) => p.is_current) || null;
  const currentPrice = current ? Number(current.price_amount) : subscription?.price_amount != null ? Number(subscription.price_amount) : null;

  const closeModal = useCallback(() => {
    setSelected(null);
    setPreview(null);
    setPreviewError(null);
    setActionError(null);
    setImmediate(false);
  }, []);

  const openPlan = useCallback(async (plan) => {
    setSelected(plan);
    setPreview(null);
    setPreviewError(null);
    setActionError(null);
    setImmediate(false);
    setNotice(null);
    if (trial) {
      // Buying outright from a trial has nothing to preview: it's the plan's
      // first-period price, paid before anything changes.
      setPreview({ direction: "purchase", blockers: [], warnings: [] });
      return;
    }
    setPreviewing(true);
    try {
      setPreview(await platformSelfServiceApi.previewPlanChange(plan.id));
    } catch (err) {
      setPreviewError(err?.message || "Could not preview this plan change.");
    } finally {
      setPreviewing(false);
    }
  }, [trial]);

  const confirm = useCallback(async () => {
    if (!selected || !preview) return;
    setSubmitting(true);
    setActionError(null);
    try {
      const res = trial
        ? await platformSelfServiceApi.convertTrialToPaid({ payment_method: "card", plan_id: selected.id })
        : await platformSelfServiceApi.commitPlanChange({
            targetPlanId: selected.id,
            confirmImmediate: preview.direction === "downgrade" && immediate,
          });
      invalidateZoikoSubscriptionCache();

      if (res?.status === "payment_required") {
        if (res.mode === "checkout" && res.checkout_url) {
          window.location.href = res.checkout_url;
          return;
        }
        if (res.public_token) {
          navigate(`/platform-invoice/${res.public_token}`);
          return;
        }
        setNotice(
          `Invoice ${res.invoice_number || ""} for ${moneyWithCode(res.amount, res.currency)} was created. Complete payment to switch plans.`,
        );
      } else if (res?.status === "applied") {
        setNotice(`You're now on ${selected.plan_name}.`);
      } else if (res?.status === "scheduled") {
        setNotice(`Your plan will change to ${selected.plan_name} on ${fmtDate(res.effective_at)}.`);
      }
      closeModal();
      onChanged?.();
    } catch (err) {
      const blockers = err?.serverDetail?.blockers;
      setActionError(
        blockers?.length
          ? `This change is blocked: ${blockers.map((b) => b.label).join(", ")}.`
          : err?.message || "Could not change your plan. Please try again.",
      );
    } finally {
      setSubmitting(false);
    }
  }, [selected, preview, immediate, trial, navigate, onChanged, closeModal]);

  const cancelPending = useCallback(async () => {
    if (!pendingChange) return;
    setCancelling(true);
    setNotice(null);
    try {
      await platformSelfServiceApi.cancelPlanChange(pendingChange.id);
      invalidateZoikoSubscriptionCache();
      setNotice("Plan change cancelled.");
      onChanged?.();
    } catch (err) {
      setNotice(err?.message || "Could not cancel the plan change.");
    } finally {
      setCancelling(false);
    }
  }, [pendingChange, onChanged]);

  const plansFailed = !plansLoading && !(plans && plans.length > 0);
  const cards = [...(plansFailed ? CATALOG_CARDS : plans || []), ...(plansLoading ? [] : [ENTERPRISE_CARD])];
  // BUG-71: as many columns as there are cards (2 paid plans + Enterprise
  // left a blank fourth column). Full class names so Tailwind keeps them.
  const planGridCols = {
    1: "grid grid-cols-1 gap-4",
    2: "grid grid-cols-1 gap-4 sm:grid-cols-2",
    3: "grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3",
  }[cards.length] || "grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-4";

  const isScheduled = pendingChange?.status === "scheduled";
  const isAwaitingPayment = pendingChange?.status === "pending";
  const direction = preview?.direction;
  const blockers = preview?.blockers || [];
  const warnings = preview?.warnings || [];
  const impact = preview?.price_impact;
  // A scheduled downgrade doesn't lock the picker: choosing another plan
  // replaces it server-side (the subscription is still on its current plan).
  const canChoose =
    trial || subscription?.status === "active" || subscription?.status === "scheduled_change" || isScheduled || isAwaitingPayment;
  const scheduledPlanId = isScheduled ? pendingChange.to_plan_id : null;
  const pricedPlans = (plans && plans.length ? plans : CATALOG_CARDS).filter((p) => p.price_amount != null);
  const planCurrencies = [...new Set(pricedPlans.map((p) => codeOf(p.currency)))];
  const planCurrency = planCurrencies.length === 1 ? planCurrencies[0] : null;
  const orgCurrencyDiffers = Boolean(planCurrency && orgCurrency && orgCurrency !== planCurrency);

  return (
    <section className="bg-white rounded-2xl border border-slate-200/80 shadow-xs p-6 space-y-5" aria-label="Change plan">
      <div className="flex items-center gap-2.5">
        <ArrowUpRight className="w-5 h-5 text-[#1A56DB]" />
        <h3 className="font-bold text-slate-900 text-base">{title || (contract ? "Plans" : trial ? "Choose a Plan & Pay" : "Change Plan")}</h3>
        <span className="ml-auto hidden text-xs font-medium text-slate-500 sm:inline">
          {contract || !canChoose ? "Every Zoiko Billing plan at a glance" : trial ? "Pick a plan — it activates as soon as the payment clears" : "Compare plans and switch any time"}
        </span>
      </div>

      {notice && (
        <div role="status" className="rounded-xl border border-emerald-200 bg-emerald-50 p-3 text-sm text-emerald-800 flex items-center gap-2">
          <CheckCircle2 className="w-4 h-4 shrink-0" />
          <span>{notice}</span>
        </div>
      )}

      {isScheduled && (
        <div className="rounded-xl border border-blue-200 bg-blue-50 p-4 flex flex-col sm:flex-row sm:items-center justify-between gap-3">
          <div className="flex items-start gap-3 text-sm text-blue-900">
            <CalendarClock className="w-5 h-5 shrink-0 text-[#1A56DB]" />
            <div>
              <p className="font-semibold">Downgrade scheduled</p>
              <p className="text-xs text-blue-700 mt-0.5">
                You'll move to <strong>{pendingChange.to_plan_name}</strong> on {fmtDate(pendingChange.effective_at)}. You keep your current plan until then{contract ? "." : " — or pick a different plan below to change it."}
              </p>
            </div>
          </div>
          <button
            onClick={cancelPending}
            disabled={cancelling}
            className="shrink-0 px-3.5 py-2 text-xs font-semibold text-blue-800 bg-white border border-blue-200 rounded-xl hover:bg-blue-100/50 disabled:opacity-50 cursor-pointer"
          >
            {cancelling ? "Cancelling…" : "Keep my current plan"}
          </button>
        </div>
      )}

      {isAwaitingPayment && (
        <div className="rounded-xl border border-amber-200 bg-amber-50 p-4 flex flex-col sm:flex-row sm:items-center justify-between gap-3">
          <div className="flex items-start gap-3 text-sm text-amber-900">
            <AlertCircle className="w-5 h-5 shrink-0 text-amber-600" />
            <div>
              <p className="font-semibold">Upgrade to {pendingChange.to_plan_name} awaiting payment</p>
              <p className="text-xs text-amber-800 mt-0.5">
                Pay {moneyWithCode(pendingChange.amount_due, pendingChange.currency)} to switch plans. Nothing changes until the payment clears.
              </p>
            </div>
          </div>
          <div className="flex items-center gap-2 shrink-0">
            {pendingChange.invoice_public_token && (
              <button
                onClick={() => navigate(`/platform-invoice/${pendingChange.invoice_public_token}/checkout`)}
                className="px-3.5 py-2 text-xs font-semibold text-white bg-[#1A56DB] hover:bg-[#1546B0] rounded-xl cursor-pointer"
              >
                Complete payment
              </button>
            )}
            <button
              onClick={cancelPending}
              disabled={cancelling}
              className="px-3.5 py-2 text-xs font-semibold text-amber-800 bg-white border border-amber-200 rounded-xl hover:bg-amber-100/50 disabled:opacity-50 cursor-pointer"
            >
              {cancelling ? "Cancelling…" : "Cancel upgrade"}
            </button>
          </div>
        </div>
      )}

      {plansLoading && (
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-4" aria-hidden="true">
          {[0, 1, 2, 3].map((i) => <div key={i} className="h-80 animate-pulse rounded-2xl bg-slate-100" />)}
        </div>
      )}

      {!plansLoading && cards.length > 0 && (
        <>
          {contract && (
            <p role="note" className="rounded-xl border border-slate-200 bg-slate-50 px-3 py-2.5 text-sm font-medium text-slate-700">
              {CONTRACT_PLAN_CHANGE_MESSAGE}
            </p>
          )}
          {!contract && !canChoose && (
            <p role="note" className="flex items-start gap-2 rounded-xl border border-slate-200 bg-slate-50 px-3 py-2.5 text-xs font-medium text-slate-600">
              <AlertCircle className="mt-0.5 h-3.5 w-3.5 shrink-0 text-slate-500" />
              {unavailableNote || "Plan changes are available while your subscription is active."}
            </p>
          )}
          {plansFailed && (
            <p role="status" className="rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-xs font-medium text-amber-800">
              Live prices couldn't be loaded, so these are the standard plans. Refresh the page to choose one.
            </p>
          )}
          {planCurrency && (
            <p
              role="note"
              data-testid="plan-currency-note"
              className="flex items-start gap-2 rounded-xl border border-blue-100 bg-blue-50/60 px-3 py-2.5 text-xs font-medium text-slate-600"
            >
              <AlertCircle className="mt-0.5 h-3.5 w-3.5 shrink-0 text-[#1A56DB]" />
              <span>
                These are Zoiko's prices to you, charged in <strong>{planCurrency}</strong>.
                {orgCurrencyDiffers &&
                  ` They do not change the currency your customers pay in (${orgCurrency}). Your bank may convert the amount.`}
              </span>
            </p>
          )}
          <div className={planGridCols} data-testid="plan-cards-grid">
            {cards.map((plan) => {
              const key = catalogKeyFor(plan.plan_code);
              const cat = key ? PLAN_CATALOG[key] : null;
              const accent = PLAN_ACCENTS[key] || PLAN_ACCENTS.essentials;
              const isEnterprise = plan.enterprise;
              const purchasable = !isEnterprise && !plan.fromCatalog;
              const price = Number(plan.price_amount);
              const isUpgrade = currentPrice != null && price > currentPrice;
              const isCurrent = contract ? isEnterprise : plan.is_current && !trial;
              const isScheduledTarget = scheduledPlanId != null && plan.id === scheduledPlanId;
              const popular = key === POPULAR_PLAN && !isCurrent && !contract;
              const users = plan.max_users ?? cat?.maxUsers;
              const limits = [
                users != null && `${num(users)} team members`,
                cat?.limits?.["billing.customer.max"] != null && `${num(cat.limits["billing.customer.max"])} customers`,
                cat?.limits?.["billing.invoice.monthly_limit"] != null && `${num(cat.limits["billing.invoice.monthly_limit"])} invoices / month`,
                cat?.limits?.["currency.enabled.max"] != null && `${num(cat.limits["currency.enabled.max"])} ${cat.limits["currency.enabled.max"] === 1 ? "currency" : "currencies"}`,
              ].filter(Boolean);
              return (
                <div
                  key={plan.id ?? plan.plan_code}
                  data-testid={`plan-card-${key || plan.plan_code}`}
                  className={`relative flex flex-col overflow-hidden rounded-2xl border bg-white transition hover:-translate-y-0.5 hover:shadow-lg ${
                    isCurrent ? "ring-2 ring-offset-2" : ""
                  }`}
                  style={{ borderColor: isCurrent || popular ? accent.from : "#E2E8F0", "--tw-ring-color": accent.from }}
                >
                  <div className="h-1.5" style={{ background: `linear-gradient(90deg, ${accent.from}, ${accent.to})` }} />
                  {popular && (
                    <span className="absolute right-3 top-4 rounded-full px-2 py-0.5 text-[10px] font-bold uppercase tracking-wider text-white" style={{ background: accent.from }}>
                      Most popular
                    </span>
                  )}
                  <div className="plan-card-body flex flex-1 flex-col gap-4 p-5" style={{ background: `linear-gradient(180deg, ${accent.soft} 0%, #fff 38%)` }}>
                    <div>
                      <div className="flex items-center gap-2">
                        <h4 className="text-base font-bold text-slate-900">{plan.plan_name}</h4>
                        {isCurrent && (
                          <span className="text-[10px] font-semibold bg-blue-50 text-[#1A56DB] border border-blue-100 rounded-full px-1.5 py-0.5">
                            Current plan
                          </span>
                        )}
                        {isScheduledTarget && (
                          <span className="text-[10px] font-semibold bg-amber-50 text-amber-700 border border-amber-100 rounded-full px-1.5 py-0.5">
                            Scheduled
                          </span>
                        )}
                      </div>
                      {(plan.description || cat?.tagline) && (
                        <p className="mt-1 text-xs text-slate-500">{plan.description || cat.tagline}</p>
                      )}
                    </div>

                    <p className="text-3xl font-extrabold tracking-tight text-slate-900">
                      {isEnterprise ? "Custom" : money(plan.price_amount, plan.currency)}
                      {!isEnterprise && (
                        <span className="text-xs font-medium text-slate-500">
                          {" "}
                          {codeOf(plan.currency)} / {plan.billing_interval === "annual" ? "year" : "month"}
                        </span>
                      )}
                    </p>

                    {limits.length > 0 && (
                      <ul className="space-y-1.5 text-xs text-slate-700">
                        {limits.map((l) => (
                          <li key={l} className="flex items-center gap-2">
                            <span className="h-1.5 w-1.5 rounded-full" style={{ background: accent.from }} />
                            {l}
                          </li>
                        ))}
                      </ul>
                    )}
                    {isEnterprise && (
                      <p className="text-xs text-slate-600">Price, limits and support are agreed in a contract.</p>
                    )}

                    {cat && Object.keys(cat.features).length > 0 && (
                      <ul className="space-y-1.5 border-t border-slate-100 pt-3 text-xs">
                        {FEATURE_META.filter((f) => f.key in cat.features).map((f) => (
                          <li key={f.key} className={`flex items-center gap-2 ${cat.features[f.key] ? "text-slate-700" : "text-slate-500"}`}>
                            {cat.features[f.key]
                              ? <Check className="h-3.5 w-3.5 shrink-0 text-emerald-600" />
                              : <X className="h-3.5 w-3.5 shrink-0 text-slate-300" />}
                            {f.label}
                          </li>
                        ))}
                      </ul>
                    )}

                    <div className="mt-auto pt-1">
                      {isEnterprise || contract ? (
                        <p className="rounded-xl border border-dashed border-slate-300 bg-white px-3.5 py-2.5 text-center text-xs font-semibold text-slate-700">
                          Contact your Zoiko representative
                        </p>
                      ) : (
                        <button
                          disabled={!purchasable || isCurrent || isScheduledTarget || !canChoose}
                          onClick={() => openPlan(plan)}
                          aria-label={
                            !canChoose && !isCurrent
                              ? `Choose ${plan.plan_name} (not available right now)`
                              : trial
                              ? `Pay for ${plan.plan_name}`
                              : isScheduledTarget
                              ? `${plan.plan_name} is already scheduled`
                              : `${isUpgrade ? "Upgrade" : "Downgrade"} to ${plan.plan_name}`
                          }
                          className={`inline-flex w-full items-center justify-center gap-1.5 rounded-xl px-3.5 py-2.5 text-xs font-semibold transition disabled:cursor-not-allowed disabled:opacity-40 cursor-pointer ${
                            isUpgrade || trial ? "text-white shadow-sm hover:brightness-110" : "text-slate-700 bg-white border border-slate-200 hover:bg-slate-50"
                          }`}
                          style={isUpgrade || trial ? { background: `linear-gradient(135deg, ${accent.from}, ${accent.to})` } : undefined}
                        >
                          {isCurrent ? (
                            <>
                              <Check className="w-3.5 h-3.5" /> Current plan
                            </>
                          ) : !canChoose ? (
                            <>Choose {plan.plan_name}</>
                          ) : isScheduledTarget ? (
                            <>
                              <CalendarClock className="w-3.5 h-3.5" /> Scheduled for {fmtDate(pendingChange.effective_at)}
                            </>
                          ) : trial ? (
                            <>
                              <ShieldCheck className="w-3.5 h-3.5" /> Pay &amp; activate
                            </>
                          ) : isUpgrade ? (
                            <>
                              <ArrowUpRight className="w-3.5 h-3.5" /> Upgrade &amp; pay
                            </>
                          ) : (
                            <>
                              <ArrowDownRight className="w-3.5 h-3.5" /> Downgrade
                            </>
                          )}
                        </button>
                      )}
                    </div>
                  </div>
                </div>
              );
            })}
          </div>
          {!contract && (
            <p className="text-[11px] text-slate-500">
              Payments are processed securely by Stripe. Your plan switches the moment the payment clears.
            </p>
          )}
        </>
      )}

      {/* Esc, close and "Not now" can't dismiss the dialog while a payment is being submitted. */}
      {selected && (
        <Modal
          open
          onClose={() => { if (!submitting) closeModal(); }}
          closeOnBackdrop={false}
          ariaLabel={`Change to ${selected.plan_name}`}
          title={`${direction === "purchase" ? "Activate" : direction === "downgrade" ? "Downgrade to" : "Upgrade to"} ${selected.plan_name}`}
          size="md"
          footer={
            <>
              <Button variant="secondary" onClick={closeModal} disabled={submitting}>Not now</Button>
              <button
                onClick={confirm}
                disabled={!preview || submitting}
                className="inline-flex items-center justify-center gap-2 whitespace-nowrap px-5 py-2 text-sm font-semibold text-white bg-gradient-to-r from-[#1A56DB] to-[#0F52BA] rounded-xl max-sm:px-4 disabled:opacity-50 disabled:cursor-not-allowed cursor-pointer"
              >
                {submitting ? (
                  <Loader2 className="w-4 h-4 animate-spin" />
                ) : (
                  <ShieldCheck className="w-4 h-4" />
                )}
                <span>
                  {direction === "purchase"
                    ? "Pay & activate"
                    : direction === "upgrade"
                    ? Number(impact?.estimated_period_delta) > 0
                      ? "Pay & upgrade"
                      : "Upgrade now"
                    : immediate
                      ? "Downgrade now"
                      : "Schedule downgrade"}
                </span>
                {!submitting && <ArrowRight className="w-4 h-4" />}
              </button>
            </>
          }
        >
          <div className="space-y-4">

          {previewing && (
            <p className="text-sm text-slate-500 flex items-center gap-2">
              <Loader2 className="w-4 h-4 animate-spin" /> Checking your plan change…
            </p>
          )}
          {previewError && (
            <p role="alert" className="text-sm text-red-700 bg-red-50 border border-red-200 rounded-xl p-3">
              {previewError}
            </p>
          )}

          {preview && (
            <>
              {direction === "purchase" ? (
                <div className="rounded-xl bg-blue-50 border border-blue-100 p-4 text-sm text-blue-900 space-y-1">
                  <p className="font-semibold">
                    Pay {moneyWithCode(selected.price_amount, selected.currency)} today
                  </p>
                  <p className="text-xs text-blue-700">
                    That's the first {selected.billing_interval === "annual" ? "year" : "month"} of {selected.plan_name}. {subscription?.status === "trialing"
                      ? "Your free trial keeps running until the payment clears, then "
                      : "As soon as the payment clears, "}{selected.plan_name} starts straight away with its full limits and renews at {moneyWithCode(selected.price_amount, selected.currency)}.
                  </p>
                </div>
              ) : null}
              {direction !== "purchase" && (
              <dl className="grid grid-cols-2 gap-3 text-sm">
                <div>
                  <dt className="text-[11px] font-semibold uppercase tracking-wider text-slate-500">Current</dt>
                  <dd className="font-semibold text-slate-800">{moneyWithCode(impact?.current_price, impact?.currency)}</dd>
                </div>
                <div>
                  <dt className="text-[11px] font-semibold uppercase tracking-wider text-slate-500">New</dt>
                  <dd className="font-semibold text-slate-800">{moneyWithCode(impact?.target_price, impact?.currency)}</dd>
                </div>
              </dl>
              )}

              {direction === "purchase" ? null : direction === "upgrade" ? (
                <div className="rounded-xl bg-blue-50 border border-blue-100 p-4 text-sm text-blue-900 space-y-1">
                  {impact?.estimated_period_delta != null && Number(impact.estimated_period_delta) > 0 ? (
                    <>
                      <p className="font-semibold">
                        Pay {moneyWithCode(Number(impact.estimated_period_delta).toFixed(2), impact?.currency)} today
                      </p>
                      <p className="text-xs text-blue-700">
                        That's the price difference for the remaining {impact.days_remaining_in_period} day
                        {impact.days_remaining_in_period === 1 ? "" : "s"} of this billing period. Your new plan starts as soon as the payment clears, and renews at {moneyWithCode(impact?.target_price, impact?.currency)}.
                      </p>
                    </>
                  ) : (
                    <p className="font-semibold">No charge today — your new plan starts immediately.</p>
                  )}
                </div>
              ) : (
                <div className="space-y-2">
                  <label className="flex items-start gap-2.5 rounded-xl border border-slate-200 p-3 cursor-pointer text-sm">
                    <input type="radio" name="when" checked={!immediate} onChange={() => setImmediate(false)} className="mt-1" />
                    <span>
                      <span className="font-semibold text-slate-800">At your next renewal (recommended)</span>
                      <span className="block text-xs text-slate-500">
                        Keep everything you have until {fmtDate(preview?.renewal_at || subscription?.current_period_end)}, then move to {selected.plan_name}. No refund or charge.
                      </span>
                    </span>
                  </label>
                  <label className={`flex items-start gap-2.5 rounded-xl border p-3 text-sm ${blockers.length ? "border-slate-100 bg-slate-50 opacity-60" : "border-slate-200 cursor-pointer"}`}>
                    <input
                      type="radio"
                      name="when"
                      checked={immediate}
                      disabled={blockers.length > 0}
                      onChange={() => setImmediate(true)}
                      className="mt-1"
                    />
                    <span>
                      <span className="font-semibold text-slate-800">Right now</span>
                      <span className="block text-xs text-slate-500">
                        Limits drop immediately. The price you've already paid this period isn't refunded.
                      </span>
                    </span>
                  </label>
                </div>
              )}

              {isScheduled && direction !== "purchase" && (
                <p className="rounded-xl border border-blue-100 bg-blue-50 p-3 text-xs text-blue-800">
                  This replaces your scheduled move to <strong>{pendingChange.to_plan_name}</strong>.
                </p>
              )}

              {blockers.length > 0 && (
                <div className="rounded-xl border border-red-200 bg-red-50 p-3 text-xs text-red-800 space-y-1">
                  <p className="font-semibold flex items-center gap-1.5">
                    <AlertTriangle className="w-4 h-4" /> Resolve these before switching right now:
                  </p>
                  <ul className="list-disc pl-5 space-y-0.5">
                    {blockers.map((b) => (
                      <li key={b.check_id}>
                        {b.label}: {b.detail}
                      </li>
                    ))}
                  </ul>
                </div>
              )}
              {warnings.length > 0 && (
                <ul className="rounded-xl border border-amber-200 bg-amber-50 p-3 text-xs text-amber-900 list-disc pl-7 space-y-0.5">
                  {warnings.map((w) => (
                    <li key={w.check_id}>
                      {w.label}: {w.detail}
                    </li>
                  ))}
                </ul>
              )}
            </>
          )}

          {actionError && (
            <p role="alert" className="text-sm text-red-700 bg-red-50 border border-red-200 rounded-xl p-3">
              {actionError}
            </p>
          )}

          </div>
        </Modal>
      )}
    </section>
  );
}
