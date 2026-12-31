import { useEffect, useMemo, useRef, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import {
  AlertCircle,
  ArrowRight,
  Check,
  CreditCard,
  Eye,
  EyeOff,
  Gift,
  Loader2,
  Lock,
  Minus,
  ShieldCheck,
} from "lucide-react";
import { apiFetch, setSession } from "../api/client";
import { ROLE_DEFAULT_REDIRECT } from "../config/roles";
import { useAuth } from "../context/AuthContext";
import { getCurrencyInfo } from "../utils/currency";
import {
  REGISTRATION_COUNTRIES,
  getStatesForCountryName,
  getTimezonesForCountryName,
  getDefaultTimezoneForCountry,
} from "../utils/registrationRegions";
import LandingHeader from "../landing/LandingHeader";
import useMediaQuery from "../hooks/useMediaQuery";
import { useUnsavedChangesGuard } from "../components/billing-ui";
import Footer from "../landing/Footer";
import { checkEmail, passwordProblem } from "../utils/credential-rules";
import { phoneInput } from "../utils/phone-rules";
import { DIAL_GROUPS, internationalPhone, isoCode, phoneExample, phoneHint, signupPhoneProblem, splitInternational } from "../utils/signupPhone";
import { postcodeField, postcodeProblem, postcodeWords } from "../utils/postcode";
import { citiesFor } from "../utils/majorCities";
import { looksLikePerson, PERSON_HINT } from "../utils/companyNameHint";
import { INDUSTRIES } from "../modules/organization-admin/orgFormOptions";
import { OptionPicker } from "../components/OptionPicker";
import SuggestInput from "../components/SuggestInput";
import { organizationNameError } from "../utils/text-validation";
import EmailFieldError from "../components/EmailFieldError";
import PasswordStrength from "../components/PasswordStrength";
import {
  FEATURE_META,
  LIMIT_META,
  PLAN_CATALOG,
  PLAN_ORDER,
  pricingModelLabels,
  TRIAL_ITEM_LIMIT,
  TRIAL_LIMITED_KEYS,
} from "../modules/billing-admin/zoikoPlanCatalog";

const TRIAL_DAYS = 14;
const SELF_SERVE_PLANS = ["essentials", "professional", "business"];

const inputCls =
  "w-full rounded-lg border border-slate-300 bg-white px-3 py-2.5 text-sm text-slate-900 placeholder-slate-400 " +
  "outline-none transition focus:border-blue-600 focus:ring-2 focus:ring-blue-100 disabled:bg-slate-50 disabled:text-slate-400";
const labelCls = "mb-1.5 block text-[13px] font-semibold text-slate-700";

// What each plan is for, in the words a buyer needs. Numbers come from the
// plan catalog so this page, the comparison table and the in-app subscription
// page never disagree.
const PLAN_BLURB = {
  essentials: "Core invoicing for a small team getting started.",
  professional: "Automation, collections and security for a growing team.",
  business: "Higher limits and multi-entity control for larger teams.",
};

const PLAN_HIGHLIGHTS = {
  essentials: ["Core invoicing & flat pricing", "1 payment provider, 1 currency", "Email & webhook basics"],
  professional: ["Everything in Essentials", "Recurring billing, proration, usage metering", "Dunning, reconciliation, SSO, API write access"],
  business: ["Everything in Professional", "Stairstep pricing & up to 10 entities", "20 currencies, 24-month audit search"],
};

function priceLabel(planKey) {
  const price = PLAN_CATALOG[planKey].price;
  return price == null ? "Custom" : `$${price}`;
}

function limitValue(planKey, metaKey) {
  const plan = PLAN_CATALOG[planKey];
  const v = metaKey === "users" ? plan.maxUsers : plan.limits[metaKey];
  return v == null ? "Per contract" : v.toLocaleString("en-US");
}

function Cell({ planKey, metaKey }) {
  return <span>{limitValue(planKey, metaKey)}</span>;
}

function Stepper({ n, title, children }) {
  return (
    <section className="rounded-2xl border border-slate-200 bg-white p-6 shadow-sm sm:p-7">
      <div className="mb-5 flex items-center gap-3">
        <span className="grid h-7 w-7 place-items-center rounded-full bg-blue-600 text-sm font-bold text-white">{n}</span>
        <h2 className="text-lg font-bold tracking-tight text-slate-900">{title}</h2>
      </div>
      {children}
    </section>
  );
}

/** What the first-level division is called where it isn't a state or province. */
const STATE_WORDS = { "United Kingdom": "UK region", Australia: "State or territory", India: "State" };

function Field({ id, label, required, hint, error, className, children }) {
  return (
    <div className={className}>
      <label htmlFor={id} className={labelCls}>
        {label}
        {required && <span className="text-red-500"> *</span>}
      </label>
      {children}
      {error && <p id={`${id}-error`} role="alert" className="mt-1 text-xs font-medium text-red-600">{error}</p>}
      {hint && !error && <p id={`${id}-hint`} className="mt-1 text-xs text-slate-600">{hint}</p>}
    </div>
  );
}

// Google sign-in sends an unknown (but Google-verified) identity here in the
// URL fragment. Nothing is created until this form is submitted.
function readGoogleSignup() {
  const frag = new URLSearchParams(window.location.hash.replace(/^#/, ""));
  const ticket = frag.get("google_ticket");
  if (!ticket) return null;
  return { ticket, email: frag.get("email") || "", name: frag.get("name") || "" };
}

export default function RegisterPage() {
  const navigate = useNavigate();
  const { login } = useAuth();
  const [google] = useState(readGoogleSignup);

  useEffect(() => {
    if (google) window.history.replaceState(null, "", window.location.pathname);
  }, [google]);

  const [form, setForm] = useState({
    orgName: "",
    adminName: google?.name || "",
    adminEmail: google?.email || "",
    password: "",
    phone: "",
    phoneCountry: "",
    address: "",
    city: "",
    state: "",
    postcode: "",
    country: "",
    timezone: "",
    industry: "",
    currency: "",
    termsAccepted: false,
  });
  // "trial" = 14-day Essentials trial, nothing to pay up front.
  // "paid"  = skip the trial, pick any self-serve plan and pay now.
  const [startMode, setStartMode] = useState("trial");
  const [paidPlan, setPaidPlan] = useState("professional");
  const [showPassword, setShowPassword] = useState(false);
  const [showCompare, setShowCompare] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [localError, setLocalError] = useState(null);
  // A field shows its problem once it has been left (or on submit), and from then on as it is typed.
  const [left, setLeft] = useState({});
  const leave = (field) => () => setLeft((f) => (f[field] ? f : { ...f, [field]: true }));

  // Below lg the order summary sits under the whole form, so the submit
  // button moves into a bar pinned to the bottom of the screen; an error
  // from the server is scrolled into view, since the user is usually at the
  // bottom of the page when it arrives.
  const belowLg = useMediaQuery("(max-width: 1023.98px)");
  const errorRef = useRef(null);
  useEffect(() => {
    if (localError && belowLg) errorRef.current?.scrollIntoView?.({ behavior: "smooth", block: "center" });
  }, [localError, belowLg]);

  // Nothing is saved until the form is submitted, so leaving with typed
  // details (reload, tab close, an in-app link) asks first.
  const [initialForm] = useState(() => JSON.stringify(form));
  useUnsavedChangesGuard(!submitting && JSON.stringify(form) !== initialForm, "Your account details haven't been submitted. Leave this page and discard them?");

  // Country → default currency intelligence served by the backend's
  // authoritative mapping (GET /api/auth/country-defaults). The backend
  // persists the final Organization.currency; this is only a UX suggestion
  // that the user can override.
  const [countryCurrencyMap, setCountryCurrencyMap] = useState({});
  const [currencyOptions, setCurrencyOptions] = useState([]);
  const [currencyLoading, setCurrencyLoading] = useState(true);

  useEffect(() => {
    let mounted = true;
    apiFetch("/api/auth/country-defaults")
      .then((res) => {
        if (!mounted) return;
        const byCountry = {};
        const seen = {};
        const options = [];
        (res.countries || []).forEach((c) => {
          if (!c.currency) return;
          byCountry[c.name] = c.currency;
          if (!seen[c.currency]) {
            seen[c.currency] = true;
            const info = getCurrencyInfo(c.currency);
            options.push({
              value: c.currency,
              label: `${info?.flag ? `${info.flag} ` : ""}${c.currency}${info?.name ? ` — ${info.name}` : ""}`,
            });
          }
        });
        setCountryCurrencyMap(byCountry);
        setCurrencyOptions(options.sort((a, b) => a.value.localeCompare(b.value)));
      })
      .catch(() => {})
      .finally(() => {
        if (mounted) setCurrencyLoading(false);
      });
    return () => {
      mounted = false;
    };
  }, []);

  const update = (field, value) => setForm((f) => ({ ...f, [field]: value }));

  function handleCountryChange(value) {
    setForm((f) => ({
      ...f,
      country: value,
      state: "",
      phoneCountry: value,
      timezone: getDefaultTimezoneForCountry(value),
      currency: countryCurrencyMap[value] || "",
    }));
  }

  const countryStates = getStatesForCountryName(form.country);
  const countryTimezones = getTimezonesForCountryName(form.country);

  const selectedPlanKey = startMode === "trial" ? "essentials" : paidPlan;
  const selectedPlan = PLAN_CATALOG[selectedPlanKey];

  const ctaLabel = useMemo(() => {
    if (submitting) return startMode === "paid" ? "Creating account…" : "Starting your trial…";
    return startMode === "paid"
      ? `Create account & pay $${selectedPlan.price}`
      : `Start my ${TRIAL_DAYS}-day free trial`;
  }, [submitting, startMode, selectedPlan.price]);

  const iso = isoCode(form.country);
  const emailProblem = google || !form.adminEmail.trim() ? null : checkEmail(form.adminEmail);
  // Why each field can't be sent yet, in the order of the form. Only the format of the email is checked here: whether it is
  // already used is never said (item 316).
  const problems = {
    orgName: form.orgName.trim() ? organizationNameError("Organization name", form.orgName) : "Enter the organization name.",
    adminName: form.adminName.trim() ? "" : "Enter the admin's name.",
    adminEmail: form.adminEmail.trim() ? emailProblem?.message : "Enter an email address.",
    password: form.password ? passwordProblem(form.password) : google ? "" : "Create a password.",
    country: form.country ? "" : "Choose a country.",
    phone: signupPhoneProblem(form.phoneCountry, form.phone),
    address: form.address.trim() ? "" : "Enter the address.",
    postcode: postcodeProblem(form.postcode, iso),
    termsAccepted: form.termsAccepted ? "" : "Accept the Terms & Conditions to continue.",
  };
  // Symbols in the name and spaces in the password are flagged straight away (BUG-38, BUG-19).
  const atOnce = { orgName: Boolean(form.orgName.trim()), password: /\s/.test(form.password) };
  const shown = (field) => (left[field] || atOnce[field] ? problems[field] || "" : "");
  const marks = (field, hinted) => {
    const bad = Boolean(shown(field));
    return { "aria-invalid": bad || undefined, "aria-describedby": bad ? `${field}-error` : hinted ? `${field}-hint` : undefined };
  };
  const cls = (field, extra = "") => `${inputCls} ${extra} ${shown(field) ? "border-red-400" : ""}`;
  const personHint = !shown("orgName") && looksLikePerson(form.orgName, form.adminName) ? PERSON_HINT : "";
  const postcodeText = postcodeWords(iso);
  const tidyPostcode = postcodeField(form.postcode, iso, (v) => update("postcode", v));
  const postcodeProps = { ...tidyPostcode, onBlur: () => { tidyPostcode.onBlur(); leave("postcode")(); } };

  function leavePhone() {
    leave("phone")();
    const found = splitInternational(form.phone, form.phoneCountry);
    if (found?.number) setForm((f) => ({ ...f, phoneCountry: found.country, phone: found.number }));
  }

  async function handleSubmit(e) {
    e.preventDefault();
    setLocalError(null);
    const first = Object.keys(problems).find((k) => problems[k]);
    if (first) {
      setLeft(Object.fromEntries(Object.keys(problems).map((k) => [k, true])));
      document.getElementById(first)?.focus();
      return;
    }
    setSubmitting(true);
    try {
      const res = await apiFetch("/api/auth/register", {
        method: "POST",
        timeout: 60000,
        body: {
          organization: form.orgName,
          name: form.adminName,
          email: form.adminEmail.trim(),
          ...(google ? { google_ticket: google.ticket } : {}),
          ...(form.password ? { password: form.password } : {}),
          phone: internationalPhone(form.phoneCountry, form.phone),
          address: form.address,
          city: form.city,
          state: form.state,
          ...(form.postcode.trim() ? { postal_code: form.postcode.trim() } : {}),
          country: form.country,
          timezone: form.timezone,
          industry: form.industry,
          currency: form.currency || undefined,
          intended_plan: selectedPlanKey,
          start_mode: startMode,
        },
      });

      // Item 316: the same next page for every email; the link in the email creates the account.
      if (!google) {
        navigate("/register/check-email", { state: { email: form.adminEmail.trim() } });
        return;
      }

      // Google signups are logged in as the Google email straight away.
      if (google && res?.access_token && res?.user) {
        setSession(res);
        await login(res.user);
      }

      // Buy-now signups go straight to secure checkout for their first invoice.
      if (startMode === "paid" && res?.payment_token) {
        navigate(`/platform-invoice/${res.payment_token}/checkout`);
        return;
      }
      if (google && res?.access_token) {
        navigate(ROLE_DEFAULT_REDIRECT[res.user.role] || "/login", { replace: true });
        return;
      }
      navigate("/register/success", {
        state: {
          organizationName: form.orgName,
          email: form.adminEmail.trim(),
          startMode,
          planName: selectedPlan.name,
          trialEndsAt: res?.trial_ends_at || null,          // what was really attached (item 279)
        },
      });
    } catch (err) {
      setLocalError(err.message || "Unable to create your account.");
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <div className="flex min-h-screen flex-col bg-slate-50 text-slate-900" style={{ colorScheme: "light" }}>
      {/* Same top bar as LoginPage. */}
      <LandingHeader />

      <main className="flex-1">
        <div className="mx-auto max-w-6xl px-4 py-10 sm:px-6">
          <div className="mx-auto max-w-2xl text-center">
            <h1 className="text-3xl font-extrabold tracking-tight text-slate-900 sm:text-4xl">
              Create your Zoiko Billing account
            </h1>
            <p className="mt-3 text-base text-slate-600">
              Try it free for {TRIAL_DAYS} days on the Essentials plan, or skip the trial and start on the plan you need today.
            </p>
          </div>

          <form id="register-form" noValidate onSubmit={handleSubmit} className="mt-10 grid gap-6 lg:grid-cols-[minmax(0,1fr)_340px]">
            <div className="space-y-6">
              {/* 1 — how to start */}
              <Stepper n={1} title="How would you like to start?">
                <div role="radiogroup" aria-label="How would you like to start?" className="grid gap-4 sm:grid-cols-2">
                  <label
                    className={`relative cursor-pointer rounded-xl border-2 p-5 transition ${
                      startMode === "trial" ? "border-blue-600 bg-blue-50/60" : "border-slate-200 bg-white hover:border-slate-300"
                    }`}
                  >
                    <input
                      type="radio"
                      name="startMode"
                      value="trial"
                      checked={startMode === "trial"}
                      onChange={() => setStartMode("trial")}
                      className="sr-only"
                    />
                    <span className="absolute right-4 top-4 rounded-full bg-emerald-100 px-2 py-0.5 text-[11px] font-semibold text-emerald-700">
                      Recommended
                    </span>
                    <Gift className="h-6 w-6 text-blue-600" />
                    <p className="mt-3 text-base font-bold text-slate-900">{TRIAL_DAYS}-day free trial</p>
                    <p className="mt-1 text-sm text-slate-600">
                      Full Essentials plan, no payment needed to begin. Upgrade or pay whenever you're ready.
                    </p>
                  </label>

                  <label
                    className={`relative cursor-pointer rounded-xl border-2 p-5 transition ${
                      startMode === "paid" ? "border-blue-600 bg-blue-50/60" : "border-slate-200 bg-white hover:border-slate-300"
                    }`}
                  >
                    <input
                      type="radio"
                      name="startMode"
                      value="paid"
                      checked={startMode === "paid"}
                      onChange={() => setStartMode("paid")}
                      className="sr-only"
                    />
                    <CreditCard className="h-6 w-6 text-blue-600" />
                    <p className="mt-3 text-base font-bold text-slate-900">Buy a plan now</p>
                    <p className="mt-1 text-sm text-slate-600">
                      No trial. Choose Essentials, Professional or Business and pay securely with Stripe to start straight away.
                    </p>
                  </label>
                </div>
                <p className="mt-4 text-xs text-slate-500">
                  {startMode === "trial"
                    ? `Your trial runs ${TRIAL_DAYS} days with Essentials features and up to ${TRIAL_ITEM_LIMIT} each of customers, invoices, products, quotes and subscriptions. The full plan limits start when you pay. If it ends unpaid, access pauses and your data is kept for a recovery period so you can still upgrade.`
                    : "Your plan activates as soon as your payment is confirmed. Charged monthly in USD; cancel or change plan any time from Zoiko Subscription."}
                </p>
              </Stepper>

              {/* 2 — plans & limits */}
              <Stepper n={2} title={startMode === "trial" ? "Your trial plan & what's included" : "Choose your plan"}>
                <div className="grid gap-4 md:grid-cols-3">
                  {SELF_SERVE_PLANS.map((key) => {
                    const plan = PLAN_CATALOG[key];
                    const selectable = startMode === "paid";
                    const active = selectedPlanKey === key;
                    const dimmed = startMode === "trial" && key !== "essentials";
                    return (
                      <label
                        key={key}
                        className={`flex flex-col rounded-xl border-2 p-5 transition ${
                          active ? "border-blue-600 bg-blue-50/50 shadow-sm" : "border-slate-200 bg-white"
                        } ${dimmed ? "opacity-70" : ""} ${selectable ? "cursor-pointer hover:border-blue-300" : ""}`}
                      >
                        {selectable && (
                          <input
                            type="radio"
                            name="paidPlan"
                            value={key}
                            checked={paidPlan === key}
                            onChange={() => setPaidPlan(key)}
                            className="sr-only"
                            aria-label={`${plan.name} plan`}
                          />
                        )}
                        <div className="flex items-center justify-between gap-2">
                          <h3 className="text-base font-bold text-slate-900">{plan.name}</h3>
                          {startMode === "trial" && key === "essentials" && (
                            <span className="rounded-full bg-blue-600 px-2 py-0.5 text-[11px] font-semibold text-white">Your trial</span>
                          )}
                          {selectable && active && (
                            <span className="grid h-5 w-5 place-items-center rounded-full bg-blue-600 text-white">
                              <Check className="h-3 w-3" strokeWidth={3} />
                            </span>
                          )}
                        </div>
                        <p className="mt-1 text-xs text-slate-500">{PLAN_BLURB[key]}</p>
                        <p className="mt-4 text-3xl font-extrabold tracking-tight text-slate-900">
                          {priceLabel(key)}
                          <span className="text-sm font-medium text-slate-500"> / month</span>
                        </p>
                        {startMode === "trial" && key === "essentials" ? (
                          <p className="mt-0.5 text-xs font-medium text-emerald-700">Free for {TRIAL_DAYS} days</p>
                        ) : startMode === "trial" ? (
                          <p className="mt-0.5 text-xs text-slate-500">Available when you upgrade</p>
                        ) : null}

                        <dl className="mt-4 space-y-1.5 border-t border-slate-100 pt-4 text-[13px]">
                          {[
                            ["users", "Team members"],
                            ["billing.customer.max", "Customers"],
                            ["billing.invoice.monthly_limit", "Invoices / month"],
                            ["currency.enabled.max", "Currencies"],
                          ].map(([metaKey, label]) => (
                            <div key={metaKey} className="flex items-baseline justify-between gap-2">
                              <dt className="text-slate-500">{label}</dt>
                              <dd className="font-semibold text-slate-900">
                                <Cell planKey={key} metaKey={metaKey} />
                                {startMode === "trial" && key === "essentials" && TRIAL_LIMITED_KEYS.includes(metaKey) && (
                                  <span className="block text-right text-xs font-medium text-amber-700">{TRIAL_ITEM_LIMIT} during trial</span>
                                )}
                              </dd>
                            </div>
                          ))}
                        </dl>

                        <ul className="mt-4 space-y-1.5 border-t border-slate-100 pt-4 text-[13px] text-slate-700">
                          {PLAN_HIGHLIGHTS[key].map((h) => (
                            <li key={h} className="flex items-start gap-2">
                              <Check className="mt-0.5 h-3.5 w-3.5 shrink-0 text-emerald-600" strokeWidth={3} />
                              <span>{h}</span>
                            </li>
                          ))}
                        </ul>
                      </label>
                    );
                  })}
                </div>

                <div className="mt-4 flex flex-col gap-1 rounded-xl border border-slate-200 bg-slate-50 p-4 text-sm text-slate-600 sm:flex-row sm:items-center sm:justify-between">
                  <span>
                    <strong className="text-slate-800">Need Enterprise?</strong> Custom limits, contract pricing and onboarding are arranged with your Zoiko representative — not available through self-serve signup.
                  </span>
                </div>

                <button
                  type="button"
                  onClick={() => setShowCompare((v) => !v)}
                  aria-expanded={showCompare}
                  className="mt-4 text-sm font-semibold text-blue-700 hover:underline"
                >
                  {showCompare ? "Hide full comparison" : "Compare every limit and feature"}
                </button>

                {showCompare && (
                  <div className="mt-4 overflow-x-auto rounded-xl border border-slate-200">
                    <table className="w-full min-w-[640px] border-collapse text-left text-sm">
                      <caption className="sr-only">Plan limits and features</caption>
                      <thead>
                        <tr className="bg-slate-50 text-[11px] font-bold uppercase tracking-wider text-slate-500">
                          <th scope="col" className="px-4 py-3">Limits</th>
                          {PLAN_ORDER.map((k) => (
                            <th key={k} scope="col" className={`px-4 py-3 ${k === selectedPlanKey ? "text-blue-700" : ""}`}>
                              {PLAN_CATALOG[k].name}
                            </th>
                          ))}
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-slate-100">
                        <tr>
                          <th scope="row" className="px-4 py-2.5 font-semibold text-slate-700">Price</th>
                          {PLAN_ORDER.map((k) => (
                            <td key={k} className="px-4 py-2.5 text-slate-800">
                              {PLAN_CATALOG[k].price != null ? `$${PLAN_CATALOG[k].price} / mo` : "Custom"}
                            </td>
                          ))}
                        </tr>
                        {LIMIT_META.map((m) => (
                          <tr key={m.key}>
                            <th scope="row" className="px-4 py-2.5 font-semibold text-slate-700">{m.label}</th>
                            {PLAN_ORDER.map((k) => (
                              <td key={k} className="px-4 py-2.5 text-slate-800">
                                <Cell planKey={k} metaKey={m.key} />
                              </td>
                            ))}
                          </tr>
                        ))}
                        <tr className="bg-slate-50">
                          <th scope="row" colSpan={5} className="px-4 py-2 text-[11px] font-bold uppercase tracking-wider text-slate-500">
                            Features
                          </th>
                        </tr>
                        {FEATURE_META.map((f) => (
                          <tr key={f.key}>
                            <th scope="row" className="px-4 py-2.5 font-semibold text-slate-700">{f.label}</th>
                            {PLAN_ORDER.map((k) => {
                              const on = PLAN_CATALOG[k].features[f.key];
                              return (
                                <td key={k} className="px-4 py-2.5">
                                  {k === "enterprise" ? (
                                    <span className="text-slate-500">Per contract</span>
                                  ) : on ? (
                                    <Check className="h-4 w-4 text-emerald-600" strokeWidth={3} aria-label="Included" />
                                  ) : (
                                    <Minus className="h-4 w-4 text-slate-300" aria-label="Not included" />
                                  )}
                                </td>
                              );
                            })}
                          </tr>
                        ))}
                        <tr>
                          <th scope="row" className="px-4 py-2.5 font-semibold text-slate-700">Pricing models</th>
                          {PLAN_ORDER.map((k) => (
                            <td key={k} className="px-4 py-2.5 text-slate-800">
                              {PLAN_CATALOG[k].pricingModels ? pricingModelLabels(PLAN_CATALOG[k].pricingModels).join(", ") : "Per contract"}
                            </td>
                          ))}
                        </tr>
                      </tbody>
                    </table>
                  </div>
                )}
              </Stepper>

              {/* 3 — account details */}
              <Stepper n={3} title="Your organization & admin account">
                {localError && (
                  <div ref={errorRef} role="alert" className="mb-5 flex items-start gap-2 rounded-lg border border-red-200 bg-red-50 p-3.5 text-sm text-red-800">
                    <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" />
                    <span>{localError}</span>
                  </div>
                )}

                <div className="grid gap-5 sm:grid-cols-2">
                  <Field id="orgName" label="Organization name" required error={shown("orgName")}>
                    <input id="orgName" type="text" required autoComplete="organization" value={form.orgName}
                      onChange={(e) => update("orgName", e.target.value)} onBlur={leave("orgName")} placeholder="Acme Inc."
                      {...marks("orgName", personHint)} className={cls("orgName")} />
                    {personHint && <p id="orgName-hint" role="status" className="mt-1 text-xs font-medium text-amber-800">{personHint}</p>}
                  </Field>
                  <Field id="industry" label="Industry">
                    <SuggestInput id="industry" value={form.industry} options={INDUSTRIES} max={INDUSTRIES.length}
                      onChange={(v) => update("industry", v)} placeholder="Search or type your own" className={inputCls} />
                  </Field>
                  <Field id="adminName" label="Admin name" required error={shown("adminName")}>
                    <input id="adminName" type="text" required autoComplete="name" value={form.adminName}
                      onChange={(e) => update("adminName", e.target.value)} onBlur={leave("adminName")} placeholder="Jane Doe"
                      {...marks("adminName")} className={cls("adminName")} />
                  </Field>
                  <Field id="adminEmail" label="Admin email" required error={emailProblem ? "" : shown("adminEmail")}>
                    <input id="adminEmail" type="email" required autoComplete="email" value={form.adminEmail}
                      readOnly={!!google} title={google ? "Verified by Google" : undefined}
                      onChange={(e) => update("adminEmail", e.target.value)} onBlur={() => { if (form.adminEmail.trim()) leave("adminEmail")(); }}
                      {...marks("adminEmail")} placeholder="admin@company.com" className={cls("adminEmail")} />
                    <EmailFieldError id="adminEmail-error" problem={left.adminEmail ? emailProblem : null} onUse={(v) => update("adminEmail", v)} />
                  </Field>
                  <Field id="password" className="sm:col-span-2" label={google ? "Password (optional)" : "Password"} required={!google}
                    error={shown("password")} hint={google ? "Optional. Leave blank to sign in with Google only." : undefined}>
                    <div className="relative">
                      <input id="password" type={showPassword ? "text" : "password"} required={!google} minLength={8}
                        autoComplete="new-password" value={form.password}
                        onChange={(e) => update("password", e.target.value)} onBlur={leave("password")} placeholder="Create a password"
                        aria-invalid={shown("password") ? true : undefined}
                        aria-describedby={shown("password") ? "password-error password-strength" : "password-strength"}
                        className={cls("password", "pr-11")} />
                      <button type="button" onClick={() => setShowPassword((v) => !v)}
                        aria-label={showPassword ? "Hide password" : "Show password"}
                        className="absolute right-3 top-1/2 -translate-y-1/2 text-slate-500 hover:text-slate-700">
                        {showPassword ? <EyeOff size={17} /> : <Eye size={17} />}
                      </button>
                    </div>
                    <PasswordStrength id="password-strength" password={form.password} />
                  </Field>
                </div>

                {/* The country comes first: it sets the phone code, the states, the postcode, the timezone and the currency. */}
                <div className="mt-6 grid gap-5 border-t border-slate-200 pt-6 sm:grid-cols-2">
                  <Field id="country" label="Country" required error={shown("country")} hint="Sets the phone code, states, timezone and currency.">
                    <select id="country" required value={form.country} {...marks("country", true)}
                      onChange={(e) => handleCountryChange(e.target.value)} onBlur={leave("country")} className={cls("country")}>
                      <option value="">Select country</option>
                      {REGISTRATION_COUNTRIES.map((c) => (
                        <option key={c} value={c}>{c}</option>
                      ))}
                    </select>
                  </Field>
                  <Field id="phone" label="Phone number" required error={shown("phone")} hint={phoneHint(form.phoneCountry)}>
                    <div className="grid grid-cols-[7.5rem_minmax(0,1fr)] gap-2">
                      <OptionPicker aria-label="Dialling code" value={form.phoneCountry} groups={DIAL_GROUPS} placeholder="Code"
                        onChange={(v) => update("phoneCountry", v)} className={inputCls} />
                      <input id="phone" type="tel" required autoComplete="tel" value={form.phone}
                        onChange={phoneInput((e) => update("phone", e.target.value))} onBlur={leavePhone}
                        {...marks("phone", true)} placeholder={phoneExample(form.phoneCountry)} className={cls("phone")} />
                    </div>
                  </Field>
                  <Field id="address" className="sm:col-span-2" label="Address" required error={shown("address")}>
                    <textarea id="address" required rows={2} value={form.address} autoComplete="street-address" {...marks("address")}
                      onChange={(e) => update("address", e.target.value)} onBlur={leave("address")} placeholder="Building, street and area"
                      className={cls("address", "resize-y")} />
                  </Field>
                </div>

                <div className="mt-5 grid gap-5 sm:grid-cols-3">
                  <Field id="state" label={STATE_WORDS[form.country] || "State / Province"}>
                    <select id="state" value={form.state} onChange={(e) => update("state", e.target.value)}
                      disabled={countryStates.length === 0} className={inputCls}>
                      <option value="">{!form.country ? "Select country first" : countryStates.length === 0 ? "Not needed" : "Select"}</option>
                      {countryStates.map((s) => (
                        <option key={s} value={s}>{s}</option>
                      ))}
                    </select>
                  </Field>
                  <Field id="city" label="City">
                    <SuggestInput id="city" value={form.city} options={citiesFor(form.country, form.state)}
                      onChange={(v) => update("city", v)} placeholder="Town or city" maxLength={100} className={inputCls} />
                  </Field>
                  <Field id="postcode" label={postcodeText.label} error={shown("postcode")}>
                    <input id="postcode" type="text" autoComplete="postal-code" maxLength={20} placeholder={postcodeText.example}
                      {...marks("postcode")} {...postcodeProps} className={cls("postcode")} />
                  </Field>
                </div>

                <div className="mt-5 grid gap-5 sm:grid-cols-2">
                  <Field id="timezone" label="Timezone">
                    <select id="timezone" value={form.timezone} onChange={(e) => update("timezone", e.target.value)}
                      disabled={countryTimezones.length === 0} className={inputCls}>
                      {countryTimezones.length === 0 ? (
                        <option value="">Select a country first</option>
                      ) : (
                        countryTimezones.map((tz) => (
                          <option key={tz} value={tz}>{tz}</option>
                        ))
                      )}
                    </select>
                  </Field>
                  <Field id="currency" label="Organization currency" hint="Auto-suggested from your country; you can change it. Plan prices are billed in USD.">
                    <select id="currency" value={form.currency} onChange={(e) => update("currency", e.target.value)}
                      disabled={currencyLoading && currencyOptions.length === 0} className={inputCls}>
                      <option value="">
                        {currencyLoading && currencyOptions.length === 0 ? "Loading currencies…" : "Auto (by country)"}
                      </option>
                      {currencyOptions.map((opt) => (
                        <option key={opt.value} value={opt.value}>{opt.label}</option>
                      ))}
                    </select>
                  </Field>
                </div>

                <div className="mt-6 flex items-start gap-2.5">
                  <input id="termsAccepted" type="checkbox" required checked={form.termsAccepted} {...marks("termsAccepted")}
                    onChange={(e) => update("termsAccepted", e.target.checked)}
                    className="mt-0.5 h-4 w-4 shrink-0 cursor-pointer rounded border-slate-300 accent-blue-600" />
                  <label htmlFor="termsAccepted" className="cursor-pointer text-sm leading-snug text-slate-700">
                    I accept the Terms &amp; Conditions
                  </label>
                </div>
                {shown("termsAccepted") && <p id="termsAccepted-error" role="alert" className="mt-1 text-xs font-medium text-red-600">{shown("termsAccepted")}</p>}
              </Stepper>
            </div>

            {/* Summary */}
            <aside className="lg:sticky lg:top-6 lg:self-start">
              <div className="rounded-2xl border border-slate-200 bg-white p-6 shadow-sm">
                <h2 className="text-sm font-bold uppercase tracking-wider text-slate-500">Your order</h2>

                <div className="mt-4 flex items-start justify-between gap-3">
                  <div>
                    <p className="text-lg font-bold text-slate-900">{selectedPlan.name}</p>
                    <p className="text-xs text-slate-500">
                      {startMode === "trial" ? `${TRIAL_DAYS}-day free trial` : "Billed monthly"}
                    </p>
                  </div>
                  <p className="text-right text-lg font-extrabold text-slate-900">
                    {startMode === "trial" ? "$0" : `$${selectedPlan.price}`}
                    <span className="block text-[11px] font-medium text-slate-500">
                      {startMode === "trial" ? "today" : "due today"}
                    </span>
                  </p>
                </div>

                <ul className="mt-4 space-y-2 border-t border-slate-100 pt-4 text-[13px] text-slate-700">
                  <li className="flex justify-between"><span>Team members</span><strong>{limitValue(selectedPlanKey, "users")}</strong></li>
                  <li className="flex justify-between"><span>Invoices / month</span><strong>{limitValue(selectedPlanKey, "billing.invoice.monthly_limit")}</strong></li>
                  <li className="flex justify-between"><span>Customers</span><strong>{limitValue(selectedPlanKey, "billing.customer.max")}</strong></li>
                </ul>

                {startMode === "trial" && (
                  <p className="mt-4 rounded-lg bg-slate-50 p-3 text-xs text-slate-600">
                    After {TRIAL_DAYS} days Essentials is ${PLAN_CATALOG.essentials.price}/month. You choose when to pay — nothing is charged automatically.
                  </p>
                )}

                {!belowLg && (
                  <button
                    type="submit"
                    disabled={submitting}
                    className="mt-5 flex w-full items-center justify-center gap-2 rounded-xl bg-blue-600 px-4 py-3 text-sm font-bold text-white shadow-sm transition hover:bg-blue-700 focus:outline-none focus:ring-4 focus:ring-blue-100 disabled:cursor-not-allowed disabled:opacity-60"
                  >
                    {submitting ? <Loader2 className="h-4 w-4 animate-spin" /> : null}
                    <span>{ctaLabel}</span>
                    {!submitting && <ArrowRight className="h-4 w-4" />}
                  </button>
                )}

                <p className="mt-4 flex items-center justify-center gap-1.5 text-[11px] text-slate-500">
                  {startMode === "paid" ? <Lock className="h-3.5 w-3.5" /> : <ShieldCheck className="h-3.5 w-3.5" />}
                  {startMode === "paid"
                    ? "Secure payment by Stripe on the next step"
                    : "No payment details needed to start"}
                </p>
              </div>
            </aside>

            {belowLg && (
              <>
                {/* Keeps the end of the page clear of the pinned bar. */}
                <div aria-hidden="true" className="h-20" />
                <div className="fixed inset-x-0 bottom-0 z-40 border-t border-slate-200 bg-white/95 px-4 pt-3 pb-[calc(0.75rem+env(safe-area-inset-bottom))] shadow-[0_-4px_24px_rgba(0,0,0,0.06)] backdrop-blur">
                  <div className="mx-auto flex max-w-6xl items-center gap-3">
                    <div className="min-w-0">
                      <p className="truncate text-sm font-bold text-slate-900">{selectedPlan.name}</p>
                      <p className="text-xs text-slate-500">
                        {startMode === "trial" ? "$0 today" : `$${selectedPlan.price} due today`}
                      </p>
                    </div>
                    <button
                      type="submit"
                      disabled={submitting}
                      className="ml-auto flex min-h-11 items-center justify-center gap-2 rounded-xl bg-blue-600 px-4 py-3 text-sm font-bold text-white shadow-sm transition hover:bg-blue-700 focus:outline-none focus:ring-4 focus:ring-blue-100 disabled:cursor-not-allowed disabled:opacity-60"
                    >
                      {submitting ? <Loader2 className="h-4 w-4 animate-spin" /> : null}
                      <span>{ctaLabel}</span>
                      {!submitting && <ArrowRight className="h-4 w-4" />}
                    </button>
                  </div>
                </div>
              </>
            )}
          </form>
        </div>
      </main>

      <Footer />
    </div>
  );
}
