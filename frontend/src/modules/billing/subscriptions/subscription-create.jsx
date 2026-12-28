import DateInput from "../../../components/DateInput";
import { useState, useEffect, useCallback } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";
import { ArrowLeft, Search, CheckCircle, AlertCircle, FileText, User, Package, Eye,
  Calendar, Loader2, PackageOpen } from "lucide-react"
import { subscriptionApi, contractApi, customerApi } from "../../../service/billingService";
import { loadGlobalBillingConfig } from "../../../service/billingConfigCache";
import { formatDisplayCurrency, formatDisplayDate, extractArray } from "../../../utils/billing-helpers";
import { useCurrency } from "../utils/CurrencyContext";
import { useTerminology } from "../utils/TerminologyContext";
import { PageHeader, Button, Stepper, FormPageBar, StickyFooter, RequiredNote, FORM_SECTION_DENSE, useUnsavedChangesGuard } from "../../../components/billing-ui";
import { useConfirmationDialog } from "../../../components/billing-shared";
import { amountInputProps, amountDecimalsError } from "../../../utils/currency";

const WIZARD_STEPS = [
  { id: 1, label: "Source / Customer", icon: User, description: "Select customer or contract" },
  { id: 2, label: "Billing Schedule", icon: Calendar, description: "Billing period & term" },
  { id: 3, label: "Plan & Pricing", icon: Package, description: "Subscription plan details" },
  { id: 4, label: "Review & Create", icon: Eye, description: "Verify all details" },
];

export default function CreateSubscriptionWizardPage({ onClose, onCreated }) {
  const navigate = useNavigate();
  const { singular } = useTerminology();
  const [searchParams] = useSearchParams();

  const [step, setStep] = useState(1);
  const [creationMode, setCreationMode] = useState("");
  const { baseCurrency: orgCurrency } = useCurrency();
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState(null);
  const [orgConfig, setOrgConfig] = useState(null);

  const [wizardData, setWizardData] = useState({
    contract_id: "", contract_number: "", contract_name: "", contract_value: 0,
    contract_currency: "", contract_billing_period: "monthly", contract_billing_day: 1,
    contract_start_date: "", contract_end_date: "", contract_auto_renew: false, contract_renewal_term: "",
    customer_id: "", customer_name: "", customer_email: "", customer_currency: "",
    plan_id: "", plan_name: "", plan_billing_period: "monthly", plan_unit_price: 0,
    quantity: 1, unit_price: 0, setup_fee: 0, discount_percentage: 0, tax_percentage: 0,
    subscription_number: "", start_date: new Date().toISOString().split("T")[0],
    current_term_end: "", trial_end_date: "",
    notes: "",
  });

  const [contractSearch, setContractSearch] = useState("");
  const [contractResults, setContractResults] = useState([]);
  const [contractSearching, setContractSearching] = useState(false);

  const [customerSearch, setCustomerSearch] = useState("");
  const [customerResults, setCustomerResults] = useState([]);
  const [customerSearching, setCustomerSearching] = useState(false);

  const [planSearch, setPlanSearch] = useState("");
  const [allPlans, setAllPlans] = useState([]);
  const [plansLoaded, setPlansLoaded] = useState(false);
  const [planLoading, setPlanLoading] = useState(false);
  const [planError, setPlanError] = useState(null);

  useEffect(() => {
    // The number is assigned by the server from Subscription Settings
    // (prefix + format) when left blank; the form no longer invents a
    // timestamp number that ignored those settings.
    loadGlobalBillingConfig().then((config) => setOrgConfig(config)).catch(() => {});
  }, []);

  const contractIdParam = searchParams.get("contract_id");
  const customerIdParam = searchParams.get("customer_id");

  useEffect(() => {
    if (contractIdParam) {
      setCreationMode("contract");
      contractApi.get(contractIdParam).then((c) => {
        if (c.status !== "active") {
          setError("Only active contracts can be used for subscription creation");
          return;
        }
        selectContract(c);
      }).catch(() => {
        setError("Could not load the specified contract. It may not exist or you may lack access.");
      });
    } else if (customerIdParam) {
      setCreationMode("direct");
      customerApi.get(customerIdParam).then((cust) => {
        setWizardData((p) => ({
          ...p,
          customer_id: cust.id,
          customer_name: cust.display_name || cust.company_name || cust.name || `${singular} #${cust.id}`,
          customer_email: cust.email || "",
          customer_currency: cust.currency || "",
        }));
      }).catch(() => {
        setError("Could not load the specified customer. It may not exist or you may lack access.");
      });
    }
  }, [contractIdParam, customerIdParam]);

  const handleBack = () => {
    if (onClose) onClose();
    else navigate("/billing/subscriptions");
  };

  const searchContracts = useCallback(async (term) => {
    if (!term.trim()) { setContractResults([]); return; }
    setContractSearching(true);
    try {
      const data = await contractApi.list({ search_term: term, status: "active", per_page: 10 });
      setContractResults(extractArray(data));
    } catch { setContractResults([]); }
    finally { setContractSearching(false); }
  }, []);

  useEffect(() => {
    if (step !== 1 || creationMode !== "contract") return;
    const timer = setTimeout(() => searchContracts(contractSearch), 300);
    return () => clearTimeout(timer);
  }, [contractSearch, step, creationMode, searchContracts]);

  useEffect(() => {
    if (step !== 1 || creationMode !== "direct") return;
    const timer = setTimeout(async () => {
      if (!customerSearch.trim()) { setCustomerResults([]); return; }
      setCustomerSearching(true);
      try {
        const data = await customerApi.list({ search_term: customerSearch, per_page: 10 });
        setCustomerResults(extractArray(data));
      } catch { setCustomerResults([]); }
      finally { setCustomerSearching(false); }
    }, 300);
    return () => clearTimeout(timer);
  }, [customerSearch, step, creationMode]);

  const selectContract = async (c) => {
    setWizardData((p) => ({
      ...p,
      contract_id: c.id, contract_number: c.contract_number, contract_name: c.contract_name,
      contract_value: parseFloat(c.value || 0), contract_currency: c.currency || orgCurrency,
      contract_billing_period: c.billing_period || "monthly", contract_billing_day: c.billing_day || 1,
      contract_start_date: c.start_date, contract_end_date: c.end_date || "",
      contract_auto_renew: c.auto_renew, contract_renewal_term: c.renewal_term_days || "",
      customer_id: c.customer_id,
    }));
    setContractResults([]); setContractSearch("");
    const cust = await customerApi.get(c.customer_id).catch(() => null);
    if (cust) {
      setWizardData((p) => ({
        ...p,
        customer_name: cust.display_name || cust.company_name || cust.name || `Customer #${cust.id}`,
        customer_email: cust.email || "", customer_currency: cust.currency || orgCurrency,
      }));
    }
  };

  // Subscription plans are an org-level catalog, not customer-specific, so the
  // full active list is loaded once (the backend's default list_plans() call
  // already scopes to active_only=True) and re-used for every visit to this
  // step within the wizard's lifetime -- selecting a plan then just filters
  // that same in-memory list, matching the small-catalog "prefer local
  // filtering" guidance rather than firing a server request per keystroke.
  const loadPlans = useCallback(async () => {
    setPlanLoading(true);
    setPlanError(null);
    try {
      const data = await subscriptionApi.listPlans({ per_page: 100 });
      setAllPlans(extractArray(data));
      setPlansLoaded(true);
    } catch (err) {
      setPlanError(err?.detail || err?.message || "Failed to load subscription plans.");
    } finally {
      setPlanLoading(false);
    }
  }, []);

  useEffect(() => {
    if (step !== 3 || plansLoaded || planLoading) return;
    loadPlans();
  }, [step, plansLoaded, planLoading, loadPlans]);

  const planResults = planSearch.trim()
    ? allPlans.filter((p) => {
        const term = planSearch.trim().toLowerCase();
        return (
          p.plan_name?.toLowerCase().includes(term) ||
          p.plan_code?.toLowerCase().includes(term) ||
          p.category?.toLowerCase().includes(term)
        );
      })
    : allPlans;

  const selectPlan = (plan) => {
    if (plan.is_active === false) return; // defensive: an inactive plan can never be used to create a subscription
    setWizardData((p) => ({
      ...p,
      plan_id: plan.id, plan_name: plan.plan_name, plan_billing_period: plan.billing_period,
      plan_unit_price: parseFloat(plan.unit_price || plan.flat_fee || 0),
      unit_price: parseFloat(plan.unit_price || plan.flat_fee || 0),
      currency: plan.currency || orgCurrency,
    }));
    setPlanSearch("");
  };

  const computeCurrentTermEnd = (start, period) => {
    const d = new Date(start);
    if (period === "monthly") d.setMonth(d.getMonth() + 1);
    else if (period === "quarterly") d.setMonth(d.getMonth() + 3);
    else if (period === "semi_annual") d.setMonth(d.getMonth() + 6);
    else if (period === "annual") d.setFullYear(d.getFullYear() + 1);
    return d.toISOString().split("T")[0];
  };

  const validateStep = (s) => {
    if (s === 1) {
      if (!creationMode) return "Please select a creation method";
      if (creationMode === "contract" && !wizardData.contract_id) return "Please select a contract";
      if (creationMode === "direct" && !wizardData.customer_id) return "Please select a customer";
    }
    if (s === 3 && !wizardData.plan_id) return "Please select a subscription plan";
    if (s === 3) return amountDecimalsError(String(wizardData.setup_fee ?? ""), wizardData.customer_currency || orgCurrency, "Setup fee");
    return null;
  };

  // Warn at the plan step instead of after the whole form. The server makes
  // the same check (and the final decision) when the subscription is created.
  const findDuplicate = async () => {
    try {
      const data = await subscriptionApi.list({ customer_id: wizardData.customer_id, plan_id: wizardData.plan_id, per_page: 100 });
      return extractArray(data).find((s) =>
        ["active", "paused", "past_due"].includes(s.status)
        && Number(s.plan_id) === Number(wizardData.plan_id)
        && !(wizardData.contract_id && s.contract_id && Number(s.contract_id) !== Number(wizardData.contract_id))
        && !(s.cancel_at_period_end && wizardData.start_date >= s.current_term_end));
    } catch { return null; }
  };

  const handleNext = async () => {
    const err = validateStep(step);
    if (err) { setError(err); return; }
    setError(null);
    if (step === 3) {
      setLoading(true);
      const existing = await findDuplicate();
      setLoading(false);
      if (existing) {
        setError(`${wizardData.customer_name || singular} already has a subscription to the ${wizardData.plan_name} plan `
          + `(${existing.subscription_number}, ${existing.status.replace("_", " ")}). Choose another plan, or change or cancel that subscription first.`);
        return;
      }
    }
    setStep((s) => Math.min(4, s + 1));
  };

  const handlePrev = () => {
    setError(null);
    setStep((s) => Math.max(1, s - 1));
  };

  const handleCreate = async () => {
    if (creationMode === "contract" && (!wizardData.contract_id || !wizardData.plan_id || !wizardData.start_date)) return;
    if (creationMode === "direct" && (!wizardData.customer_id || !wizardData.plan_id || !wizardData.start_date)) return;
    setLoading(true); setError(null);
    try {
      const payload = {
        customer_id: Number(wizardData.customer_id),
        plan_id: Number(wizardData.plan_id),
        subscription_number: wizardData.subscription_number?.trim() || undefined,
        quantity: parseInt(wizardData.quantity || 1),
        unit_price: parseFloat(wizardData.unit_price || 0),
        setup_fee: parseFloat(wizardData.setup_fee || 0),
        discount_percentage: parseFloat(wizardData.discount_percentage || 0),
        tax_percentage: parseFloat(wizardData.tax_percentage || 0),
        start_date: wizardData.start_date,
        current_term_start: wizardData.start_date,
        current_term_end: wizardData.current_term_end || computeCurrentTermEnd(wizardData.start_date, wizardData.plan_billing_period),
        trial_end_date: wizardData.trial_end_date || undefined,
        notes: wizardData.notes || undefined,
      };
      if (creationMode === "contract" && wizardData.contract_id) {
        payload.contract_id = Number(wizardData.contract_id);
      }
      const resp = await subscriptionApi.create(payload);
      onCreated?.(resp);
      navigate(`/billing/subscriptions/${resp.id}`);
    } catch (err) {
      setError(err?.detail || err?.message || "Failed to create subscription");
    } finally { setLoading(false); }
  };

  const displayCurrency = wizardData.customer_currency || wizardData.contract_currency || orgCurrency;

  // No autosave here, so leaving with entered data asks first. A contract or
  // customer pre-selected from the link (?contract_id= / ?customer_id=) and
  // the generated subscription number don't count as the user's input.
  const prefilled = Boolean(contractIdParam || customerIdParam);
  const dirty = step > 1 || Boolean(wizardData.plan_id || wizardData.notes) ||
    (!prefilled && Boolean(wizardData.contract_id || wizardData.customer_id));
  useUnsavedChangesGuard(dirty, "You have an unsaved subscription. Leave this page and discard it?");
  const { confirm, ConfirmationDialog } = useConfirmationDialog();
  const requestLeave = async () => {
    if (loading) return;
    if (dirty) {
      const discard = await confirm({
        title: "Discard this subscription?",
        message: "The subscription hasn't been created. Leave this page and discard what you entered?",
        confirmLabel: "Discard",
        cancelLabel: "Keep editing",
        tone: "danger",
      });
      if (!discard) return;
    }
    handleBack();
  };

  return (
    <div className={`space-y-6 ${FORM_SECTION_DENSE}`}>
      {/* Phones: sticky back / title / step bar (the page header scrolls away). */}
      <FormPageBar
        title="Create Subscription"
        onBack={requestLeave}
        backLabel="Back to subscriptions"
        step={step}
        totalSteps={WIZARD_STEPS.length}
      />
      {/* From sm up the full header shows; on phones the sticky bar above replaces it. */}
      <div className="max-sm:hidden">
        <PageHeader
          crumbs={[{ label: "Billing", href: "/billing" }, { label: "Subscriptions", href: "/billing/subscriptions" }, { label: "Create Subscription" }]}
          title="Create Subscription"
          description={WIZARD_STEPS[step - 1]?.description}
          icon={Package}
          meta={<span className="text-xs font-medium text-slate-500">Step {step} of {WIZARD_STEPS.length}</span>}
        />
      </div>

      <div className="rounded-3xl border border-slate-200 bg-white p-6 card-shadow">
        <Stepper
          steps={WIZARD_STEPS.map((s) => ({ key: s.id, label: s.id === 1 ? `${singular} / Source` : s.label }))}
          current={step - 1}
          onSelect={(idx) => { setStep(idx + 1); setError(null); }}
        />
      </div>

      {error && (
        <div role="alert" className="flex items-center gap-2 p-3 bg-red-50 border border-red-200 rounded-lg text-sm text-red-700">
          <AlertCircle size={16} className="shrink-0" />{error}
        </div>
      )}

      {step === 1 && <RequiredNote />}
      {step === 1 && (
        <div className="space-y-6">
          {!creationMode ? (
            <div className="space-y-4">
              <h3 className="text-lg font-semibold text-slate-800 flex items-center gap-2">
                <FileText size={20} className="text-brand-500" /> How would you like to create this subscription?
              </h3>
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
                <button onClick={() => setCreationMode("contract")}
                  className="p-6 border-2 border-slate-200 rounded-lg hover:border-brand-200 hover:bg-brand-50 transition-all text-left">
                  <FileText size={28} className="text-brand-500 mb-3" />
                  <p className="font-semibold text-slate-800">From Contract</p>
                  <p className="text-sm text-slate-600 mt-1">Link to an existing active contract. Currency and billing terms inherited from contract.</p>
                </button>
                <button onClick={() => setCreationMode("direct")}
                  className="p-6 border-2 border-slate-200 rounded-lg hover:border-brand-200 hover:bg-brand-50 transition-all text-left">
                  <User size={28} className="text-brand-500 mb-3" />
                  <p className="font-semibold text-slate-800">Direct Creation</p>
                  <p className="text-sm text-slate-600 mt-1">Select a customer and create a subscription directly. Currency resolved from customer or organization defaults.</p>
                </button>
              </div>
            </div>
          ) : creationMode === "contract" ? (
            <div>
              <h3 className="text-lg font-semibold text-slate-800 flex items-center gap-2 mb-4">
                <FileText size={20} className="text-brand-500" /> Select Active Contract
              </h3>
              {wizardData.contract_id ? (
                <div className="p-4 bg-brand-50 border border-brand-200 rounded-lg">
                  <div className="flex items-center justify-between mb-3">
                    <div className="flex items-center gap-3">
                      <div className="h-10 w-10 rounded-full bg-gradient-to-br from-brand to-brand-hover text-white flex items-center justify-center font-bold">
                        {wizardData.contract_number?.charAt(0).toUpperCase()}
                      </div>
                      <div>
                        <p className="font-medium text-slate-800">{wizardData.contract_name}</p>
                        <p className="text-xs text-slate-500">{wizardData.contract_number} · {formatDisplayCurrency(wizardData.contract_value, wizardData.contract_currency)} · {wizardData.contract_billing_period?.replace(/_/g, " ")}</p>
                      </div>
                    </div>
                    <button onClick={() => setWizardData((p) => ({ ...p, contract_id: "", contract_number: "", contract_name: "", customer_id: "" }))}
                      className="text-sm text-brand-600 hover:text-brand-700 font-medium">Change</button>
                  </div>
                  <div className="grid grid-cols-2 sm:grid-cols-4 gap-3 text-sm p-3 bg-white rounded-lg border border-slate-200">
                    <div><span className="text-xs text-slate-500">Term</span><p className="font-medium">{formatDisplayDate(wizardData.contract_start_date)} — {formatDisplayDate(wizardData.contract_end_date) || "Ongoing"}</p></div>
                    <div><span className="text-xs text-slate-500">Auto Renew</span><p className="font-medium">{wizardData.contract_auto_renew ? "Yes" : "No"}</p></div>
                    <div><span className="text-xs text-slate-500">Billing Day</span><p className="font-medium">Day {wizardData.contract_billing_day || 1}</p></div>
                    <div><span className="text-xs text-slate-500">{singular}</span><p className="font-medium">{wizardData.customer_name || "—"}</p></div>
                  </div>
                </div>
              ) : (
                <div>
                  <div className="relative mb-3">
                    <Search size={16} className="absolute left-3 top-1/2 -translate-y-1/2 text-slate-500" />
                    <input type="text" placeholder="Search active contracts by name or number..." aria-label="Search active contracts by name or number" value={contractSearch}
                      onChange={(e) => setContractSearch(e.target.value)}
                      className="w-full pl-9 pr-4 py-2.5 border border-slate-300 rounded-lg text-sm focus:outline-none focus:ring-2 focus:ring-brand/30" />
                  </div>
                  {contractSearching && <p className="text-sm text-slate-500 text-center py-2">Searching...</p>}
                  {contractResults.length > 0 && (
                    <div className="border border-slate-200 rounded-lg divide-y divide-slate-100 max-h-60 overflow-y-auto">
                      {contractResults.map((c) => (
                        <button key={c.id} onClick={() => selectContract(c)}
                          className={`w-full text-left px-4 py-3 hover:bg-slate-50 transition-colors ${wizardData.contract_id === c.id ? "bg-blue-50 border-l-4 border-l-blue-500" : ""}`}>
                          <p className="font-medium text-slate-800">{c.contract_name}</p>
                          <p className="text-xs text-slate-500">{c.contract_number} · {formatDisplayCurrency(c.value, c.currency)} · {formatDisplayDate(c.start_date)} — {formatDisplayDate(c.end_date) || "Ongoing"}</p>
                        </button>
                      ))}
                    </div>
                  )}
                </div>
              )}
            </div>
          ) : (
            <div className="space-y-4">
              <h3 className="text-lg font-semibold text-slate-800 flex items-center gap-2 mb-4">
                <User size={20} className="text-brand-500" /> Select {singular}
              </h3>
              {wizardData.customer_id ? (
                <div className="p-4 bg-brand-50 border border-brand-200 rounded-lg">
                  <div className="flex items-center justify-between">
                    <div className="flex items-center gap-3">
                      <div className="h-10 w-10 rounded-full bg-gradient-to-br from-brand to-brand-hover text-white flex items-center justify-center font-bold">
                        {(wizardData.customer_name || "C").charAt(0).toUpperCase()}
                      </div>
                      <div>
                        <p className="font-medium text-slate-800">{wizardData.customer_name}</p>
                        <p className="text-xs text-slate-500">{wizardData.customer_email} · {wizardData.customer_currency || "—"}</p>
                      </div>
                    </div>
                    <button onClick={() => setWizardData((p) => ({ ...p, customer_id: "", customer_name: "", customer_email: "", customer_currency: "" }))}
                      className="text-sm text-brand-600 hover:text-brand-700 font-medium">Change</button>
                  </div>
                </div>
              ) : (
                <div>
                  <div className="relative mb-3">
                    <Search size={16} className="absolute left-3 top-1/2 -translate-y-1/2 text-slate-500" />
                    <input type="text" placeholder={`Search ${singular.toLowerCase()}s by name or email...`} value={customerSearch}
                      onChange={(e) => setCustomerSearch(e.target.value)}
                      className="w-full pl-9 pr-4 py-2.5 border border-slate-300 rounded-lg text-sm focus:outline-none focus:ring-2 focus:ring-brand/30" />
                  </div>
                  {customerSearching && <p className="text-sm text-slate-500 text-center py-2">Searching...</p>}
                  {customerResults.length > 0 && (
                    <div className="border border-slate-200 rounded-lg divide-y divide-slate-100 max-h-60 overflow-y-auto">
                      {customerResults.map((cust) => (
                        <button key={cust.id} onClick={() => {
                          setWizardData((p) => ({ ...p, customer_id: cust.id, customer_name: cust.display_name || cust.company_name || cust.name || `Customer #${cust.id}`, customer_email: cust.email || "", customer_currency: cust.currency || "" }));
                          setCustomerResults([]); setCustomerSearch("");
                        }}
                          className="w-full text-left px-4 py-3 hover:bg-slate-50 transition-colors">
                          <p className="font-medium text-slate-800">{cust.display_name || cust.company_name || cust.name}</p>
                          <p className="text-xs text-slate-500">{cust.email || "\u2014"} · {cust.currency || "No currency set"}</p>
                        </button>
                      ))}
                    </div>
                  )}
                </div>
              )}
            </div>
          )}

          <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
            <div>
              <label className="block text-sm font-medium text-slate-700 mb-1">Subscription Number</label>
              <input type="text" value={wizardData.subscription_number} placeholder="Assigned automatically if left blank"
                onChange={(e) => setWizardData((p) => ({ ...p, subscription_number: e.target.value }))}
                className="w-full px-3 py-2 border border-slate-300 rounded-lg text-sm transition-colors focus:border-brand-300 focus:outline-none focus:ring-2 focus:ring-brand/30" />
            </div>
            <div>
              <label className="block text-sm font-medium text-slate-700 mb-1">Start Date</label>
              <DateInput aria-label="Start date" value={wizardData.start_date}
                onChange={(e) => setWizardData((p) => ({ ...p, start_date: e.target.value }))}
                className="w-full px-3 py-2 border border-slate-300 rounded-lg text-sm transition-colors focus:border-brand-300 focus:outline-none focus:ring-2 focus:ring-brand/30" />
            </div>
          </div>
        </div>
      )}

      {step === 2 && (
        <div className="space-y-6">
          <h3 className="text-lg font-semibold text-slate-800 flex items-center gap-2">
            <Calendar size={20} className="text-brand-500" /> Billing Schedule
          </h3>
          {creationMode === "contract" && wizardData.contract_id ? (
            <div className="space-y-4">
              <div className="grid grid-cols-2 md:grid-cols-4 gap-4">
                <div className="bg-white rounded-lg border border-slate-200 p-4">
                  <p className="text-xs font-medium text-slate-500 uppercase tracking-wider">Billing Period</p>
                  <p className="text-lg font-bold text-slate-900 mt-1 capitalize">{wizardData.contract_billing_period?.replace(/_/g, " ")}</p>
                </div>
                <div className="bg-white rounded-lg border border-slate-200 p-4">
                  <p className="text-xs font-medium text-slate-500 uppercase tracking-wider">Billing Day</p>
                  <p className="text-lg font-bold text-slate-900 mt-1">Day {wizardData.contract_billing_day || 1}</p>
                </div>
                <div className="bg-white rounded-lg border border-slate-200 p-4">
                  <p className="text-xs font-medium text-slate-500 uppercase tracking-wider">Contract Term</p>
                  <p className="text-lg font-bold text-slate-900 mt-1">{formatDisplayDate(wizardData.contract_start_date)} — {formatDisplayDate(wizardData.contract_end_date) || "Ongoing"}</p>
                </div>
                <div className="bg-white rounded-lg border border-slate-200 p-4">
                  <p className="text-xs font-medium text-slate-500 uppercase tracking-wider">Contract Auto Renew</p>
                  <p className="text-lg font-bold text-slate-900 mt-1">{wizardData.contract_auto_renew ? "Yes" : "No"}</p>
                </div>
              </div>
              <div className="bg-slate-50 border border-slate-200 rounded-lg p-4">
                <h4 className="text-sm font-semibold text-slate-800 mb-3">Subscription Billing Alignment</h4>
                <p className="text-sm text-slate-600 mb-3">The subscription will align its billing cycle with the contract's billing period.</p>
                <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
                  <div>
                    <label className="block text-sm font-medium text-slate-700 mb-1">First Billing Date</label>
                    <DateInput aria-label="First billing date" value={wizardData.start_date}
                      onChange={(e) => setWizardData((p) => ({ ...p, start_date: e.target.value }))}
                      className="w-full px-3 py-2 border border-slate-300 rounded-lg text-sm transition-colors focus:border-brand-300 focus:outline-none focus:ring-2 focus:ring-brand/30" />
                  </div>
                  <div>
                    <label className="block text-sm font-medium text-slate-700 mb-1">Current Term End</label>
                    <DateInput aria-label="Current term end" value={wizardData.current_term_end || computeCurrentTermEnd(wizardData.start_date, wizardData.contract_billing_period)}
                      onChange={(e) => setWizardData((p) => ({ ...p, current_term_end: e.target.value }))}
                      className="w-full px-3 py-2 border border-slate-300 rounded-lg text-sm transition-colors focus:border-brand-300 focus:outline-none focus:ring-2 focus:ring-brand/30" />
                  </div>
                </div>
              </div>
              {wizardData.contract_auto_renew && wizardData.contract_renewal_term && (
                <div className="p-4 bg-emerald-50 border border-emerald-200 rounded-lg">
                  <p className="text-sm font-medium text-emerald-800">Contract Auto-Renew Enabled</p>
                  <p className="text-xs text-emerald-700 mt-1">The contract renews every {wizardData.contract_renewal_term} days. The subscription itself follows Auto-renewal in Subscription Settings.</p>
                </div>
              )}
            </div>
          ) : (
            <div className="space-y-4">
              <div className="grid grid-cols-2 md:grid-cols-3 gap-4">
                <div className="bg-white rounded-lg border border-slate-200 p-4">
                  <p className="text-xs font-medium text-slate-500 uppercase tracking-wider">Billing Period</p>
                  <p className="text-lg font-bold text-slate-900 mt-1 capitalize">{wizardData.plan_billing_period?.replace(/_/g, " ")}</p>
                </div>
                <div className="bg-white rounded-lg border border-slate-200 p-4">
                  <p className="text-xs font-medium text-slate-500 uppercase tracking-wider">Start Date</p>
                  <p className="text-lg font-bold text-slate-900 mt-1">{formatDisplayDate(wizardData.start_date)}</p>
                </div>
                <div className="bg-white rounded-lg border border-slate-200 p-4">
                  <p className="text-xs font-medium text-slate-500 uppercase tracking-wider">Term End</p>
                  <p className="text-lg font-bold text-slate-900 mt-1">{formatDisplayDate(wizardData.current_term_end || computeCurrentTermEnd(wizardData.start_date, wizardData.plan_billing_period))}</p>
                </div>
              </div>
              <div className="bg-slate-50 border border-slate-200 rounded-lg p-4">
                <h4 className="text-sm font-semibold text-slate-800 mb-3">Subscription Billing Alignment</h4>
                <p className="text-sm text-slate-600 mb-3">The subscription billing cycle will be based on the selected plan's billing period.</p>
                <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
                  <div>
                    <label className="block text-sm font-medium text-slate-700 mb-1">First Billing Date</label>
                    <DateInput aria-label="First billing date" value={wizardData.start_date}
                      onChange={(e) => setWizardData((p) => ({ ...p, start_date: e.target.value }))}
                      className="w-full px-3 py-2 border border-slate-300 rounded-lg text-sm transition-colors focus:border-brand-300 focus:outline-none focus:ring-2 focus:ring-brand/30" />
                  </div>
                  <div>
                    <label className="block text-sm font-medium text-slate-700 mb-1">Current Term End</label>
                    <DateInput aria-label="Current term end" value={wizardData.current_term_end || computeCurrentTermEnd(wizardData.start_date, wizardData.plan_billing_period)}
                      onChange={(e) => setWizardData((p) => ({ ...p, current_term_end: e.target.value }))}
                      className="w-full px-3 py-2 border border-slate-300 rounded-lg text-sm transition-colors focus:border-brand-300 focus:outline-none focus:ring-2 focus:ring-brand/30" />
                  </div>
                </div>
              </div>
            </div>
          )}
        </div>
      )}

      {step === 3 && (
        <div className="space-y-6">
          <h3 className="text-lg font-semibold text-slate-800 flex items-center gap-2">
            <Package size={20} className="text-brand-500" /> Select Subscription Plan
          </h3>
          <div className="space-y-4">
            <div className="relative">
              <Search size={16} className="absolute left-3 top-1/2 -translate-y-1/2 text-slate-500" />
              <input type="text" placeholder="Search plans..." aria-label="Search plans" value={planSearch}
                onChange={(e) => setPlanSearch(e.target.value)}
                className="w-full pl-9 pr-4 py-2.5 border border-slate-300 rounded-lg text-sm focus:outline-none focus:ring-2 focus:ring-brand/30" />
            </div>
            <div role="status" aria-live="polite">
              {planLoading && (
                <p className="text-sm text-slate-500 text-center py-6">Loading subscription plans...</p>
              )}
              {!planLoading && planError && (
                <div className="flex flex-col items-center gap-2 py-6 text-center">
                  <AlertCircle size={20} className="text-red-500" />
                  <p className="text-sm text-red-600">{planError}</p>
                  <button onClick={loadPlans} className="text-sm font-medium text-brand-600 hover:text-brand-700">Retry</button>
                </div>
              )}
              {!planLoading && !planError && plansLoaded && allPlans.length === 0 && (
                <div className="flex flex-col items-center gap-2 py-8 text-center border border-dashed border-slate-200 rounded-lg">
                  <PackageOpen size={28} className="text-slate-400" />
                  <p className="text-sm font-medium text-slate-700">No active subscription plans are available.</p>
                  <p className="text-xs text-slate-500">Create a plan and pricing before creating a subscription.</p>
                </div>
              )}
              {!planLoading && !planError && plansLoaded && allPlans.length > 0 && planResults.length === 0 && (
                <p className="text-sm text-slate-500 text-center py-4">No plans match "{planSearch}".</p>
              )}
            </div>
            {!planLoading && !planError && planResults.length > 0 && (
              <div className="border border-slate-200 rounded-lg divide-y divide-slate-100 max-h-60 overflow-y-auto">
                {planResults.map((plan) => (
                  <button key={plan.id} onClick={() => selectPlan(plan)} disabled={plan.is_active === false}
                    className={`w-full text-left px-4 py-3 transition-colors ${plan.is_active === false ? "opacity-60 cursor-not-allowed" : "hover:bg-slate-50"} ${wizardData.plan_id === plan.id ? "bg-blue-50 border-l-4 border-l-blue-500" : ""}`}>
                    <div className="flex items-center justify-between">
                      <div>
                        <p className="font-medium text-slate-800">{plan.plan_name}</p>
                        <p className="text-xs text-slate-500">{plan.category || "General"} · {plan.billing_period?.replace(/_/g, " ")} · {formatDisplayCurrency(plan.unit_price || plan.flat_fee, plan.currency || orgCurrency)}</p>
                      </div>
                      <span className={`inline-flex items-center px-2 py-0.5 rounded text-xs font-medium ${plan.is_active !== false ? "bg-emerald-100 text-emerald-700" : "bg-slate-100 text-slate-600"}`}>{plan.is_active !== false ? "Active" : "Inactive"}</span>
                    </div>
                  </button>
                ))}
              </div>
            )}
            {wizardData.plan_id && (
              <div className="p-4 bg-blue-50 border border-blue-200 rounded-lg">
                <div className="flex items-center justify-between mb-2">
                  <p className="font-medium text-slate-800">{wizardData.plan_name}</p>
                  <button onClick={() => setWizardData((p) => ({ ...p, plan_id: "", plan_name: "", plan_unit_price: 0 }))}
                    className="text-xs text-blue-600 hover:text-blue-800">Change</button>
                </div>
                <div className="grid grid-cols-2 sm:grid-cols-4 gap-3 text-sm">
                  <div><span className="text-xs text-slate-500">Billing Period</span><p className="font-medium capitalize">{wizardData.plan_billing_period?.replace(/_/g, " ")}</p></div>
                  <div><span className="text-xs text-slate-500">Unit Price</span><p className="font-medium">{formatDisplayCurrency(wizardData.plan_unit_price, displayCurrency)}</p></div>
                  <div><span className="text-xs text-slate-500">Quantity</span>
                    <input type="number" min="1" value={wizardData.quantity}
                      onChange={(e) => setWizardData((p) => ({ ...p, quantity: parseInt(e.target.value) || 1 }))}
                      className="w-full px-3 py-1.5 border border-slate-300 rounded-lg text-sm focus:outline-none focus:ring-2 focus:ring-brand/30" />
                  </div>
                  <div><span className="text-xs text-slate-500">Setup Fee</span>
                    <input type="number" {...amountInputProps(wizardData.customer_currency || orgCurrency)} value={wizardData.setup_fee}
                      onChange={(e) => setWizardData((p) => ({ ...p, setup_fee: parseFloat(e.target.value) || 0 }))}
                      className="w-full px-3 py-1.5 border border-slate-300 rounded-lg text-sm focus:outline-none focus:ring-2 focus:ring-brand/30" />
                  </div>
                </div>
                <div className="grid grid-cols-1 sm:grid-cols-2 gap-4 mt-4">
                  <div>
                    <label className="block text-sm font-medium text-slate-700 mb-1">Discount %</label>
                    <input type="number" min="0" max="100" step="0.01" value={wizardData.discount_percentage}
                      onChange={(e) => setWizardData((p) => ({ ...p, discount_percentage: parseFloat(e.target.value) || 0 }))}
                      className="w-full px-3 py-2 border border-slate-300 rounded-lg text-sm transition-colors focus:border-brand-300 focus:outline-none focus:ring-2 focus:ring-brand/30" />
                  </div>
                  <div>
                    <label className="block text-sm font-medium text-slate-700 mb-1">Tax %</label>
                    <input type="number" min="0" max="100" step="0.000001" value={wizardData.tax_percentage}
                      onChange={(e) => setWizardData((p) => ({ ...p, tax_percentage: parseFloat(e.target.value) || 0 }))}
                      className="w-full px-3 py-2 border border-slate-300 rounded-lg text-sm transition-colors focus:border-brand-300 focus:outline-none focus:ring-2 focus:ring-brand/30" />
                  </div>
                </div>
              </div>
            )}
          </div>
        </div>
      )}

      {step === 4 && (
        <div className="space-y-6">
          <h3 className="text-lg font-semibold text-slate-800 flex items-center gap-2">
            <Eye size={20} className="text-brand-500" /> Review & Create Subscription
          </h3>
          <div className="border border-slate-200 rounded-lg p-4 sm:p-6 bg-white">
            <div className="flex flex-wrap justify-between items-start gap-3 mb-6">
              <div>
                <h2 className="text-2xl font-bold text-slate-800">SUBSCRIPTION PREVIEW</h2>
                <p className="text-sm text-slate-600 mt-1">{wizardData.subscription_number?.trim() ? `#${wizardData.subscription_number.trim()}` : "Number assigned on create"}</p>
              </div>
              <div className="text-right">
                <p className="text-sm text-slate-500">Date: {formatDisplayDate(wizardData.start_date)}</p>
                <p className="text-xs text-slate-500 mt-1">Status: Draft</p>
              </div>
            </div>
            {wizardData.contract_id && (
              <div className="mb-6 p-4 bg-slate-50 rounded-lg">
                <p className="text-xs font-medium text-slate-500 uppercase tracking-wider mb-1">Contract</p>
                <p className="font-medium text-slate-800">{wizardData.contract_name || "\u2014"}</p>
                {wizardData.contract_number && <p className="text-sm text-slate-500">{wizardData.contract_number}</p>}
              </div>
            )}
            <div className="mb-6 p-4 bg-slate-50 rounded-lg">
              <p className="text-xs font-medium text-slate-500 uppercase tracking-wider mb-1">{singular}</p>
              <p className="font-medium text-slate-800">{wizardData.customer_name || "\u2014"}</p>
              {wizardData.customer_email && <p className="text-sm text-slate-500">{wizardData.customer_email}</p>}
            </div>
            <div className="border-t border-slate-200 pt-4 space-y-2">
              <div className="flex justify-between text-sm"><span className="text-slate-500">Plan</span><span className="font-medium text-slate-800">{wizardData.plan_name || "\u2014"}</span></div>
              <div className="flex justify-between text-sm"><span className="text-slate-500">Billing Period</span><span className="font-medium text-slate-800 capitalize">{wizardData.plan_billing_period?.replace(/_/g, " ")}</span></div>
              <div className="flex justify-between text-sm"><span className="text-slate-500">Quantity</span><span className="font-medium text-slate-800">{wizardData.quantity}</span></div>
              <div className="flex justify-between text-sm"><span className="text-slate-500">Unit Price</span><span className="font-medium text-slate-800">{formatDisplayCurrency(wizardData.unit_price, displayCurrency)}</span></div>
              <div className="flex justify-between text-sm"><span className="text-slate-500">Setup Fee</span><span className="font-medium text-slate-800">{wizardData.setup_fee > 0 ? formatDisplayCurrency(wizardData.setup_fee, displayCurrency) : "\u2014"}</span></div>
              <div className="flex justify-between text-sm"><span className="text-slate-500">Discount</span><span className="font-medium text-red-500">{wizardData.discount_percentage > 0 ? `${wizardData.discount_percentage}%` : "\u2014"}</span></div>
              <div className="flex justify-between text-sm"><span className="text-slate-500">Tax</span><span className="font-medium text-slate-800">{wizardData.tax_percentage > 0 ? `${wizardData.tax_percentage}%` : "\u2014"}</span></div>
              <div className="flex justify-between text-sm"><span className="text-slate-500">Currency</span><span className="font-medium text-slate-800">{displayCurrency}</span></div>
              <div className="flex justify-between text-base font-bold text-slate-800 border-t border-slate-200 pt-3 mt-2">
                <span>Recurring Amount</span>
                <span>{formatDisplayCurrency((wizardData.unit_price * wizardData.quantity) * (1 - wizardData.discount_percentage / 100) * (1 + wizardData.tax_percentage / 100), displayCurrency)}</span>
              </div>
            </div>
          </div>
          <div>
            <label className="block text-sm font-medium text-slate-700 mb-1">Notes</label>
            <textarea value={wizardData.notes} onChange={(e) => setWizardData((p) => ({ ...p, notes: e.target.value }))}
              rows={2} placeholder="Optional notes..."
              className="w-full px-3 py-2 border border-slate-300 rounded-lg text-sm transition-colors focus:border-brand-300 focus:outline-none focus:ring-2 focus:ring-brand/30" />
          </div>
        </div>
      )}

      {/* Step actions stay pinned at the bottom of the screen while the step scrolls.
          On phones the top bar's back arrow is the way out (it asks before
          discarding), so Cancel shows from sm up. */}
      <StickyFooter contentClassName="mx-auto flex max-w-6xl items-center gap-2 sm:gap-3">
        {step > 1 && (
          <Button variant="secondary" icon={ArrowLeft} onClick={handlePrev} className="max-sm:min-h-11" aria-label="Back">
            <span className="max-sm:sr-only">Back</span>
          </Button>
        )}
        <div className="ml-auto flex items-center gap-2 sm:gap-3">
          <Button variant="secondary" onClick={requestLeave} className="max-sm:hidden">Cancel</Button>
          {step < 4 ? (
            <Button variant="primary" onClick={handleNext}
              disabled={loading || 
                (step === 1 && (!creationMode || (creationMode === "contract" && !wizardData.contract_id) || (creationMode === "direct" && !wizardData.customer_id))) ||
                (step === 3 && (!wizardData.plan_id || planLoading))
              }
              className="max-sm:min-h-11">
              Continue
            </Button>
          ) : (
            <Button variant="primary" onClick={handleCreate} disabled={loading} loading={loading} icon={loading ? undefined : CheckCircle} className="max-sm:min-h-11">
              {loading ? "Creating..." : "Create Subscription"}
            </Button>
          )}
        </div>
      </StickyFooter>
      {ConfirmationDialog}
    </div>
  );
}
