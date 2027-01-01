import { lineDescription } from "../../../utils/lineDescription";
import FullLabelSelect from "../../../components/FullLabelSelect";
import DateInput from "../../../components/DateInput";
import { useState, useEffect, useRef, useMemo, useCallback } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";
import { User, Package, FileText, Calculator, Eye, Download, Send,
  ChevronRight, ChevronLeft, Plus, Trash2, Copy, AlertCircle,
  CheckCircle, MapPin, Calendar, Loader2, X,
  Receipt, Hash, Search, Clock, History } from "lucide-react"
import { invoiceApi, customerApi, productApi, settingsApi, taxApi, pricingApi, governedTaxApi } from "../../../service/billingService";
import { outcomeUnknown } from "../../../service/requestKeys";
import { regimeIs } from "../../tax-governance/regime";
import { loadGlobalBillingConfig } from "../../../service/billingConfigCache";
import { isEntitlementLimitError } from "../../../service/api";
import { formatDisplayCurrency as fmtCurrency, parseTaxRatePercent, formatTaxRatePercent, deductionSign } from "../../../utils/billing-helpers";
import { CurrencyPicker, OptionPicker } from "../../../components/OptionPicker";
import { normalizeCountryCode, UNIT_RATE_STEP } from "../../../utils/currency";
import { CalculationEngine, calcItemNet } from "../utils/calculation-engine";
import { withLineFinancials, mergeLineItems, allInclusive, mixedPrices } from "./invoice-line-items";
import InvoicePDFPreview from "./invoice-pdf-preview";
import { useTerminology } from "../utils/TerminologyContext";
import { ProductSelector, BulkProductPickerModal, SubscriptionLimitReached } from "../../../components/billing-shared";
import TaxReadinessWarning from "../tax/TaxReadinessWarning";
import { useTaxEstimate, EstimateTotals, EstimateHeld, estimateMessage, rateText } from "../tax/tax-estimate";
import { getInvoiceHelp, getIssueWarnings } from "../../tax-governance/smartHelpService";
import IssueWarnings from "./issue-warnings";
import GovernedTaxNote from "../tax/GovernedTaxNote";
import SellerEntityPicker, { useSellerEntities, hasChoice, useSuggestedSeller } from "../tax/seller-entity-picker";
import { taxWordFor } from "../tax/tax-word";
import CreditLimitWarning from "../customers/CreditLimitWarning";
import { PageHeader, Button, Stepper, FormPageBar, StickyFooter, RequiredNote, FORM_SECTION_DENSE } from "../../../components/billing-ui";

import { currencyStep, amountInputProps, amountDecimalsError } from "../../../utils/currency";
const PAYMENT_TERMS = [
  { value: "due_on_receipt", label: "Due on Receipt" },
  { value: "net_7", label: "Net 7" },
  { value: "net_15", label: "Net 15" },
  { value: "net_30", label: "Net 30" },
  { value: "net_45", label: "Net 45" },
  { value: "net_60", label: "Net 60" },
  { value: "net_90", label: "Net 90" },
];

const COUNTRY_OPTIONS = [
  { value: "IN", label: "India" },
  { value: "US", label: "United States" },
  { value: "GB", label: "United Kingdom" },
  { value: "AE", label: "United Arab Emirates" },
  { value: "AU", label: "Australia" },
  { value: "SG", label: "Singapore" },
  { value: "CA", label: "Canada" },
  { value: "DE", label: "Germany" },
  { value: "FR", label: "France" },
  { value: "NL", label: "Netherlands" },
  { value: "JP", label: "Japan" },
  { value: "HK", label: "Hong Kong" },
  { value: "NZ", label: "New Zealand" },
  { value: "CH", label: "Switzerland" },
  { value: "SE", label: "Sweden" },
  { value: "NO", label: "Norway" },
  { value: "DK", label: "Denmark" },
  { value: "PL", label: "Poland" },
  { value: "CZ", label: "Czech Republic" },
  { value: "HU", label: "Hungary" },
  { value: "RO", label: "Romania" },
  { value: "BG", label: "Bulgaria" },
  { value: "HR", label: "Croatia" },
  { value: "IE", label: "Ireland" },
  { value: "BE", label: "Belgium" },
  { value: "AT", label: "Austria" },
  { value: "PT", label: "Portugal" },
  { value: "FI", label: "Finland" },
  { value: "GR", label: "Greece" },
  { value: "IT", label: "Italy" },
  { value: "ES", label: "Spain" },
  { value: "MX", label: "Mexico" },
  { value: "BR", label: "Brazil" },
  { value: "ZA", label: "South Africa" },
  { value: "MY", label: "Malaysia" },
  { value: "TH", label: "Thailand" },
  { value: "ID", label: "Indonesia" },
  { value: "PH", label: "Philippines" },
  { value: "VN", label: "Vietnam" },
  { value: "KR", label: "South Korea" },
  { value: "TW", label: "Taiwan" },
];
const COUNTRY_GROUPS = [{ label: "Countries", options: COUNTRY_OPTIONS.map((c) => ({ ...c, flag: c.value })) }];

const detectCountryFromGSTIN = (gstin) => {
  if (!gstin) return null;
  const cleaned = gstin.trim().toUpperCase();
  if (cleaned.length === 15 && /^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z]{1}[A-Z0-9]{1}Z[A-Z0-9]{1}$/.test(cleaned)) {
    return "IN";
  }
  return null;
};

const detectCountryFromVAT = (vat) => {
  if (!vat) return null;
  const cleaned = vat.trim().toUpperCase();
  if (/^GB[0-9]{9}$/.test(cleaned)) return "GB";
  if (/^[A-Z]{2}[0-9A-Z]{2,12}$/.test(cleaned)) return cleaned.substring(0, 2);
  return null;
};

// Customer options shown on focus before anything is typed; anything beyond
// this page is reached through the server-side search.
const CUSTOMER_OPTIONS_PAGE_SIZE = 20;

const uniqueById = (list) => {
  const seen = new Set();
  return list.filter((c) => c && !seen.has(c.id) && seen.add(c.id));
};

const RECENT_CUSTOMERS_KEY = "zoiko_recent_customers";
const MAX_RECENT_CUSTOMERS = 5;
const INVOICE_DRAFT_KEY = "zoiko_invoice_draft_v1";
const SAVE_ATTEMPT_KEY = "zoiko_invoice_save_attempt_v1";

// TaxRate.rate is a percentage (Numeric(5,2), 0-100: 18.00 = 18%, 0.50 = 0.5%)
// and is applied to lines unchanged -- see parseTaxRatePercent. This wizard
// used to treat any rate <= 1 as a fraction and multiply it by 100, so 1% and
// 0.5% rates were invoiced at 100% and 50%.
function applyTaxPercentToLines(lines, taxPct) {
  return lines.map((item) => withLineFinancials({ ...item, tax_percentage: taxPct }));
}

// Product.default_price is the catalog selling price (PriceResolver's base
// price). original_price is the optional "list price before discount" and the
// API sends money as strings, so a "0.00" original_price is truthy -- the old
// `original_price || default_price` chain showed most products as 0.00.
function catalogUnitPrice(product) {
  for (const value of [product?.default_price, product?.unit_price, product?.price]) {
    if (value !== null && value !== undefined && value !== "" && Number.isFinite(Number(value))) return Number(value);
  }
  return null;
}

// A product line with no positive unit price was never priced -- the product
// has no catalog price and no applicable plan. Flag it rather than invoicing
// it as free.
const isUnpricedProductLine = (item) => Boolean(item.product_id) && !(Number(item.unit_price) > 0);

// Per-field line-item rules, shown inline as the user types and enforced
// before leaving the line-items step and before saving. They mirror the
// backend (schemas.py InvoiceItemCreate): quantity > 0, unit price >= 0,
// discount and tax between 0 and 100. Before this, a negative unit price was
// accepted until the server rejected the whole invoice at the last step.
const isBlank = (v) => v === "" || v === null || v === undefined;
function lineItemFieldErrors(item) {
  const errors = {};
  const qty = Number(item.quantity);
  if (isBlank(item.quantity) || Number.isNaN(qty) || qty <= 0) errors.quantity = "Quantity must be greater than 0";
  // Fractions are priced exactly (2.5 hours); a line stores two decimals, so more would be rounded silently.
  else if (/\.\d{3,}/.test(String(item.quantity))) errors.quantity = "Quantity can have at most 2 decimal places";
  const price = Number(item.unit_price);
  if (!isBlank(item.unit_price) && Number.isNaN(price)) errors.unit_price = "Enter a valid unit price";
  else if (price < 0) errors.unit_price = "Unit price can't be negative";
  const disc = Number(item.discount_percentage);
  if (!isBlank(item.discount_percentage) && (Number.isNaN(disc) || disc < 0 || disc > 100)) errors.discount_percentage = "Discount must be between 0 and 100%";
  const tax = Number(item.tax_percentage);
  if (!isBlank(item.tax_percentage) && (Number.isNaN(tax) || tax < 0 || tax > 100)) errors.tax_percentage = "Tax must be between 0 and 100%";
  return errors;
}
const LINE_FIELD_LABELS = { quantity: "quantity", unit_price: "unit price", discount_percentage: "discount", tax_percentage: "tax" };
// Number inputs here never take a sign or exponent: block "-", "+", "e" at the
// keyboard so a negative can't be typed in the first place.
const blockSignKeys = (e) => {
  if (["-", "+", "e", "E"].includes(e.key)) e.preventDefault();
};

const loadJson = (key, fallback) => {
  try {
    const raw = localStorage.getItem(key);
    return raw ? JSON.parse(raw) : fallback;
  } catch { return fallback; }
};

const saveJson = (key, value) => {
  try { localStorage.setItem(key, JSON.stringify(value)); } catch { /* storage unavailable */ }
};

// Recently invoiced customers — persisted locally so returning billers can
// pick a known customer in one click instead of re-typing the search.
function useRecentCustomers() {
  const [recent, setRecent] = useState(() => loadJson(RECENT_CUSTOMERS_KEY, []));
  const add = useCallback((customer) => {
    setRecent((prev) => {
      const filtered = prev.filter((c) => c.id !== customer.id);
      const next = [
        { id: customer.id, name: customer.display_name || customer.company_name || `#${customer.id}`, email: customer.email || "" },
        ...filtered,
      ].slice(0, MAX_RECENT_CUSTOMERS);
      saveJson(RECENT_CUSTOMERS_KEY, next);
      return next;
    });
  }, []);
  const clear = useCallback(() => { setRecent([]); saveJson(RECENT_CUSTOMERS_KEY, []); }, []);
  return { recent, add, clear };
}

export default function CreateInvoiceWizard({ onClose, onCreated }) {
  const navigate = useNavigate();
  const [searchParams] = useSearchParams();
  const urlCustomerId = searchParams.get("customer_id");
  const { singular, plural, getLabel } = useTerminology();
  const [step, setStep] = useState(1);

  const WIZARD_STEPS = [
    { id: 1, label: singular, icon: User, description: `Select ${getLabel("singularLower")} & addresses` },
    { id: 2, label: "Details", icon: FileText, description: "Dates, currency, terms" },
    { id: 3, label: "Line items", icon: Package, description: "Products & pricing" },
    { id: 4, label: "Tax & discounts", icon: Calculator, description: "Tax rates & adjustments" },
    { id: 5, label: "Review", icon: Eye, description: "Verify all details" },
    { id: 6, label: "Preview", icon: Download, description: "Live preview" },
    { id: 7, label: "Actions", icon: Send, description: "Save & send" },
  ];
  const [loading, setLoading] = useState(false);
  const [saving, setSaving] = useState(false);
  const [savingAction, setSavingAction] = useState(null); // "save" | "send" | null — which button triggered the in-flight request
  const [navigating, setNavigating] = useState(false);
  const [saveProgress, setSaveProgress] = useState(null);
  const saveLockRef = useRef(false);
  const [error, setError] = useState(null);
  const [limitError, setLimitError] = useState(null);
  const [formError, setFormError] = useState(null);
  const [orgSettings, setOrgSettings] = useState(null);
  const [taxRates, setTaxRates] = useState([]);

  const [form, setForm] = useState({
    customer_id: "", customer_name: "", customer_status: "active",
    billing_address: "", shipping_address: "",
    invoice_number: "", issue_date: new Date().toISOString().split("T")[0],
    due_date: new Date(Date.now() + 30 * 86400000).toISOString().split("T")[0], // placeholder, recalculated from config on load
    currency: "", notes: "", payment_terms: "net_30",
    discount_percentage: 0, po_number: "", sales_person: "",
    country_code: "", seller_entity_id: null,
  });
  // R2-10: issuing company. Hidden with one active entity; the server then uses the default.
  const sellerEntities = useSellerEntities();
  useEffect(() => {
    if (sellerEntities.defaultId != null) {
      setForm((p) => (p.seller_entity_id == null ? { ...p, seller_entity_id: sellerEntities.defaultId } : p));
    }
  }, [sellerEntities.defaultId]);
  // Item 329: "Create your first invoice" names the company; it counts as the person's own choice, like picking it in the list.
  const urlCompany = Number(searchParams.get("company")) || null;
  useEffect(() => {
    if (urlCompany && sellerEntities.entities?.some((e) => e.id === urlCompany)) setForm((p) => ({ ...p, seller_entity_id: urlCompany, seller_picked: true }));
  }, [urlCompany, sellerEntities.entities]);
  // UK Part D, D1/D2: a GOVERNED issuing company gets its VAT from the approved rules, never from a typed rate.
  const sellerEntity = (sellerEntities.entities || []).find((e) => e.id === (form.seller_entity_id ?? sellerEntities.defaultId));
  const governed = regimeIs(sellerEntity?.tax_regime, "GOVERNED");
  // Items 83 and 84: until the company is known, nothing suggests a manual tax rate (a governed company must not need one).
  const manualTax = !governed && !sellerEntities.loading && !sellerEntities.error;
  const taxWord = taxWordFor(sellerEntity);      // "GST" for an Australian company, else "VAT"
  // The tax date follows the invoice date until the user changes it (null = follows).
  const [taxDateOverride, setTaxDateOverride] = useState(null);
  const effectiveTaxDate = taxDateOverride ?? form.issue_date;
  const [selectedTaxRate, setSelectedTaxRate] = useState({ id: null, name: "", rate: 0 });
  const [taxRateSelectionMode, setTaxRateSelectionMode] = useState("AUTO"); // "AUTO" | "MANUAL"
  const [lineItems, setLineItems] = useState([]);
  useSuggestedSeller({ form, setForm, entities: sellerEntities.entities || [], defaultId: sellerEntities.defaultId, lines: lineItems });
  const [customerSearchTerm, setCustomerSearchTerm] = useState("");
  const [customerSearchResults, setCustomerSearchResults] = useState([]);
  const [customerSearching, setCustomerSearching] = useState(false);
  const [showCustomerDropdown, setShowCustomerDropdown] = useState(false);
  const [customerHighlight, setCustomerHighlight] = useState(-1);
  const [customerSearchError, setCustomerSearchError] = useState(null);
  const [initialCustomers, setInitialCustomers] = useState([]);
  const [initialCustomersTotal, setInitialCustomersTotal] = useState(0);
  const [initialCustomersStatus, setInitialCustomersStatus] = useState("idle"); // "idle" | "loading" | "loaded" | "error"
  const initialCustomersRequestRef = useRef(null);
  const customerSearchSeqRef = useRef(0);
  const customerInputRef = useRef(null);
  const { recent: recentCustomers, add: addRecentCustomer, clear: clearRecentCustomers } = useRecentCustomers();
  const [draftAvailable, setDraftAvailable] = useState(null); // { savedAt, customerName, lineCount } | null
  const [draftRestored, setDraftRestored] = useState(false);
  const [selectedProducts, setSelectedProducts] = useState([]);
  const [addingProducts, setAddingProducts] = useState(false);
  const [showBulkPicker, setShowBulkPicker] = useState(false);
  const [shippingAmount, setShippingAmount] = useState(0);
  const [roundOff, setRoundOff] = useState(0);

  const formatDisplayCurrency = (v, fallback) => fmtCurrency(v, fallback, form.currency || orgSettings?.base_currency || orgSettings?.default_currency || "");

  const getJurisdictionWarning = () => {
    if (!selectedTaxRate.id || !form.country_code) return null;
    const rateObj = taxRates.find((r) => r.id === selectedTaxRate.id);
    if (!rateObj || !rateObj.country_code) return null;

    const rateCountry = normalizeCountryCode(rateObj.country_code) || rateObj.country_code.toUpperCase();
    const invoiceCountry = normalizeCountryCode(form.country_code) || form.country_code.toUpperCase();

    if (rateCountry !== invoiceCountry) {
      return {
        text: `Tax rate country (${rateObj.country_code}) doesn't match invoice tax jurisdiction (${form.country_code}).`,
        tooltip: `The selected tax rate is configured for ${rateObj.country_code}, but the invoice's tax jurisdiction is set to ${form.country_code}. Please ensure you are applying the correct country's taxes.`
      };
    }
    return null;
  };


  const customerSearchRef = useRef(null);

  const hasExchangeRates = orgSettings && (
    orgSettings.exchange_rate_provider === "open_er_api" ||
    orgSettings.exchange_rates != null ||
    orgSettings.exchange_rate_usd != null ||
    orgSettings.exchange_rate_inr != null ||
    orgSettings.exchange_rate_gbp != null ||
    orgSettings.exchange_rate_eur != null ||
    orgSettings.exchange_rate_aed != null
  );

  useEffect(() => {
    Promise.allSettled([
      loadGlobalBillingConfig(),
    ]).then(([settingsRes]) => {
      const settings = settingsRes.status === "fulfilled" ? settingsRes.value || {} : {};
      setOrgSettings(settings);
      const orgCurrency = settings.base_currency || settings.default_currency || "";
      const defaultDays = settings.default_due_days || 30;
      setForm((p) => ({
        ...p,
        payment_terms: p.payment_terms || settings.default_payment_terms || "net_30",
        due_date: calcDueDate(settings.default_payment_terms || "net_30", p.issue_date, defaultDays),
        currency: p.currency || orgCurrency,
      }));
    }).catch((err) => console.error("[CreateInvoice] Failed to load settings:", err));
  }, []);

  useEffect(() => {
    if (!form.currency) return;

    // Fetch all active tax rates to populate the dropdown options, then apply smart pre-selection.
    // If country_code is set, filter by it on the backend for efficiency.
    taxApi.list({ is_active: true, selectable: true, per_page: 100, country_code: form.country_code || undefined }).then((res) => {
      const rates = Array.isArray(res) ? res : res?.items || res?.data || [];
      setTaxRates(rates);

      // Only auto-select if not manually selected
      if (taxRateSelectionMode !== "MANUAL") {
        // Find the best match:
        // 1. Matches both currency and country code, and is default
        let matchedRate = rates.find((r) => r.currency_code === form.currency && r.country_code === form.country_code && r.is_default);

        // 2. Matches both currency and country code
        if (!matchedRate) {
          matchedRate = rates.find((r) => r.currency_code === form.currency && r.country_code === form.country_code);
        }

        // 3. Matches country code and is default
        if (!matchedRate && form.country_code) {
          matchedRate = rates.find((r) => r.country_code === form.country_code && r.is_default);
        }

        // 4. Matches country code
        if (!matchedRate && form.country_code) {
          matchedRate = rates.find((r) => r.country_code === form.country_code);
        }

        // 5. Matches currency and is default
        if (!matchedRate) {
          matchedRate = rates.find((r) => r.currency_code === form.currency && r.is_default);
        }

        // 6. Matches currency
        if (!matchedRate) {
          matchedRate = rates.find((r) => r.currency_code === form.currency);
        }

        // 7. Any default rate
        if (!matchedRate) {
          matchedRate = rates.find((r) => r.is_default);
        }

        // 8. Otherwise, first rate in list
        if (!matchedRate && rates.length > 0) {
          matchedRate = rates[0];
        }

        if (matchedRate) {
          const ratePct = parseTaxRatePercent(matchedRate.rate);
          setSelectedTaxRate({ id: matchedRate.id, name: matchedRate.name, rate: ratePct });
          setLineItems((prev) => applyTaxPercentToLines(prev, ratePct));
        } else {
          setSelectedTaxRate({ id: null, name: "", rate: 0 });
          setLineItems((prev) => applyTaxPercentToLines(prev, 0));
        }
      }
    }).catch((err) => console.error("[CreateInvoice] Failed to load tax rates:", err));
  }, [form.currency, form.country_code]);

  // Reset tax selection mode to AUTO when country_code changes, so auto-selection can work again
  useEffect(() => {
    setTaxRateSelectionMode("AUTO");
  }, [form.country_code]);

  // Customer options. The first page of the organization's customers (the
  // list endpoint is org-scoped and active-only) is fetched once per wizard so
  // the field can show options on focus without a search term; typing then
  // searches server-side so large customer bases are never loaded wholesale.
  // The input holds the selected customer's name after a pick -- treat that
  // as "no query" so reopening the field shows the list again.
  const customerQuery = form.customer_id && customerSearchTerm === form.customer_name ? "" : customerSearchTerm.trim();

  const loadInitialCustomers = useCallback(() => {
    if (initialCustomersRequestRef.current) return; // already loaded or in flight
    setInitialCustomersStatus("loading");
    initialCustomersRequestRef.current = customerApi
      .list({ per_page: CUSTOMER_OPTIONS_PAGE_SIZE, sort_by: "company_name", sort_order: "asc" })
      .then((data) => {
        const items = uniqueById(Array.isArray(data) ? data : data?.items || []);
        setInitialCustomers(items);
        setInitialCustomersTotal(Number(data?.total ?? items.length));
        setInitialCustomersStatus("loaded");
      })
      .catch(() => {
        initialCustomersRequestRef.current = null; // allow a retry on next focus
        setInitialCustomersStatus("error");
      });
  }, []);

  useEffect(() => { loadInitialCustomers(); }, [loadInitialCustomers]);

  useEffect(() => {
    // Bumping the sequence on every query change discards any response still
    // in flight for an older query, so a slow early search can't overwrite
    // the results for what the user has typed since.
    const seq = ++customerSearchSeqRef.current;
    if (!customerQuery) {
      setCustomerSearchResults([]); setCustomerSearching(false); setCustomerSearchError(null);
      return;
    }
    const timer = setTimeout(async () => {
      setCustomerSearching(true);
      setCustomerSearchError(null);
      try {
        const data = await customerApi.search(customerQuery);
        if (seq !== customerSearchSeqRef.current) return;
        setCustomerSearchResults(uniqueById(Array.isArray(data) ? data : data?.items || []));
      } catch {
        if (seq !== customerSearchSeqRef.current) return;
        setCustomerSearchResults([]);
        setCustomerSearchError(`Could not search ${plural.toLowerCase()}. Please try again.`);
      } finally {
        if (seq === customerSearchSeqRef.current) { setCustomerSearching(false); setCustomerHighlight(-1); }
      }
    }, 300);
    return () => clearTimeout(timer);
  }, [customerQuery]);

  const customerOptions = customerQuery ? customerSearchResults : initialCustomers;
  const customerOptionsLoading = customerQuery ? customerSearching : initialCustomersStatus === "loading";
  const customerOptionsError = customerQuery
    ? customerSearchError
    : initialCustomersStatus === "error" ? `Could not load ${plural.toLowerCase()}. Please try again.` : null;

  useEffect(() => {
    if (!showCustomerDropdown) return;
    const handleClickOutside = (e) => {
      if (customerSearchRef.current && !customerSearchRef.current.contains(e.target)) setShowCustomerDropdown(false);
    };
    document.addEventListener("mousedown", handleClickOutside);
    return () => document.removeEventListener("mousedown", handleClickOutside);
  }, [showCustomerDropdown]);

  const openCustomerDropdown = () => {
    setShowCustomerDropdown(true);
    loadInitialCustomers();
  };

  const clearSelectedCustomer = () => {
    setForm((p) => ({ ...p, customer_id: "", customer_name: "", customer_status: "active", billing_address: "", shipping_address: "" }));
    setCustomerSearchTerm("");
    setCustomerHighlight(-1);
    openCustomerDropdown();
    customerInputRef.current?.focus();
  };

  const handleCustomerInputKeyDown = (e) => {
    if (e.key === "ArrowDown") {
      e.preventDefault();
      if (!showCustomerDropdown) { openCustomerDropdown(); return; }
      if (customerOptions.length === 0) return;
      setCustomerHighlight((h) => Math.min(customerOptions.length - 1, h + 1));
    } else if (e.key === "ArrowUp") {
      e.preventDefault();
      setCustomerHighlight((h) => Math.max(0, h - 1));
    } else if (e.key === "Enter") {
      e.preventDefault();
      if (showCustomerDropdown && customerOptions.length > 0) {
        const target = customerHighlight >= 0 ? customerOptions[customerHighlight] : customerOptions[0];
        if (target) handleCustomerSelect(target);
      }
    } else if (e.key === "Escape" || e.key === "Tab") {
      setShowCustomerDropdown(false);
    }
  };

  useEffect(() => {
    if (!urlCustomerId || form.customer_id) return;
    (async () => {
      try {
        const customer = await customerApi.get(urlCustomerId);
        await handleCustomerSelect(customer);
      } catch { /* customer not found or no access */ }
    })();
  }, [urlCustomerId, form.customer_id]);

  // Check for an autosaved draft on mount so a partially-built invoice can be
  // resumed after an accidental close or refresh.
  useEffect(() => {
    const d = loadJson(INVOICE_DRAFT_KEY, null);
    if (!d || !d.form) return;
    if (!d.form.customer_id && (!d.lineItems || d.lineItems.length === 0) && !d.step) return;
    setDraftAvailable({
      savedAt: d.savedAt || null,
      customerName: d.form.customer_name || "",
      lineCount: (d.lineItems || []).length,
      step: d.step || 1,
    });
  }, []);

  // Autosave the in-progress invoice to localStorage (debounced). Skips writing
  // while the form is still empty so a previous draft is never clobbered.
  // The latest unsaved snapshot, written immediately when the wizard unmounts
  // (leaving via the back arrow, a breadcrumb or the sidebar) so edits made in
  // the last moments before leaving aren't lost to the debounce. Skipped once
  // the invoice has been saved (the save clears the draft on purpose).
  const pendingDraftRef = useRef(null);
  const invoiceSavedRef = useRef(false);
  useEffect(() => {
    const hasContent = form.customer_id || lineItems.length > 0 || step > 1 || form.notes || form.po_number;
    if (!hasContent && !draftRestored) { pendingDraftRef.current = null; return; }
    const snapshot = {
      savedAt: Date.now(),
      step,
      form,
      lineItems,
      selectedTaxRate,
      taxRateSelectionMode,
      shippingAmount,
      roundOff,
    };
    pendingDraftRef.current = snapshot;
    const t = setTimeout(() => {
      saveJson(INVOICE_DRAFT_KEY, snapshot);
      pendingDraftRef.current = null;
    }, 600);
    return () => clearTimeout(t);
  }, [step, form, lineItems, selectedTaxRate, taxRateSelectionMode, shippingAmount, roundOff, draftRestored]);
  useEffect(() => () => {
    if (!invoiceSavedRef.current && pendingDraftRef.current) {
      saveJson(INVOICE_DRAFT_KEY, { ...pendingDraftRef.current, savedAt: Date.now() });
    }
  }, []);

  // The tax-rate catalog is the source of truth for a selected rate's value.
  // A draft autosaved by the old wizard stored rates <= 1 multiplied by 100
  // (1% saved as 100); when the selection's value differs from the catalog,
  // correct it and every line still carrying the stale value. Lines whose
  // tax was hand-edited to something else are left alone.
  useEffect(() => {
    if (!selectedTaxRate.id || taxRates.length === 0) return;
    const current = taxRates.find((r) => r.id === selectedTaxRate.id);
    if (!current) return;
    const catalogPct = parseTaxRatePercent(current.rate);
    const stalePct = Number(selectedTaxRate.rate);
    if (catalogPct === stalePct) return;
    setSelectedTaxRate((p) => ({ ...p, rate: catalogPct }));
    setLineItems((prev) => prev.map((item) => (
      Number(item.tax_percentage) === stalePct ? withLineFinancials({ ...item, tax_percentage: catalogPct }) : item
    )));
  }, [taxRates, selectedTaxRate.id, selectedTaxRate.rate]);

  const restoreDraft = () => {
    const d = loadJson(INVOICE_DRAFT_KEY, null);
    if (!d || !d.form) return;
    setForm((p) => ({ ...p, ...d.form }));
    if (Array.isArray(d.lineItems)) setLineItems(d.lineItems);
    if (d.selectedTaxRate) setSelectedTaxRate(d.selectedTaxRate);
    if (typeof d.shippingAmount === "number") setShippingAmount(d.shippingAmount);
    if (typeof d.roundOff === "number") setRoundOff(d.roundOff);
    if (typeof d.step === "number" && d.step >= 1 && d.step <= 7) setStep(d.step);
    if (d.taxRateSelectionMode) setTaxRateSelectionMode(d.taxRateSelectionMode);
    if (d.form.customer_name) setCustomerSearchTerm(d.form.customer_name);
    setDraftRestored(true);
    setDraftAvailable(null);
  };

  const discardDraft = () => {
    saveJson(INVOICE_DRAFT_KEY, null);
    setDraftAvailable(null);
  };

  const calcDueDate = (paymentTerms, fromDate, defaultDays) => {
    const d = fromDate ? new Date(fromDate) : new Date();   // utc-ok: calendar date, UTC arithmetic then toISOString
    if (!paymentTerms || paymentTerms === "due_on_receipt") return d.toISOString().split("T")[0];
    const match = paymentTerms.match(/net[_\s]?(\d+)/i);
    if (match) { d.setDate(d.getDate() + parseInt(match[1])); return d.toISOString().split("T")[0]; }
    const fallback = defaultDays || orgSettings?.default_due_days || 30;
    return new Date(d.getTime() + fallback * 86400000).toISOString().split("T")[0];
  };

  const handleCustomerSelect = async (c) => {
    try {
      const full = await customerApi.get(c.id);
      const ccy = full.currency || orgSettings?.base_currency || orgSettings?.default_currency || "";
      const terms = full.payment_terms || orgSettings?.default_payment_terms || "net_30";
      const billingAddress = full.billing_address || full.address || "";
      const shippingAddress = full.shipping_address || full.delivery_address || billingAddress;

      let suggestedCountry = "";
      if (full.billing_country) {
        suggestedCountry = normalizeCountryCode(full.billing_country);
      } else if (full.gst_number) {
        suggestedCountry = detectCountryFromGSTIN(full.gst_number);
      } else if (full.vat_number) {
        suggestedCountry = detectCountryFromVAT(full.vat_number);
      }

      setForm((p) => ({
        ...p,
        customer_id: String(full.id),
        billed_by_entity_id: full.billed_by_entity_id ?? null,
        customer_name: full.display_name || full.company_name || `#${full.id}`,
        customer_status: full.status || "active",
        billing_address: billingAddress,
        shipping_address: shippingAddress,
        currency: ccy,
        payment_terms: terms,
        due_date: calcDueDate(terms, p.issue_date),
        country_code: suggestedCountry || p.country_code || "",
      }));
      addRecentCustomer({ id: full.id, display_name: full.display_name || full.company_name, company_name: full.company_name, email: full.email });
      setCustomerSearchTerm(full.display_name || full.company_name || `#${full.id}`);
      setCustomerHighlight(-1);
      setShowCustomerDropdown(false);
    } catch (custErr) {
      /* Failed to load full customer data */
      setExchangeRateError(`${singular} data could not be loaded. Please verify ${getLabel("singularLower")} details before submitting.`);
    }
  };

  const [exchangeRateError, setExchangeRateError] = useState(null);

  // The backend pricing engine prices the line in the invoice currency for
  // this customer (plan, customer / default price list or catalog, currency
  // pricing, rules, discounts) -- the same step the saved line goes through.
  const resolveLinePrice = async (productId, quantity, planId) => {
    const invoiceCurrency = form.currency || orgSettings?.default_currency || undefined;
    return pricingApi.resolvePrice({
      product_id: productId, quantity, pricing_plan_id: planId || undefined,
      customer_id: form.customer_id ? Number(form.customer_id) : undefined, currency: invoiceCurrency,
    });
  };

  const buildLineItemFromProduct = async (p, quantity = 1) => {
    setExchangeRateError(null);
    const full = p.description || p.invoice_description ? p : await productApi.get(p.id);
    let price = catalogUnitPrice(full) ?? 0;
    let pricing = {};
    let resolvedCurrency = null;
    let availablePlans = [];
    try {
      // Every applicable plan -- flat, tiered, volume and graduated -- priced
      // for this quantity, cheapest first: the cheapest is preselected and
      // the line offers the others.
      const invoiceCurrency = form.currency || orgSettings?.default_currency || undefined;
      const plans = await pricingApi.applicablePlans({
        product_id: full.id, quantity, currency: invoiceCurrency,
        customer_id: form.customer_id ? Number(form.customer_id) : undefined,
      }).catch(() => []);
      availablePlans = Array.isArray(plans) ? plans : [];
      const planId = availablePlans[0]?.pricing_plan_id;
      const resolved = await resolveLinePrice(full.id, quantity, planId);
      const resolvedPrice = Number(resolved?.resolved_price);
      if (Number.isFinite(resolvedPrice)) {
        price = resolvedPrice;
        // No stored rate for the pair: the number is still in the product's
        // currency, so let the live-rate conversion below handle it.
        const fx = resolved.pricing_details?.fx;
        resolvedCurrency = (fx?.missing ? fx.from : resolved.currency) || null;
        pricing = {
          pricing_plan_id: resolved.pricing_plan_id ?? undefined,
          price_source: resolved.price_source || undefined,
          base_price: resolved.base_price ?? undefined,
          resolved_price: resolved.resolved_price,
          pricing_details: resolved.pricing_details || undefined,
          // The server has no stored rate to re-price this line with, so keep
          // the price converted here instead of saving it 1:1.
          ...(fx?.missing ? { price_source: "negotiated", pricing_plan_id: undefined } : {}),
        };
      }
    } catch (pricingErr) {
      /* Pricing lookup failed, using catalog price */
    }

    const productCurrency = resolvedCurrency || full.currency || orgSettings?.default_currency || "";
    const invoiceCurrency = form.currency || orgSettings?.default_currency || "";
    let exchangeRate = 1;
    let rateSource = "self";

    if (productCurrency !== invoiceCurrency) {
      try {
        const rateData = await settingsApi.getExchangeRatePair(productCurrency, invoiceCurrency);
        if (rateData && Number(rateData.rate) > 0) {
          exchangeRate = Number(rateData.rate);
          rateSource = rateData.source || "live_api";
        } else {
          throw new Error("API returned no rate");
        }
      } catch (apiErr) {
        /* Live rate failed, trying fallback */
        if (orgSettings) {
          const rateMap = {
            USD: orgSettings.exchange_rate_usd,
            INR: orgSettings.exchange_rate_inr,
            GBP: orgSettings.exchange_rate_gbp,
            EUR: orgSettings.exchange_rate_eur,
            AED: orgSettings.exchange_rate_aed,
          };
          const productRate = rateMap[productCurrency];
          const invoiceRate = rateMap[invoiceCurrency];
          const homeCurrency = orgSettings.base_currency || orgSettings.default_currency || "";

          if (productRate != null && invoiceRate != null) {
            if (productCurrency === homeCurrency) {
              exchangeRate = Number(invoiceRate);
            } else if (invoiceCurrency === homeCurrency) {
              exchangeRate = 1 / Number(productRate);
            } else {
              exchangeRate = Number(invoiceRate) / Number(productRate);
            }
            exchangeRate = Math.round(exchangeRate * 1000000) / 1000000;
            rateSource = "cached";
          }
        }
      }

      if (exchangeRate <= 0 || exchangeRate === 1) {
        const errMsg = `Cannot fetch exchange rate for ${productCurrency} → ${invoiceCurrency}. Please refresh exchange rates in Billing Settings first, or select a product in ${invoiceCurrency}.`;
        setExchangeRateError(errMsg);
        return null;
      }
    }

    const productTaxRate = parseFloat(full.tax_percentage || 0);
    // A selected invoice tax rate wins -- including an explicit 0% rate (the
    // old `rate || productTaxRate` fell through to the product's own rate
    // whenever a 0% rate was chosen). Only with no rate selected does the
    // product's tax_percentage apply.
    const normalizedTaxRate = selectedTaxRate?.id ? parseTaxRatePercent(selectedTaxRate.rate) : productTaxRate;
    const productDiscount = parseFloat(full.default_discount || 0);
    const calcs = CalculationEngine.calculateLineItem(quantity, price, productDiscount, 0, normalizedTaxRate, exchangeRate, Boolean(full.tax_inclusive));

    return {
      product_id: full.id,
      product_name: full.name,
      sold_by_entity_id: full.sold_by_entity_id ?? null,
      product_type: full.product_type || "service",
      description: lineDescription(full),
      quantity,
      unit_price: calcs.convertedUnitPrice,
      discount_percentage: productDiscount,
      tax_percentage: normalizedTaxRate,
      is_tax_inclusive: full.tax_inclusive || false,
      original_currency: productCurrency,
      original_amount: price,
      invoice_currency: invoiceCurrency,
      exchange_rate: exchangeRate,
      exchange_rate_source: rateSource,
      ...pricing,
      converted_amount: calcs.convertedUnitPrice,
      tax_amount: calcs.convertedTaxAmount,
      total: calcs.convertedLineTotal,
      billing_period: full.billing_period || full.billing_frequency || "monthly",
      available_plans: availablePlans,
    };
  };

  // The user picks another applicable plan on a line: re-price it.
  const changeLinePlan = async (index, planId) => {
    const line = lineItems[index];
    if (!line?.product_id) return;
    try {
      const resolved = await resolveLinePrice(line.product_id, Number(line.quantity) || 1, planId ? Number(planId) : undefined);
      const unit = Number(resolved?.resolved_price);
      if (!Number.isFinite(unit) || resolved.pricing_details?.fx?.missing) return;
      setLineItems((prev) => prev.map((it, i) => (i !== index ? it : {
        ...it,
        unit_price: unit, original_amount: unit, original_currency: resolved.currency || it.invoice_currency,
        exchange_rate: 1, converted_amount: unit,
        pricing_plan_id: resolved.pricing_plan_id ?? undefined, price_source: resolved.price_source,
        base_price: resolved.base_price, resolved_price: resolved.resolved_price,
        pricing_details: resolved.pricing_details || undefined,
      })));
    } catch {
      /* keep the current price */
    }
  };

  // The latest lines, for use after an await (the closure's copy can be stale).
  const lineItemsRef = useRef(lineItems);
  lineItemsRef.current = lineItems;
  const [mergeNotice, setMergeNotice] = useState(null);

  // Every "add product" path ends here: one row per product (BUG-31).
  const addProductLines = (items) => {
    if (items.length === 0) return;
    const before = lineItemsRef.current;
    const after = mergeLineItems(before, items);
    setLineItems((prev) => mergeLineItems(prev, items));

    const raised = after.filter((row, i) => i < before.length && row.quantity !== before[i].quantity);
    setMergeNotice(raised.length === 0 ? null : raised
      .map((row) => `${row.product_name || row.description} is already on this invoice, so its quantity is now ${row.quantity}.`)
      .join(" "));

    // Tiered and volume prices depend on the quantity. The server prices the
    // saved line for the combined quantity, so show that price here too. A
    // hand-entered (negotiated) price is kept.
    raised.filter((row) => row.price_source && row.price_source !== "negotiated").forEach(async (row) => {
      try {
        const resolved = await resolveLinePrice(row.product_id, row.quantity, row.pricing_plan_id);
        const price = Number(resolved?.resolved_price);
        if (!Number.isFinite(price) || resolved.pricing_details?.fx?.missing) return;
        setLineItems((prev) => prev.map((it) => {
          const sameRow = it.product_id === row.product_id && it.quantity === row.quantity
            && it.price_source === row.price_source && it.pricing_plan_id === row.pricing_plan_id;
          if (!sameRow || (resolved.currency && resolved.currency !== it.original_currency)) return it;
          const unit = price * (Number(it.exchange_rate) || 1);
          return withLineFinancials({
            ...it, unit_price: unit, original_amount: price, converted_amount: unit,
            base_price: resolved.base_price ?? it.base_price, resolved_price: resolved.resolved_price,
            pricing_details: resolved.pricing_details || undefined,
          });
        }));
      } catch {
        /* keep the current price; the server prices the line on save */
      }
    });
  };

  const handleAddSelectedProducts = async (picked) => {
    if (picked.length === 0 || addingProducts) return;
    setAddingProducts(true);
    try {
      const items = [];
      const failed = [];
      for (const product of picked) {
        const item = await buildLineItemFromProduct(product, Number(product.quantity) || 1);
        if (item) items.push(item);
        else failed.push(product);
      }
      addProductLines(items);
      setSelectedProducts(failed);
    } catch (err) {
      /* Failed to add selected products */
      setExchangeRateError("Failed to add selected products. Please try again.");
    } finally {
      setAddingProducts(false);
    }
  };

  // Workflow B — Enterprise Bulk Product Selection. Reuses buildLineItemFromProduct
  // (same function Quick Add's own bulk-select path uses above); the only
  // difference is each product here carries the quantity chosen in the picker.
  const handleBulkPickerAdd = async (itemsWithQuantity) => {
    if (itemsWithQuantity.length === 0) return;
    setAddingProducts(true);
    try {
      const items = [];
      const failed = [];
      for (const product of itemsWithQuantity) {
        const item = await buildLineItemFromProduct(product, Number(product.quantity) || 1);
        if (item) items.push(item);
        else failed.push(product);
      }
      addProductLines(items);
      if (failed.length > 0) {
        const names = failed.map((p) => p.name || `Product #${p.id}`).join(", ");
        // Keep the reason the pricing step gave for the last failure.
        setExchangeRateError((why) => `Could not add ${names}. ${why || "Please try again."}`);
      }
      return failed.length === 0;
    } catch (err) {
      setExchangeRateError("Failed to add selected products. Please try again.");
      return false;
    } finally {
      setAddingProducts(false);
    }
  };

  const addLineItem = () => {
    const normalizedTaxRate = selectedTaxRate?.id ? parseTaxRatePercent(selectedTaxRate.rate) : 0;
    const invoiceCurrency = form.currency || orgSettings?.default_currency || "";
    setLineItems((p) => [...p, {
      product_id: null, description: "", quantity: 1, unit_price: 0,
      discount_percentage: 0, tax_percentage: normalizedTaxRate,
      original_currency: invoiceCurrency,
      original_amount: 0,
      invoice_currency: invoiceCurrency,
      exchange_rate: 1,
      converted_amount: 0,
      tax_amount: 0,
      total: 0
    }]);
  };

  const removeLineItem = (index) => {
    setMergeNotice(null);
    setLineItems((p) => p.filter((_, i) => i !== index));
  };

  const duplicateLineItem = (index) => setLineItems((p) => {
    const item = p[index];
    const copy = { ...item, description: `${item.description} (copy)` };
    return [...p.slice(0, index + 1), copy, ...p.slice(index + 1)];
  });

  const updateLineItem = (index, field, value) => setLineItems((p) => {
    const next = [...p];
    let item = { ...next[index], [field]: value };

    // The backend prices a line from original_amount × exchange_rate and
    // overwrites unit_price with it, so a hand-edited unit price must carry
    // back into original_amount or the save silently restores the catalog
    // price. A product line edited this way is no longer the resolved price.
    if (field === "unit_price") {
      const rate = Number(item.exchange_rate) || 1;
      const entered = Number(value) || 0;
      item.original_amount = entered / rate;
      item.converted_amount = entered;
      if (item.product_id) {
        item.price_source = "negotiated";
        item.pricing_plan_id = undefined;
        item.resolved_price = entered / rate;
      }
    }

    if (["quantity", "unit_price", "discount_percentage", "tax_percentage"].includes(field)) {
      item = withLineFinancials(item);
    }

    next[index] = item;
    return next;
  });

  const totals = useMemo(() => {
    // UK Part B, B2: preview the totals the way the server will calculate them for this tenant.
    // D2: for a governed company the preview leaves VAT out; the server works it out on save.
    const preview = (lineItems) => CalculationEngine.calculateInvoiceTotals(lineItems, form.discount_percentage, shippingAmount, roundOff,
      { discountBeforeTax: Boolean(orgSettings && orgSettings.discount_before_tax), discountOnEntered: orgSettings?.document_prefs_applied === false });
    return preview(governed ? lineItems.map((i) => ({ ...i, tax_percentage: 0 })) : lineItems);
  }, [lineItems, form.discount_percentage, shippingAmount, roundOff, orgSettings, governed]);

  // Date rules, checked the moment a date changes (inline under the field) and
  // again before leaving the details step and before saving. They used to run
  // only on step 1, but the date fields live on step 2, so a due date before
  // the invoice date slipped through until the server rejected the save.
  // Mirrors the backend rule (schemas.py: due_date must not be before issue_date).
  const dueDateError = useMemo(() => {
    if (!form.issue_date) return "Invoice date is required";
    if (!form.due_date) return "Due date is required";
    if (form.due_date < form.issue_date) return "Due date cannot be before the invoice date";
    return null;
  }, [form.issue_date, form.due_date]);
  // A backdated invoice can legitimately have a due date that has already
  // passed, so this is a warning only, not a blocker.
  const todayIso = new Date(Date.now() - new Date().getTimezoneOffset() * 60000).toISOString().split("T")[0];
  const dueDateInPast = !dueDateError && form.due_date && form.due_date < todayIso;
  // Once the dates are fixed, drop the banner a blocked Next left behind.
  useEffect(() => {
    if (!dueDateError) setFormError((e) => (e && /date/i.test(e) && /due|invoice date/i.test(e) ? null : e));
  }, [dueDateError]);

  // Shipping and round-off follow the invoice currency's decimals (JPY whole numbers, KWD 3), like the line prices.
  const invoiceCurrency = form.currency || orgSettings?.base_currency || orgSettings?.default_currency;
  const shippingDecimalsError = amountDecimalsError(String(shippingAmount), invoiceCurrency, "Shipping amount");
  const roundOffDecimalsError = amountDecimalsError(String(roundOff), invoiceCurrency, "Round off");

  // Item 394: refused by the server too (PRICING_MODE_MIXED); said here, before anyone gets to the preview.
  const mixed = governed ? mixedPrices(lineItems, taxWord) : null;

  const validateStep = (s) => {
    if (s >= 4) return shippingDecimalsError || roundOffDecimalsError || null;
    if (s === 1) {
      if (!form.customer_id) return `Please select a ${getLabel("singularLower")}`;
      return null;
    }
    if (s === 2) {
      if (dueDateError) return dueDateError;
      if (!form.currency) return "Currency is required";
      if (!form.invoice_number && orgSettings?.auto_generate_invoice_number === false) return "Invoice number is required";
      return null;
    }
    if (s === 3) {
      if (lineItems.length === 0) return "Add at least one line item";
      const noDescIdx = lineItems.findIndex((item) => !String(item.description || "").trim());
      if (noDescIdx >= 0) return `Item #${noDescIdx + 1} needs a description`;
      for (let i = 0; i < lineItems.length; i += 1) {
        const errs = lineItemFieldErrors(lineItems[i]);
        const field = Object.keys(errs)[0];
        if (field) return `Item #${i + 1}: ${errs[field]} (check the ${LINE_FIELD_LABELS[field]} field)`;
      }
      const unpricedIdx = lineItems.findIndex(isUnpricedProductLine);
      if (unpricedIdx >= 0) {
        const name = lineItems[unpricedIdx].product_name || lineItems[unpricedIdx].description;
        return `Item #${unpricedIdx + 1} (${name}) has no configured price. Enter a unit price greater than 0.`;
      }
      return mixed;
    }
    return null;
  };

  const handleNext = () => {
    const err = validateStep(step);
    if (err) { setFormError(err); return; }
    setFormError(null);
    setStep((s) => Math.min(7, s + 1));
  };

  const handlePrev = () => {
    setFormError(null);
    setStep((s) => Math.max(1, s - 1));
  };

  useEffect(() => {
    const handleKeyDown = (e) => {
      if (e.target.tagName === "INPUT" || e.target.tagName === "TEXTAREA" || e.target.tagName === "SELECT") return;
      if (e.key === "Escape" && onClose) { onClose(); return; }
      if (e.key === "ArrowRight") { handleNext(); }
      if (e.key === "ArrowLeft") { handlePrev(); }
    };
    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, [step, onClose]);

  const buildPayload = () => ({
    customer_id: Number(form.customer_id),
    invoice_number: form.invoice_number || null,
    issue_date: form.issue_date,
    due_date: form.due_date,
    currency: form.currency || orgSettings?.default_currency || "",
    notes: form.notes || undefined,
    payment_terms: form.payment_terms || "net_30",
    po_number: form.po_number || undefined,
    discount_percentage: Number(form.discount_percentage) || 0,
    shipping_amount: Number(shippingAmount) || 0,
    round_off: Number(roundOff) || 0,
    ...(hasChoice(sellerEntities.entities) && form.seller_entity_id != null
      ? { seller_entity_id: Number(form.seller_entity_id) } : {}),
    ...(governed && effectiveTaxDate ? { tax_date: effectiveTaxDate } : {}),
  });

  const buildItemsPayload = () => lineItems
    .filter((item) => item.description && item.quantity > 0)
    .map((item, idx) => ({
        line_number: idx + 1,
        product_id: item.product_id || undefined,
        description: item.description,
        quantity: Number(item.quantity),
        unit_price: Number(item.unit_price),
        discount_percentage: Number(item.discount_percentage) || 0,
        discount_amount: Number(item.discount_amount || 0),
        tax_percentage: governed ? 0 : (Number(item.tax_percentage) || 0),          // D2: ignored for governed sellers
        tax_amount: governed ? 0 : Number(item.tax_amount || 0),
        total: Number(item.total || 0),
        original_currency: item.original_currency || form.currency,
        original_amount: Number(item.original_amount) || Number(item.unit_price),
        invoice_currency: item.invoice_currency || form.currency,
        exchange_rate: Number(item.exchange_rate) || 1,
        converted_amount: Number(item.converted_amount) || Number(item.unit_price),
        is_tax_inclusive: item.is_tax_inclusive === true,
        pricing_plan_id: item.pricing_plan_id || undefined,
        price_source: item.price_source || undefined,
        base_price: item.base_price !== undefined ? Number(item.base_price) : undefined,
        resolved_price: item.resolved_price !== undefined ? Number(item.resolved_price) : undefined,
        resolved_price_type: item.resolved_price_type || undefined,
      }));

  // Items 85 and 86: the tax this invoice will get, asked with exactly the lines that will be saved.
  const estimateItems = governed && step >= 3 ? buildItemsPayload() : [];
  const taxEstimate = useTaxEstimate(
    estimateItems.length > 0 && form.customer_id && effectiveTaxDate && invoiceCurrency ? {
      customer_id: Number(form.customer_id), seller_entity_id: sellerEntity.id, currency: invoiceCurrency, tax_date: effectiveTaxDate,
      discount_percentage: Number(form.discount_percentage) || 0, shipping_amount: Number(shippingAmount) || 0, round_off: Number(roundOff) || 0,
      items: estimateItems.map((i) => ({
        product_id: i.product_id, quantity: i.quantity, unit_price: i.unit_price, original_amount: i.original_amount,
        exchange_rate: i.exchange_rate, discount_percentage: i.discount_percentage, is_tax_inclusive: i.is_tax_inclusive,
        resolved_price_type: i.resolved_price_type,
      })),
    } : null,
    lineItems.flatMap((item, idx) => (item.description && item.quantity > 0 ? [idx] : [])),
  );
  // Item 249: the number series and, before any line is typed, whether the customer's country has an active market.
  const [invoiceHelp, setInvoiceHelp] = useState(null);
  const helpFor = governed && form.customer_id ? `${form.customer_id}:${sellerEntity?.id || ""}` : null;
  useEffect(() => {
    setInvoiceHelp(null);
    if (!helpFor) return undefined;
    let on = true;
    const [customer, seller] = helpFor.split(":");
    getInvoiceHelp(customer, seller).then((r) => on && setInvoiceHelp(r)).catch(() => {});      // only help: the save still checks
    return () => { on = false; };
  }, [helpFor]);
  // Items 365 to 367: asked from the review on, with the company and the products of this invoice.
  const [issueWarnings, setIssueWarnings] = useState([]);
  const warnFor = step >= 5 && !sellerEntities.loading
    ? JSON.stringify([sellerEntity?.id ?? null, [...new Set(lineItems.map((i) => Number(i.product_id) || 0))]]) : null;
  useEffect(() => {
    if (!warnFor) return undefined;
    let on = true;
    getIssueWarnings(...JSON.parse(warnFor)).then((r) => on && setIssueWarnings(r)).catch(() => on && setIssueWarnings([]));     // only help
    return () => { on = false; };
  }, [warnFor]);
  const marketWarning = invoiceHelp?.warning ? (
    <p role="status" data-testid="market-warning" className="flex items-start gap-2 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-sm text-amber-950">
      <AlertCircle size={16} aria-hidden="true" className="mt-0.5 shrink-0" />{invoiceHelp.warning}
    </p>
  ) : null;
  const inclusive = allInclusive(lineItems);
  const estimateTotals = (props) => <EstimateTotals estimate={taxEstimate} taxWord={taxWord} format={formatDisplayCurrency} entered={totals} inclusive={inclusive} {...props} />;
  // What the customer pays for a line: the server's figure. Until it answers, the price as entered without a guess at the tax.
  const lineAmount = (item, idx) => (governed ? taxEstimate.lineAt(idx)?.line_total ?? calcItemNet({ ...item, tax_percentage: 0 }) : calcItemNet(item));

  // The draft this wizard session has already persisted. The wizard saves in
  // two requests (invoice header, then line items); when the second fails the
  // header is already stored, so a retry must reuse it (line items are a
  // replace-all PUT) instead of creating a second invoice. The Idempotency-Key
  // also makes a retry after a lost response return the original invoice.
  const savedDraftRef = useRef(null); // { created, identity, idempotencyKey }
  // The create key is bound to the exact header payload it was first sent
  // with (the server rejects one key reused for a different request), and is
  // persisted so a browser refresh after a lost response replays the same
  // invoice instead of creating another. Expires after 24h; cleared on success.
  const idempotencyKeyRef = useRef(null); // { key, sig, at }
  if (idempotencyKeyRef.current === null) {
    const stored = loadJson(SAVE_ATTEMPT_KEY, null);
    const fresh = stored && stored.key && stored.sig && Date.now() - (stored.at || 0) < 24 * 60 * 60 * 1000;
    idempotencyKeyRef.current = fresh ? stored : false;
  }
  const idempotencyKeyFor = (sig) => {
    const cur = idempotencyKeyRef.current;
    if (cur && cur.sig === sig) return cur.key;
    const key = (typeof crypto !== "undefined" && crypto.randomUUID)
      ? crypto.randomUUID()
      : `inv-${Date.now()}-${Math.random().toString(36).slice(2)}`;
    idempotencyKeyRef.current = { key, sig, at: Date.now() };
    saveJson(SAVE_ATTEMPT_KEY, idempotencyKeyRef.current);
    return key;
  };
  const clearIdempotencyKey = () => {
    idempotencyKeyRef.current = false;
    saveJson(SAVE_ATTEMPT_KEY, null);
  };
  // Fields the update endpoint cannot change; if the user edits one after a
  // partial save, the earlier draft no longer matches and a new one is needed.
  const headerIdentity = (payload) => JSON.stringify([payload.customer_id, payload.currency, payload.issue_date, payload.invoice_number]);

  // Shared save logic used by both handleSave and handleSaveAndSend. Email is
  // deliberately kept out of this function so Save cannot trigger a send.
  const saveInvoice = async (onProgress) => {
    // A restored draft can land directly on a later step, skipping the step-3
    // check, so re-run it before anything is persisted.
    const lineItemsError = validateStep(3);
    if (lineItemsError) throw new Error(lineItemsError);
    const detailsError = validateStep(1) || validateStep(2);
    if (detailsError) throw new Error(detailsError);
    const totalsError = shippingDecimalsError || roundOffDecimalsError;
    if (totalsError) throw new Error(totalsError);
    const payload = buildPayload();
    const identity = headerIdentity(payload);
    let created;
    if (savedDraftRef.current && savedDraftRef.current.identity === identity) {
      created = savedDraftRef.current.created;
      onProgress?.("Updating saved draft", `Reusing ${created.invoice_number || "the invoice already created"} — no new invoice is created.`);
      const { customer_id, currency, issue_date, invoice_number, ...editable } = payload; // eslint-disable-line no-unused-vars
      await invoiceApi.update(created.id || created.invoice_id, editable);
    } else {
      onProgress?.("Saving invoice details", "Creating the invoice record.");
      created = await invoiceApi.create(payload, { headers: { "Idempotency-Key": idempotencyKeyFor(JSON.stringify(payload)) } });
      savedDraftRef.current = { created, identity };
    }
    const invoiceId = created.id || created.invoice_id;
    onProgress?.("Generating invoice number", created.invoice_number ? `Assigned ${created.invoice_number}.` : "Applying organization numbering rules.");
    const items = buildItemsPayload();
    if (items.length > 0) {
      onProgress?.("Saving line items", `Persisting ${items.length} item${items.length === 1 ? "" : "s"}.`);
      try {
        await invoiceApi.bulkSetItems(invoiceId, items);
      } catch (err) {
        // The header is stored but the lines are not: say so, keep the form,
        // and make the next Save retry only this step.
        const reason = err?.detail || err?.message || "an unexpected server error";
        const wrapped = new Error(
          `Invoice ${created.invoice_number || `#${invoiceId}`} was created as a draft, but its line items could not be saved: ${reason} `
          + "Your entries are kept — press Save again to retry; no second invoice will be created.",
        );
        wrapped.cause = err;
        throw wrapped;
      }
    }
    savedDraftRef.current = null;
    clearIdempotencyKey();
    if (governed) {
      // D2: once, after all lines are saved. A failure never undoes the save: the draft page shows what is missing.
      onProgress?.(`Working out ${taxWord}`, "Applying the approved tax rules to the saved lines.");
      await governedTaxApi.ensureQuote(created.id || created.invoice_id).catch(() => null);
    }
    return created;
  };

  // Navigates to the saved invoice's detail page, carrying a one-time flash message
  // (read once on mount there) so the user actually sees the save/send confirmation —
  // the wizard modal closes/unmounts immediately, so it can't display this itself.
  const goToSavedInvoice = (invoiceId, created, flash) => {
    setSaveProgress({ label: "Opening invoice detail", detail: "Loading the refreshed invoice workspace." });
    setNavigating(true);
    invoiceSavedRef.current = true;
    saveJson(INVOICE_DRAFT_KEY, null);
    onCreated?.(created);
    onClose?.();
    navigate(`/billing/invoices/${invoiceId}`, { state: { flashMessage: flash } });
  };

  const handleSave = async () => {
    if (navigating || saving || saveLockRef.current) return;
    saveLockRef.current = true;
    try {
      setSaving(true); setSavingAction("save"); setSaveProgress(null); setError(null); setLimitError(null);
      const created = await saveInvoice((label, detail) => setSaveProgress({ label, detail }));
      const invoiceId = created.id || created.invoice_id;
      // Invoicing -> Draft Behaviour: "Issue immediately" issues the invoice on save.
      let issueProblem = null;
      if (orgSettings.draft_behaviour === "auto_finalize") {
        setSaveProgress({ label: "Issuing invoice", detail: "Draft Behaviour is set to issue immediately." });
        try {
          await invoiceApi.completeSave(invoiceId);
        } catch (err) {
          // D2: a governed invoice whose VAT could not be worked out (or changed) stays a draft; its page says why.
          if (!governed) throw err;
          issueProblem = err?.detail || err?.message || `The ${taxWord} could not be worked out yet.`;
        }
      }
      setSaveProgress({ label: "Refreshing invoice state", detail: "Confirming status, balance, timeline, and actions." });
      const refreshed = await invoiceApi.get(invoiceId).catch(() => created);
      const issued = refreshed && refreshed.status && refreshed.status !== "draft";
      goToSavedInvoice(invoiceId, refreshed, issueProblem
        ? { type: "warning", text: `Invoice saved as a draft, not issued: ${issueProblem}` }
        : { type: "success", text: issued ? "Invoice issued successfully." : "Invoice saved successfully." });
    } catch (err) {
      // Invoice form state is deliberately left in place here (no onClose()/
      // draft reset) so the user doesn't lose the invoice they built while
      // resolving the limit.
      if (isEntitlementLimitError(err)) {
        setLimitError(err);
      } else {
        setError(err?.detail || err?.message || "Failed to save invoice");
      }
      setSaveProgress(null); // BUG-20: the step's spinner must not outlive the failure
    } finally {
      saveLockRef.current = false;
      setSaving(false); setSavingAction(null);
    }
  };

  const handleSaveAndSend = async () => {
    if (navigating || saving || saveLockRef.current) return;
    saveLockRef.current = true;
    setSaving(true); setSavingAction("send"); setSaveProgress(null); setError(null); setLimitError(null);
    let created;
    try {
      created = await saveInvoice((label, detail) => setSaveProgress({ label, detail }));
    } catch (err) {
      saveLockRef.current = false;
      setSaving(false); setSavingAction(null); setSaveProgress(null);
      if (isEntitlementLimitError(err)) {
        setLimitError(err);
      } else {
        setError(err?.detail || err?.message || "Failed to save invoice");
      }
      return; // Save failed — never attempt to send an email for an unsaved invoice.
    }
    const invoiceId = created.id || created.invoice_id;
    let flash = { type: "success", text: "Invoice saved and sent successfully." };
    try {
      setSaveProgress({ label: "Generating PDF preview", detail: "Preparing the invoice attachment for email." });
      setSaveProgress({ label: "Sending email", detail: "Delivering the invoice to the customer email address." });
      const result = await invoiceApi.sendEmail(invoiceId);
      if (result?.email_delivered === false) {
        flash = { type: "warning", text: "Invoice saved and marked as sent, but the email could not be delivered. Use \"Send Email\" below to retry." };
      }
    } catch (err) {
      flash = {
        type: "warning",
        text: String(err?.detail || err?.message || "").startsWith("Held:")        // not an email problem: the invoice page says why and offers the fix
          ? "The invoice is saved as a draft and was not sent: it is held. The box below says why."
          : outcomeUnknown(err)
          ? "Invoice saved. The email got no answer in time and may have gone out: check the status and Communications below before you send it."
          : (err?.detail || err?.message)
          ? `Invoice saved successfully, but email could not be sent: ${err?.detail || err?.message} Use "Send" below to retry.`
          : "Invoice saved successfully, but email could not be sent. Use \"Send\" below to retry.",
      };
    }
    setSaveProgress({ label: "Refreshing invoice state", detail: "Confirming status, balance, timeline, communications, and actions." });
    const refreshed = await invoiceApi.get(invoiceId).catch(() => created);
    goToSavedInvoice(invoiceId, refreshed, flash);
    saveLockRef.current = false;
    setSaving(false); setSavingAction(null);
  };

  const renderStepContent = () => {
    switch (step) {
      case 1: return (
        <div className="space-y-4">
          <div className="relative" ref={customerSearchRef}>
            <label className="block text-xs font-medium text-slate-600 mb-1">Search {singular} *</label>
            <div className="relative">
              <Search size={16} className="absolute left-3 top-1/2 -translate-y-1/2 text-slate-500" />
              <input type="text" ref={customerInputRef}
                placeholder={`Search by name, email or phone...`} value={customerSearchTerm}
                onChange={(e) => { setCustomerSearchTerm(e.target.value); openCustomerDropdown(); setCustomerHighlight(-1); }}
                onFocus={openCustomerDropdown}
                onClick={openCustomerDropdown}
                onKeyDown={handleCustomerInputKeyDown}
                aria-label={`Search ${getLabel("singularLower")}`}
                role="combobox"
                aria-haspopup="listbox"
                aria-autocomplete="list"
                aria-expanded={showCustomerDropdown}
                aria-controls="customer-search-listbox"
                aria-activedescendant={showCustomerDropdown && customerHighlight >= 0 && customerOptions[customerHighlight] ? `customer-option-${customerOptions[customerHighlight].id}` : undefined}
                className="block w-full rounded-lg border border-slate-200 pl-9 pr-16 py-2.5 text-sm transition-colors focus:border-brand-300 focus:outline-none focus:ring-2 focus:ring-brand/30" />
              <div className="absolute right-2 top-1/2 -translate-y-1/2 flex items-center gap-1">
                {customerOptionsLoading && <Loader2 size={16} className="text-slate-500 animate-spin" aria-hidden="true" />}
                {(customerSearchTerm || form.customer_id) && (
                  <button type="button" onClick={clearSelectedCustomer} aria-label={`Clear ${getLabel("singularLower")}`}
                    className="p-1 rounded text-slate-500 hover:text-slate-700 hover:bg-slate-100 focus:outline-none focus-visible:ring-2 focus-visible:ring-brand/40">
                    <X size={14} />
                  </button>
                )}
              </div>
            </div>
      {showCustomerDropdown && (
               <div id="customer-search-listbox" className="absolute z-10 mt-1 w-full bg-white border border-slate-200 rounded-xl shadow-lg max-h-60 overflow-y-auto" role="listbox" aria-label={customerQuery ? `Matching ${plural.toLowerCase()}` : plural} aria-busy={customerOptionsLoading}>
                 {customerOptionsError ? (
                    <div className="px-3 py-2 text-sm text-red-600 flex items-center justify-between gap-2" role="alert">
                      <span>{customerOptionsError}</span>
                      {!customerQuery && (
                        <button type="button" onClick={loadInitialCustomers} className="text-xs font-medium underline hover:text-red-700">Retry</button>
                      )}
                    </div>
                 ) : customerOptions.length === 0 ? (
                    <p className="px-3 py-2 text-sm text-slate-500" role="status">
                      {customerOptionsLoading
                        ? (customerQuery ? "Searching..." : `Loading ${plural.toLowerCase()}...`)
                        : customerQuery ? `No ${plural.toLowerCase()} match "${customerQuery}"` : `No ${plural.toLowerCase()} found`}
                    </p>
                 ) : (
                   <div>
                     {customerOptions.map((c, idx) => (
                       <button key={c.id} id={`customer-option-${c.id}`} type="button" onClick={() => handleCustomerSelect(c)}
                          onMouseEnter={() => setCustomerHighlight(idx)}
                          role="option" aria-selected={idx === customerHighlight || String(c.id) === form.customer_id}
                          className={`w-full text-left px-3 py-2 text-sm transition-colors text-slate-700 ${idx === customerHighlight ? "bg-brand-50" : "hover:bg-brand-50"}`}>
                         <div className="font-medium flex items-center gap-1.5">
                           {c.display_name || c.company_name || `#${c.id}`}
                           {String(c.id) === form.customer_id && <CheckCircle size={12} className="text-emerald-600" aria-hidden="true" />}
                         </div>
                         <div className="text-xs text-slate-500 mt-1">
                           {c.company_name && c.company_name !== (c.display_name || `#${c.id}`) && <span className="mr-2">{c.company_name}</span>}
                           {c.email && <span>{c.email}</span>}
                           {c.phone && <span className="ml-2">{c.phone}</span>}
                         </div>
                       </button>
                     ))}
                     {!customerQuery && initialCustomersTotal > customerOptions.length && (
                       <p className="px-3 py-2 text-xs text-slate-500 border-t border-slate-100">
                         Showing {customerOptions.length} of {initialCustomersTotal} {plural.toLowerCase()} — type to search the rest.
                       </p>
                     )}
                   </div>
                 )}
               </div>
             )}
          </div>
          {recentCustomers.length > 0 && !form.customer_id && (
            <div>
              <div className="flex items-center justify-between">
                <label className="block text-xs font-medium text-slate-600 mb-1.5">
                  <span className="inline-flex items-center gap-1"><History size={12} /> Recent {plural}</span>
                </label>
                <button type="button" onClick={clearRecentCustomers} className="text-xs text-slate-500 hover:text-slate-600 underline">
                  Clear
                </button>
              </div>
              <div className="flex flex-wrap gap-2">
                {recentCustomers.map((c) => (
                  <button key={c.id} type="button" onClick={() => handleCustomerSelect(c)}
                    className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 hover:border-brand-300 hover:bg-brand-50 hover:text-brand-700 transition-colors focus:outline-none focus-visible:ring-2 focus-visible:ring-brand/40">
                    <Clock size={12} className="text-slate-500" />
                    {c.name}
                  </button>
                ))}
              </div>
            </div>
          )}
          {form.customer_id && marketWarning}
          {form.customer_id && (
            <>
              <div className="bg-slate-50 rounded-xl p-4 border border-slate-100">
                <div className="flex items-center justify-between">
                  <span className="text-sm font-semibold text-slate-800">{form.customer_name}</span>
                  {form.customer_status !== "active" && (
                    <span className="text-xs px-2 py-0.5 rounded-full bg-amber-100 text-amber-700 font-medium">{form.customer_status}</span>
                  )}
                </div>
                {form.billing_address && (
                  <div className="flex items-start gap-2 text-xs text-slate-600 mt-1">
                    <MapPin size={12} className="mt-0.5 shrink-0" />
                    <span>{form.billing_address}</span>
                  </div>
                )}
              </div>
              <div>
                <label className="block text-xs font-medium text-slate-600 mb-1">Billing Address</label>
                <textarea value={form.billing_address} onChange={(e) => setForm((p) => ({ ...p, billing_address: e.target.value }))}
                  rows={2} className="block w-full rounded-lg border border-slate-200 px-3 py-2 text-sm transition-colors focus:border-brand-300 focus:outline-none focus:ring-2 focus:ring-brand/30" />
              </div>
              <div>
                <label className="block text-xs font-medium text-slate-600 mb-1">Shipping Address</label>
                <textarea value={form.shipping_address} onChange={(e) => setForm((p) => ({ ...p, shipping_address: e.target.value }))}
                  rows={2} className="block w-full rounded-lg border border-slate-200 px-3 py-2 text-sm transition-colors focus:border-brand-300 focus:outline-none focus:ring-2 focus:ring-brand/30" />
              </div>
              <div>
                <label className="block text-xs font-medium text-slate-600 mb-1">Tax Jurisdiction (Country)</label>
                <OptionPicker clearable groups={COUNTRY_GROUPS} value={form.country_code} onChange={(country_code) => setForm((p) => ({ ...p, country_code }))}
                  aria-label="Tax jurisdiction country" placeholder="Choose a country"
                  className="block w-full rounded-lg border border-slate-200 px-3 py-2.5 text-sm transition-colors focus:border-brand-300 focus:outline-none focus:ring-2 focus:ring-brand/30" />
                {form.country_code && !governed && (
                  <p className="text-xs text-emerald-700 mt-1">Tax rates for {COUNTRY_OPTIONS.find(c => c.value === form.country_code)?.label || form.country_code} will be prioritized</p>
                )}
                {governed && !invoiceHelp?.warning && <p className="text-xs text-slate-600 mt-1">{sellerEntity?.display_name || sellerEntity?.legal_name || "This company"} is on automatic tax: {taxWord} is worked out from the customer's confirmed address.</p>}
                {!form.country_code && !governed && (
                  <p className="text-xs text-slate-500 mt-1">Select a country to filter tax rates by jurisdiction. Currency alone does not determine tax jurisdiction.</p>
                )}
              </div>
            </>
          )}
        </div>
      );
      case 2: return (
        <div className="space-y-4">
          {marketWarning}
          <SellerEntityPicker entities={sellerEntities.entities} value={form.seller_entity_id}
            onChange={(id) => setForm((p) => ({ ...p, seller_entity_id: id, seller_picked: true }))} />
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
            <div>
              <label className="block text-xs font-medium text-slate-600 mb-1">Invoice Number</label>
              <div className="relative">
                <Hash size={16} className="absolute left-3 top-1/2 -translate-y-1/2 text-slate-500" />
                <input type="text" value={form.invoice_number} onChange={(e) => setForm((p) => ({ ...p, invoice_number: e.target.value }))}
                  placeholder={orgSettings?.auto_generate_invoice_number ? "Leave blank to auto-generate" : "INV-000001"}
                  aria-label="Invoice number"
                  className="block w-full rounded-lg border border-slate-200 pl-9 pr-3 py-2.5 text-sm transition-colors focus:border-brand-300 focus:outline-none focus:ring-2 focus:ring-brand/30" />
              </div>
              {orgSettings?.auto_generate_invoice_number && !form.invoice_number && (
                <p className="text-xs text-slate-600 mt-1">{invoiceHelp?.invoice_series ? `Given on save from the series ${invoiceHelp.invoice_series} (for example ${invoiceHelp.example}).` : "Will be auto-generated on save"}</p>
              )}
            </div>
            <div>
              <label className="block text-xs font-medium text-slate-600 mb-1">Currency</label>
              <div className="relative">
                <CurrencyPicker value={form.currency} countries={[form.country_code].filter(Boolean)} base={orgSettings?.base_currency || orgSettings?.default_currency} onChange={(newCurrency) => {
                    const oldCurrency = form.currency;
                    if (newCurrency !== oldCurrency && lineItems.length > 0) {
                      setLineItems((prev) => prev.map((item) => {
                        const origCurrency = item.original_currency || oldCurrency;
                        const origAmount = Number(item.original_amount) || Number(item.unit_price) / (Number(item.exchange_rate) || 1);
                        const newUnitPrice = origAmount * (Number(item.exchange_rate) || 1);
                        return {
                          ...item,
                          unit_price: newUnitPrice,
                          original_currency: origCurrency,
                          original_amount: origAmount,
                          invoice_currency: newCurrency,
                          converted_amount: newUnitPrice,
                        };
                      }));
                      // Fetch new rates asynchronously for each unique product currency
                      const uniqueProductCurrencies = [...new Set(lineItems.map(i => i.original_currency).filter(c => c && c !== newCurrency))];
                      uniqueProductCurrencies.forEach(async (prodCurr) => {
                        try {
                          const rateData = await settingsApi.getExchangeRatePair(prodCurr, newCurrency);
                          if (rateData && Number(rateData.rate) > 0) {
                            const newRate = Number(rateData.rate);
                            setLineItems((prev) => prev.map((item) => {
                              if ((item.original_currency || oldCurrency) === prodCurr) {
                                const origAmt = Number(item.original_amount) || 0;
                                const convertedPrice = Math.round((origAmt * newRate) * 100) / 100;
                                return {
                                  ...item,
                                  unit_price: convertedPrice,
                                  invoice_currency: newCurrency,
                                  exchange_rate: newRate,
                                  exchange_rate_source: rateData.source || "live_api",
                                  converted_amount: convertedPrice,
                                };
                              }
                              return item;
                            }));
                          }
                        } catch {
                          /* Could not fetch exchange rate */
                        }
                      });
                    }
                    setForm((p) => ({ ...p, currency: newCurrency }));
                  }}
                  aria-label="Currency"
                  className="block w-full rounded-lg border border-slate-200 px-3 py-2.5 text-sm bg-white transition-colors focus:border-brand-300 focus:outline-none focus:ring-2 focus:ring-brand/30" />
              </div>
            </div>
            {orgSettings && !hasExchangeRates && form.currency !== (orgSettings.base_currency || orgSettings.default_currency || "") && (
              <div className="sm:col-span-2 p-3 rounded-lg bg-amber-50 border border-amber-200 text-xs text-amber-700 flex items-center gap-2">
                <AlertCircle size={14} className="shrink-0" />
                <span>Exchange rates are not configured in Billing Settings. Currency conversion is disabled. Configure rates in Settings &gt; General &gt; Exchange Rates.</span>
              </div>
            )}
            <div>
              <label className="block text-xs font-medium text-slate-600 mb-1">Invoice Date *</label>
              <div className="relative">
                <Calendar size={16} className="absolute left-3 top-1/2 -translate-y-1/2 text-slate-500" />
                <DateInput value={form.issue_date}
                  onChange={(e) => setForm((p) => ({ ...p, issue_date: e.target.value, due_date: calcDueDate(p.payment_terms, e.target.value) }))}
                  aria-label="Invoice date"
                  className="block w-full rounded-lg border border-slate-200 pl-9 pr-3 py-2.5 text-sm transition-colors focus:border-brand-300 focus:outline-none focus:ring-2 focus:ring-brand/30" />
              </div>
            </div>
            {governed && (
              <div data-testid="wizard-tax-date">
                <label htmlFor="wizard-tax-date" className="block text-xs font-medium text-slate-600 mb-1">Tax date (tax point) *</label>
                <div className="relative">
                  <Calendar size={16} className="absolute left-3 top-1/2 -translate-y-1/2 text-slate-500" />
                  <DateInput id="wizard-tax-date" value={effectiveTaxDate || ""}
                    onChange={(e) => setTaxDateOverride(e.target.value || null)}
                    aria-describedby="wizard-tax-date-help"
                    className="block w-full rounded-lg border border-slate-200 pl-9 pr-3 py-2.5 text-sm transition-colors focus:border-brand-300 focus:outline-none focus:ring-2 focus:ring-brand/30" />
                </div>
                <p id="wizard-tax-date-help" className="mt-1 text-xs text-slate-600">
                  The date that decides which {taxWord} rate applies. For most services it is the invoice date. Ask your accountant if you are unsure.
                </p>
              </div>
            )}
            <div>
              <label className="block text-xs font-medium text-slate-600 mb-1">Due Date *</label>
              <div className="relative">
                <Calendar size={16} className="absolute left-3 top-1/2 -translate-y-1/2 text-slate-500" />
                <DateInput value={form.due_date}
                  min={form.issue_date || undefined}
                  onChange={(e) => setForm((p) => ({ ...p, due_date: e.target.value }))}
                  aria-label="Due date"
                  aria-invalid={dueDateError ? true : undefined}
                  aria-describedby={dueDateError ? "due-date-error" : dueDateInPast ? "due-date-warning" : undefined}
                  className={`block w-full rounded-lg border pl-9 pr-3 py-2.5 text-sm transition-colors focus:outline-none focus:ring-2 ${
                    dueDateError ? "border-red-300 focus:border-red-400 focus:ring-red-200" : "border-slate-200 focus:border-brand-300 focus:ring-brand/30"
                  }`} />
              </div>
              {dueDateError ? (
                <p id="due-date-error" role="alert" className="mt-1 flex items-center gap-1 text-xs font-medium text-red-600">
                  <AlertCircle size={12} className="shrink-0" /> {dueDateError}
                </p>
              ) : dueDateInPast ? (
                <p id="due-date-warning" className="mt-1 flex items-center gap-1 text-xs text-amber-700">
                  <AlertCircle size={12} className="shrink-0" /> This due date has already passed, so the invoice will be overdue as soon as it's issued.
                </p>
              ) : null}
            </div>
            <div>
              <label className="block text-xs font-medium text-slate-600 mb-1">Payment Terms</label>
              <FullLabelSelect value={form.payment_terms} onChange={(e) => setForm((p) => ({ ...p, payment_terms: e.target.value, due_date: calcDueDate(e.target.value, p.issue_date) }))}
                aria-label="Payment terms"
                className="block w-full rounded-lg border border-slate-200 px-3 py-2.5 text-sm transition-colors focus:border-brand-300 focus:outline-none focus:ring-2 focus:ring-brand/30">
                {PAYMENT_TERMS.map((t) => <option key={t.value} value={t.value}>{t.label}</option>)}
              </FullLabelSelect>
            </div>
            <div>
              <label className="block text-xs font-medium text-slate-600 mb-1">PO Number</label>
              <input type="text" value={form.po_number} onChange={(e) => setForm((p) => ({ ...p, po_number: e.target.value }))}
                placeholder="Optional" aria-label="PO number"
                className="block w-full rounded-lg border border-slate-200 px-3 py-2.5 text-sm transition-colors focus:border-brand-300 focus:outline-none focus:ring-2 focus:ring-brand/30" />
            </div>
          </div>
          <div>
            <label className="block text-xs font-medium text-slate-600 mb-1">Notes</label>
            <textarea value={form.notes} onChange={(e) => setForm((p) => ({ ...p, notes: e.target.value }))}
              rows={3} placeholder="Additional notes or terms..." aria-label="Notes"
              className="block w-full rounded-lg border border-slate-200 px-3 py-2 text-sm transition-colors focus:border-brand-300 focus:outline-none focus:ring-2 focus:ring-brand/30" />
          </div>
        </div>
      );
      case 3: return (
        <div className="space-y-4">
          <div className="flex items-center justify-end">
            <button type="button" onClick={() => setShowBulkPicker(true)}
              className="inline-flex items-center gap-1.5 px-3 py-2 rounded-lg border border-brand-200 text-brand-700 bg-brand-50 text-sm font-medium hover:bg-brand-100 transition-colors">
              <Package size={16} /> Add Products / Services
            </button>
          </div>
          {exchangeRateError && (
            <div className="p-3 bg-red-50 border border-red-200 rounded-xl text-red-700 text-sm flex items-start gap-2">
              <AlertCircle size={16} className="mt-0.5 shrink-0" />
              <span>{exchangeRateError}</span>
              <button type="button" onClick={() => setExchangeRateError(null)} aria-label="Dismiss exchange rate error" className="ml-auto shrink-0 text-red-400 hover:text-red-600">
                <X size={14} />
              </button>
            </div>
          )}
          <ProductSelector
            onSelectionChange={setSelectedProducts}
            onAddSelected={handleAddSelectedProducts}
            onQuickAdd={handleBulkPickerAdd}
            fetchProducts={(params) => productApi.list(params)}
            fetchProductById={(id) => productApi.get(id)}
            fetchCategories={(params) => productApi.listCategories(params)}
            formatPrice={(p) => fmtCurrency(catalogUnitPrice(p), "\u2014", p.currency || orgSettings?.default_currency || "")}
            multiSelect={true}
            selectedProducts={selectedProducts}
            invoiceCurrency={form.currency}
            placeholder="Search products to add..."
          />
          <BulkProductPickerModal
            open={showBulkPicker}
            onClose={() => setShowBulkPicker(false)}
            fetchProducts={(params) => productApi.list(params)}
            fetchCategories={(params) => productApi.listCategories(params)}
            onAddSelected={handleBulkPickerAdd}
            formatPrice={(p) => fmtCurrency(catalogUnitPrice(p), "—", p.currency || orgSettings?.default_currency || "")}
            invoiceCurrency={form.currency}
          />
          {addingProducts && (
            <p className="text-xs text-slate-500 flex items-center gap-1.5">
              <Loader2 size={12} className="animate-spin" /> Adding selected products\u2026
            </p>
          )}
          {mergeNotice && (
            <p role="status" className="flex items-start gap-2 rounded-xl border border-brand-100 bg-brand-50/60 p-3 text-sm text-brand-800">
              <CheckCircle size={16} className="mt-0.5 shrink-0" aria-hidden="true" /> {mergeNotice}
            </p>
          )}
          <div className="space-y-3">
            {lineItems.map((item, idx) => (
              <div key={idx} className="bg-slate-50 rounded-xl p-4 border border-slate-100 space-y-3">
                <div className="flex items-center justify-between">
                  <span className="text-xs font-semibold text-slate-500">Item #{idx + 1}</span>
                  <div className="flex items-center gap-1">
                    <button onClick={() => duplicateLineItem(idx)} className="p-1 rounded hover:bg-slate-200 text-slate-500 hover:text-slate-600" title="Duplicate" aria-label={`Duplicate item ${idx + 1}`}>
                      <Copy size={14} />
                    </button>
                    <button onClick={() => removeLineItem(idx)} className="p-1 rounded hover:bg-red-100 text-slate-500 hover:text-red-600" title="Remove" aria-label={`Remove item ${idx + 1}`}>
                      <Trash2 size={14} />
                    </button>
                  </div>
                </div>
                <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                  <div className="sm:col-span-2">
                    <label className="block text-xs font-medium text-slate-600 mb-1">Description *</label>
                    <input type="text" value={item.description} onChange={(e) => updateLineItem(idx, "description", e.target.value)}
                      placeholder="Product or service description" aria-label={`Description for item ${idx + 1}`}
                      className="block w-full rounded-lg border border-slate-200 px-3 py-2 text-sm transition-colors focus:border-brand-300 focus:outline-none focus:ring-2 focus:ring-brand/30" />
                  </div>
                  <div>
                    <label className="block text-xs font-medium text-slate-600 mb-1">Quantity</label>
                    <input type="number" min="0" step="0.01" value={item.quantity}
                      onChange={(e) => updateLineItem(idx, "quantity", e.target.value)}
                      aria-label={`Quantity for item ${idx + 1}`}
                      aria-invalid={lineItemFieldErrors(item).quantity ? true : undefined}
                      aria-describedby={lineItemFieldErrors(item).quantity ? `qty-error-${idx}` : undefined}
                      onKeyDown={blockSignKeys}
                      className={`block w-full rounded-lg border px-3 py-2 text-sm transition-colors focus:border-brand-300 focus:outline-none focus:ring-2 focus:ring-brand/30 ${lineItemFieldErrors(item).quantity ? "border-red-300" : "border-slate-200"}`} />
                    {lineItemFieldErrors(item).quantity && (
                      <p id={`qty-error-${idx}`} role="alert" className="text-xs text-red-600 mt-1">{lineItemFieldErrors(item).quantity}</p>
                    )}
                  </div>
                  <div>
                    <label className="block text-xs font-medium text-slate-600 mb-1">Unit Price</label>
                    {item.available_plans?.length > 1 && (
                      <FullLabelSelect value={item.pricing_plan_id || ""} onChange={(e) => changeLinePlan(idx, e.target.value)}
                        aria-label={`Pricing plan for item ${idx + 1}`}
                        className="mb-1 block w-full rounded-lg border border-slate-200 px-2 py-1 text-xs">
                        {item.available_plans.map((pl) => (
                          <option key={pl.pricing_plan_id} value={pl.pricing_plan_id}>
                            {pl.name} ({pl.pricing_model}) — {Number(pl.line_total).toFixed(2)}
                          </option>
                        ))}
                      </FullLabelSelect>
                    )}
                    <input type="number" min="0" step={currencyStep(form.currency)} value={item.unit_price}
                      onChange={(e) => updateLineItem(idx, "unit_price", e.target.value)}
                      aria-label={`Unit price for item ${idx + 1}`}
                      aria-invalid={lineItemFieldErrors(item).unit_price || isUnpricedProductLine(item) ? true : undefined}
                      aria-describedby={lineItemFieldErrors(item).unit_price ? `unit-price-error-${idx}` : isUnpricedProductLine(item) ? `unit-price-missing-${idx}` : undefined}
                      onKeyDown={blockSignKeys}
                      className={`block w-full rounded-lg border px-3 py-2 text-sm transition-colors focus:border-brand-300 focus:outline-none focus:ring-2 focus:ring-brand/30 ${lineItemFieldErrors(item).unit_price || isUnpricedProductLine(item) ? "border-red-300" : "border-slate-200"}`} />
                    {lineItemFieldErrors(item).unit_price ? (
                      <p id={`unit-price-error-${idx}`} role="alert" className="text-xs text-red-600 mt-1">{lineItemFieldErrors(item).unit_price}</p>
                    ) : isUnpricedProductLine(item) && (
                      <p id={`unit-price-missing-${idx}`} className="text-xs text-red-600 mt-1">
                        No price is configured for this product. Enter a unit price.
                      </p>
                    )}
                  </div>
                  <div>
                    <label className="block text-xs font-medium text-slate-600 mb-1">Discount %</label>
                    <input type="number" min="0" max="100" step="0.01" value={item.discount_percentage}
                      onChange={(e) => updateLineItem(idx, "discount_percentage", e.target.value)}
                      aria-label={`Discount for item ${idx + 1}`}
                      aria-invalid={lineItemFieldErrors(item).discount_percentage ? true : undefined}
                      aria-describedby={lineItemFieldErrors(item).discount_percentage ? `discount-error-${idx}` : undefined}
                      onKeyDown={blockSignKeys}
                      className={`block w-full rounded-lg border px-3 py-2 text-sm transition-colors focus:border-brand-300 focus:outline-none focus:ring-2 focus:ring-brand/30 ${lineItemFieldErrors(item).discount_percentage ? "border-red-300" : "border-slate-200"}`} />
                    {lineItemFieldErrors(item).discount_percentage && (
                      <p id={`discount-error-${idx}`} role="alert" className="text-xs text-red-600 mt-1">{lineItemFieldErrors(item).discount_percentage}</p>
                    )}
                  </div>
                  {governed ? (
                  <div>
                    <span className="block text-xs font-medium text-slate-600 mb-1">{taxWord}</span>
                    <p className="py-2 text-sm text-slate-600" data-testid={`governed-line-vat-${idx}`}>{taxEstimate.lineAt(idx)
                      ? `${rateText(taxEstimate.lineAt(idx).rate)} · ${formatDisplayCurrency(taxEstimate.lineAt(idx).tax_amount)} (estimate)`
                      : `${taxWord} is worked out automatically`}
                      {taxEstimate.lineAt(idx)?.why && <span className="block text-xs text-slate-600" data-testid={`line-why-${idx}`}>{taxEstimate.lineAt(idx).why}</span>}</p>
                  </div>
                  ) : (
                  <div>
                    <label className="block text-xs font-medium text-slate-600 mb-1">Tax %</label>
                    <input type="number" min="0" max="100" step="0.000001" value={item.tax_percentage}
                      onChange={(e) => updateLineItem(idx, "tax_percentage", e.target.value)}
                      aria-label={`Tax for item ${idx + 1}`}
                      aria-invalid={lineItemFieldErrors(item).tax_percentage ? true : undefined}
                      aria-describedby={lineItemFieldErrors(item).tax_percentage ? `tax-error-${idx}` : undefined}
                      onKeyDown={blockSignKeys}
                      className={`block w-full rounded-lg border px-3 py-2 text-sm transition-colors focus:border-brand-300 focus:outline-none focus:ring-2 focus:ring-brand/30 ${lineItemFieldErrors(item).tax_percentage ? "border-red-300" : "border-slate-200"}`} />
                    {lineItemFieldErrors(item).tax_percentage && (
                      <p id={`tax-error-${idx}`} role="alert" className="text-xs text-red-600 mt-1">{lineItemFieldErrors(item).tax_percentage}</p>
                    )}
                  </div>
                  )}
                </div>
                {item.product_type === "retainer" && (
                  <div className="grid grid-cols-1 sm:grid-cols-3 gap-3 mt-2 p-2.5 bg-amber-50 border border-amber-200 rounded-lg">
                    <div>
                      <label className="block text-xs font-medium text-amber-700 mb-1">Billing Period</label>
                      <FullLabelSelect value={item.billing_period || "monthly"} onChange={(e) => updateLineItem(idx, "billing_period", e.target.value)} aria-label={`Billing period for item ${idx + 1}`}
                        className="block w-full rounded-lg border border-amber-300 px-3 py-2 text-sm transition-colors focus:border-brand-300 focus:outline-none focus:ring-2 focus:ring-brand/30 bg-white">
                        <option value="monthly">Monthly</option>
                        <option value="quarterly">Quarterly</option>
                        <option value="semi_annual">Semi-Annual</option>
                        <option value="annual">Annual</option>
                        <option value="one_time">One-Time</option>
                      </FullLabelSelect>
                    </div>
                  </div>
                )}
                {item.product_type === "subscription" && (
                  <div className="mt-2 p-2.5 bg-emerald-50 border border-emerald-200 rounded-lg">
                    <label className="block text-xs font-medium text-emerald-700 mb-1">Billing Cycle</label>
                    <FullLabelSelect value={item.billing_period || "monthly"} onChange={(e) => updateLineItem(idx, "billing_period", e.target.value)} aria-label={`Billing cycle for item ${idx + 1}`}
                      className="block w-full rounded-lg border border-emerald-300 px-3 py-2 text-sm transition-colors focus:border-brand-300 focus:outline-none focus:ring-2 focus:ring-brand/30 bg-white sm:w-1/3">
                      <option value="monthly">Monthly</option>
                      <option value="quarterly">Quarterly</option>
                      <option value="semi_annual">Semi-Annual</option>
                      <option value="annual">Annual</option>
                    </FullLabelSelect>
                  </div>
                )}
                <div className="text-right">
                  <span className="text-sm font-semibold text-slate-700">Amount: {formatDisplayCurrency(lineAmount(item, idx))}</span>
                  {!governed && Number(item.tax_percentage) > 0 && (
                    <span className="block text-xs text-brand-600 mt-0.5">incl. {item.tax_percentage}% tax ({formatDisplayCurrency(withLineFinancials(item).tax_amount)})</span>
                  )}
                  {item.original_currency && item.invoice_currency && item.original_currency !== item.invoice_currency && item.exchange_rate && (
                    <span className="block text-xs text-amber-600 mt-1 p-1.5 bg-amber-50 rounded">
                      {item.original_currency} {fmtCurrency(item.original_amount, "\u2014", item.original_currency)} × {Number(item.exchange_rate).toFixed(4)} = {formatDisplayCurrency(item.unit_price)}
                    </span>
                  )}
                </div>
              </div>
            ))}
            <button onClick={addLineItem}
              className="w-full py-3 border-2 border-dashed border-slate-300 rounded-xl text-sm font-medium text-slate-600 hover:border-brand-300 hover:text-brand-600 transition-colors flex items-center justify-center gap-2">
              <Plus size={16} /> Add Line Item
            </button>
          </div>
          {governed
            ? <GovernedTaxNote lines={lineItems} taxWord={taxWord} estimated={taxEstimate.status === "estimated"} />
            : manualTax && <TaxReadinessWarning currency={form.currency} lines={lineItems.filter((i) => i.description || i.product_id)} />}
          {mixed ? <p role="alert" data-testid="mixed-prices" className="rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-800">{mixed}</p>
            : <EstimateHeld estimate={taxEstimate} taxWord={taxWord} />}
          <CreditLimitWarning customerId={form.customer_id} amount={taxEstimate.totals ? Number(taxEstimate.totals.total_amount) : totals.grandTotal} currency={form.currency} documentLabel="invoice" />
          {lineItems.length > 0 && (
            <div className="bg-brand-50/40 border border-brand-100 rounded-xl p-4 space-y-1.5" aria-live="polite" aria-label="Invoice running totals">
              {!governed && <div className="flex justify-between text-sm"><span className="text-slate-600">Subtotal</span><span className="font-medium">{formatDisplayCurrency(totals.subtotal)}</span></div>}
              {!governed && Number(totals.discount) > 0 && <div className="flex justify-between text-sm"><span className="text-slate-600">Discount</span><span className={`font-medium ${Number(totals.discount) > 0 ? "text-red-600" : "text-slate-800"}`}>{deductionSign(totals.discount)}{formatDisplayCurrency(totals.discount)}</span></div>}
              {!governed && Number(totals.tax) > 0 && <div className="flex justify-between text-sm"><span className="text-slate-600">Tax</span><span className="font-medium">{formatDisplayCurrency(totals.tax)}</span></div>}
              {Number(totals.shipping) > 0 && <div className="flex justify-between text-sm"><span className="text-slate-600">Shipping</span><span className="font-medium">{formatDisplayCurrency(totals.shipping)}</span></div>}
              {governed ? estimateTotals() : (
              <div className="flex justify-between text-base font-bold border-t border-brand-200 pt-1.5">
                <span className="text-slate-700">Total</span>
                <span className="text-brand-600">{formatDisplayCurrency(totals.grandTotal)}</span>
              </div>
              )}
            </div>
          )}
        </div>
      );
      case 4: {
        const warning = getJurisdictionWarning();
        return (
          <div className="space-y-4">
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
              {governed ? (
                // D2: a governed company has no manual tax-rate choice; the rate comes from the approved rules.
                <div data-testid="governed-tax-rate-note">
                  <p className="block text-xs font-medium text-slate-600 mb-1">{taxWord}</p>
                  <p className="text-sm text-slate-700">Worked out automatically from each product's tax code and the customer's tax address. No rate to choose.</p>
                </div>
              ) : (
              <div>
                <label className="block text-xs font-medium text-slate-600 mb-1">
                  Tax Rate {form.currency && <span className="text-brand-600">({form.currency})</span>}
                </label>
                {taxRates.length === 0 && (
                  <p className="text-xs text-amber-600 mb-1">
                    No {form.currency || ""} tax rates found. Create one in Billing &gt; Tax Settings.
                  </p>
                )}
                <FullLabelSelect value={selectedTaxRate.id || ""}
                  onChange={(e) => {
                    const tr = taxRates.find((r) => r.id === Number(e.target.value));
                    const rate = tr ? parseTaxRatePercent(tr.rate) : 0;
                    setTaxRateSelectionMode("MANUAL");
                    setSelectedTaxRate(tr ? { id: tr.id, name: tr.name, rate } : { id: null, name: "", rate: 0 });
                    setLineItems((prev) => applyTaxPercentToLines(prev, rate));
                  }}
                  aria-label="Tax rate"
                  className="block w-full rounded-lg border border-slate-200 px-3 py-2.5 text-sm transition-colors focus:border-brand-300 focus:outline-none focus:ring-2 focus:ring-brand/30">
                  <option value="">No tax</option>
                  {taxRates.map((tr) => {
                    const label = tr.tax_type_label ? ` [${tr.tax_type_label}]` : "";
                    return <option key={tr.id} value={tr.id}>{tr.name}{label} ({formatTaxRatePercent(tr.rate)})</option>;
                  })}
                </FullLabelSelect>
                {selectedTaxRate.id && selectedTaxRate.name && (
                  <p className="text-xs text-slate-500 mt-1">
                    Selected: {selectedTaxRate.name} at {formatTaxRatePercent(selectedTaxRate.rate)}
                  </p>
                )}
                {warning && (
                  <div className="mt-2 flex items-start gap-1.5 p-2 bg-amber-50 border border-amber-200 rounded-lg text-amber-800 text-xs" title={warning.tooltip}>
                    <AlertCircle size={14} className="mt-0.5 flex-shrink-0" />
                    <span>{warning.text}</span>
                  </div>
                )}
              </div>
              )}
            <div>
              <label className="block text-xs font-medium text-slate-600 mb-1">Discount %</label>
              <input type="number" min="0" max="100" step="0.01" value={form.discount_percentage}
                onChange={(e) => setForm((p) => ({ ...p, discount_percentage: Number(e.target.value) }))}
                aria-label="Global discount"
                className="block w-full rounded-lg border border-slate-200 px-3 py-2.5 text-sm transition-colors focus:border-brand-300 focus:outline-none focus:ring-2 focus:ring-brand/30" />
            </div>
            <div>
              <label className="block text-xs font-medium text-slate-600 mb-1">Shipping Amount</label>
              <input type="number" min="0" step={currencyStep(form.currency)} value={shippingAmount}
                onChange={(e) => setShippingAmount(Number(e.target.value))}
                aria-label="Shipping amount" aria-invalid={Boolean(shippingDecimalsError)}
                className="block w-full rounded-lg border border-slate-200 px-3 py-2.5 text-sm transition-colors focus:border-brand-300 focus:outline-none focus:ring-2 focus:ring-brand/30" />
              {shippingDecimalsError && <p className="mt-1 text-xs text-red-600" role="alert">{shippingDecimalsError}</p>}
            </div>
            <div>
              <label className="block text-xs font-medium text-slate-600 mb-1">Round Off</label>
              <input type="number" step={amountInputProps(invoiceCurrency).step} value={roundOff}
                onChange={(e) => setRoundOff(Number(e.target.value))}
                aria-label="Round off" aria-invalid={Boolean(roundOffDecimalsError)}
                className="block w-full rounded-lg border border-slate-200 px-3 py-2.5 text-sm transition-colors focus:border-brand-300 focus:outline-none focus:ring-2 focus:ring-brand/30" />
              {roundOffDecimalsError && <p className="mt-1 text-xs text-red-600" role="alert">{roundOffDecimalsError}</p>}
            </div>
          </div>
          <div className="bg-slate-50 rounded-xl p-4 border border-slate-100 space-y-2">
            {!governed && <div className="flex justify-between text-sm"><span className="text-slate-600">Subtotal</span><span className="font-medium">{formatDisplayCurrency(totals.subtotal)}</span></div>}
            {!governed && <div className="flex justify-between text-sm"><span className="text-slate-600">Discount</span><span className={`font-medium ${Number(totals.discount) > 0 ? "text-red-600" : "text-slate-800"}`}>{deductionSign(totals.discount)}{formatDisplayCurrency(totals.discount)}</span></div>}
            {!governed && <div className="flex justify-between text-sm"><span className="text-slate-600">Tax</span><span className="font-medium">{formatDisplayCurrency(totals.tax)}</span></div>}
            <div className="flex justify-between text-sm"><span className="text-slate-600">Shipping</span><span className="font-medium">{formatDisplayCurrency(totals.shipping)}</span></div>
            <div className="flex justify-between text-sm"><span className="text-slate-600">Round Off</span><span className="font-medium">{formatDisplayCurrency(totals.roundOff)}</span></div>
            {governed ? estimateTotals({ totalClass: "text-lg" })
              : <div className="border-t border-slate-300 pt-2 flex justify-between"><span className="font-bold text-slate-800">Grand Total</span><span className="font-bold text-lg text-brand-600">{formatDisplayCurrency(totals.grandTotal)}</span></div>}
          </div>
          <EstimateHeld estimate={taxEstimate} taxWord={taxWord} />
        </div>
      );
      }
      case 5: return (
        <div className="space-y-6">
          <IssueWarnings items={issueWarnings} />
          {orgSettings && !hasExchangeRates && (
            <div className="p-3 rounded-lg bg-amber-50 border border-amber-200 text-xs text-amber-700 flex items-center gap-2">
              <AlertCircle size={14} className="shrink-0" />
              <span>Exchange rates are not configured. Currency conversion is disabled. Configure rates in Billing Settings &gt; General &gt; Exchange Rates.</span>
            </div>
          )}
          {governed && <GovernedTaxNote lines={lineItems} taxWord={taxWord} estimated={taxEstimate.status === "estimated"} />}
          <EstimateHeld estimate={taxEstimate} taxWord={taxWord} />
          {manualTax && orgSettings && !orgSettings.default_tax_rate_id && !selectedTaxRate.id && (
            <div className="p-3 rounded-lg bg-amber-50 border border-amber-200 text-xs text-amber-700 flex items-center gap-2">
              <AlertCircle size={14} className="shrink-0" />
              <span>No default tax rate configured. Set one in Billing Settings &gt; Tax.</span>
            </div>
          )}
          {manualTax && taxRates.length === 0 && (
            <div className="p-3 rounded-lg bg-amber-50 border border-amber-200 text-xs text-amber-700 flex items-center gap-2">
              <AlertCircle size={14} className="shrink-0" />
              <span>No {form.currency || ""} tax rates available. Create one in Billing &gt; Tax Settings.</span>
            </div>
          )}
          {!governed && selectedTaxRate.id && selectedTaxRate.name && (
            <div className="p-3 rounded-lg bg-brand-50 border border-brand-200 text-xs text-brand-700 flex items-center gap-2">
              <CheckCircle size={14} className="shrink-0" />
              <span>Tax: <strong>{selectedTaxRate.name}</strong> at <strong>{formatTaxRatePercent(selectedTaxRate.rate)}</strong> for <strong>{form.currency}</strong></span>
            </div>
          )}
          <div className="bg-slate-50 rounded-xl p-4 border border-slate-100">
            <h4 className="text-sm font-semibold text-slate-700 mb-3">{singular}</h4>
            <div className="grid grid-cols-2 gap-2 text-sm">
              <div><span className="text-slate-500">Name:</span> <span className="font-medium">{form.customer_name}</span></div>
              <div><span className="text-slate-500">Currency:</span> <span className="font-medium">{form.currency}</span></div>
              <div className="col-span-2"><span className="text-slate-500">Billing:</span> <span className="text-slate-700">{form.billing_address || "—"}</span></div>
            </div>
          </div>
          <div className="bg-slate-50 rounded-xl p-4 border border-slate-100">
            <h4 className="text-sm font-semibold text-slate-700 mb-3">Invoice Details</h4>
            <div className="grid grid-cols-2 gap-2 text-sm">
              <div>
                <span className="text-slate-500">Number:</span>
                <span className="font-medium font-mono text-brand-600">
                  {form.invoice_number || (orgSettings?.auto_generate_invoice_number ? "Auto-generated on save" : "—")}
                </span>
              </div>
              <div><span className="text-slate-500">Date:</span> <span className="font-medium">{form.issue_date}</span></div>
              <div><span className="text-slate-500">Due:</span> <span className="font-medium">{form.due_date}</span></div>
              <div><span className="text-slate-500">Terms:</span> <span className="font-medium">{form.payment_terms?.replace(/_/g, " ")}</span></div>
              <div><span className="text-slate-500">PO:</span> <span className="font-medium">{form.po_number || "—"}</span></div>
              <div><span className="text-slate-500">Discount:</span> <span className="font-medium">{form.discount_percentage || 0}%</span></div>
            </div>
          </div>
          <div className="bg-slate-50 rounded-xl p-4 border border-slate-100">
            <h4 className="text-sm font-semibold text-slate-700 mb-3">Line Items ({lineItems.length})</h4>
            <div className="space-y-2">
              {lineItems.map((item, idx) => {
                const hasConversion = item.original_currency && item.invoice_currency &&
                                     item.original_currency !== item.invoice_currency &&
                                     item.exchange_rate;
                const itemTax = governed ? 0 : withLineFinancials(item).tax_amount;
                return (
                  <div key={idx} className="flex items-center justify-between text-sm">
                    <div>
                      <span className="text-slate-700">{item.description || `Item ${idx + 1}`}</span>
                      {!governed && Number(item.tax_percentage) > 0 && (
                        <span className="text-xs text-brand-600 ml-2">({item.tax_percentage}% tax)</span>
                      )}
                      <span className="block text-xs text-slate-500">{Number(item.quantity)} × {formatDisplayCurrency(item.unit_price)}</span>
                    </div>
                    <div className="text-right">
                      <span className="font-medium">{formatDisplayCurrency(lineAmount(item, idx))}</span>
                      {Number(itemTax) > 0 && (
                        <span className="block text-xs text-slate-500">tax: {formatDisplayCurrency(itemTax)}</span>
                      )}
                      {governed && (
                        <span className="block text-xs text-slate-500" data-testid={`review-line-vat-${idx}`}>
                          {taxEstimate.lineAt(idx)
                            ? `${taxWord} ${rateText(taxEstimate.lineAt(idx).rate)}: ${formatDisplayCurrency(taxEstimate.lineAt(idx).tax_amount)} (estimate)`
                            : `${taxWord}: ${estimateMessage(taxEstimate).toLowerCase()}`}
                          {taxEstimate.lineAt(idx)?.why && <span className="block">{taxEstimate.lineAt(idx).why}</span>}
                        </span>
                      )}
                    </div>
                  </div>
                );
              })}
            </div>
            {lineItems.some(item => item.original_currency && item.invoice_currency &&
                                     item.original_currency !== item.invoice_currency &&
                                     item.exchange_rate) && (
              <div className="mt-3 pt-3 border-t border-slate-300">
                <p className="text-xs font-medium text-slate-500 uppercase tracking-wider mb-2">Currency Conversion</p>
                <div className="space-y-1 text-xs">
                  {lineItems.map((item, idx) => {
                    if (item.original_currency && item.invoice_currency &&
                        item.original_currency !== item.invoice_currency &&
                        item.exchange_rate) {
                      return (
                        <div key={idx} className="p-2 bg-amber-50 rounded text-amber-800">
                          <span className="font-medium">{item.description || `Item ${idx + 1}`}</span>:
                          {item.original_currency} {formatDisplayCurrency(item.original_amount)} × {item.exchange_rate} =
                          {item.invoice_currency} {formatDisplayCurrency(item.converted_amount || item.unit_price)}
                        </div>
                      );
                    }
                    return null;
                  })}
                </div>
              </div>
            )}
            <div className="border-t border-slate-300 mt-3 pt-3 space-y-1">
              {!governed && <div className="flex justify-between text-sm"><span className="text-slate-600">Subtotal</span><span>{formatDisplayCurrency(totals.subtotal)}</span></div>}
              {!governed && <div className="flex justify-between text-sm"><span className="text-slate-600">Discount</span><span className={`${Number(totals.discount) > 0 ? "text-red-600" : "text-slate-800"}`}>{deductionSign(totals.discount)}{formatDisplayCurrency(totals.discount)}</span></div>}
              {!governed && <div className="flex justify-between text-sm"><span className="text-slate-600">Tax</span><span>{formatDisplayCurrency(totals.tax)}</span></div>}
              <div className="flex justify-between text-sm"><span className="text-slate-600">Shipping</span><span>{formatDisplayCurrency(totals.shipping)}</span></div>
              {governed ? estimateTotals({ totalClass: "text-lg" })
                : <div className="flex justify-between font-bold text-lg"><span>Grand Total</span><span className="text-brand-600">{formatDisplayCurrency(totals.grandTotal)}</span></div>}
            </div>
          </div>
        </div>
      );
      case 6: return (
        <div className="space-y-3">
        <EstimateHeld estimate={taxEstimate} taxWord={taxWord} />
        <InvoicePDFPreview
          form={form}
          lineItems={lineItems}
          totals={totals}
          orgSettings={orgSettings}
          seller={sellerEntity}
          governed={governed}
          estimate={taxEstimate}
          customerName={form.customer_name}
          billingAddress={form.billing_address}
          shippingAddress={form.shipping_address}
        />
        </div>
      );
      case 7: return (
        <div className="space-y-4">
          <IssueWarnings items={issueWarnings} />
          <div className="bg-slate-50 rounded-xl p-6 border border-slate-100 text-center">
            <Receipt size={48} className="mx-auto text-brand-300 mb-4" />
            <h3 className="text-lg font-bold text-slate-800">Ready to Save</h3>
            <p className="text-sm text-slate-500 mt-1">Review complete. Save or send it with the buttons at the bottom.</p>
            {saveProgress && (
              <div className="mx-auto mt-5 flex max-w-md items-start gap-3 rounded-xl border border-brand-100 bg-white px-4 py-3 text-left shadow-sm" role="status" aria-live="polite">
                <Loader2 className="mt-0.5 h-4 w-4 shrink-0 animate-spin text-brand-500" />
                <div className="min-w-0">
                  <p className="text-sm font-semibold text-slate-800">{saveProgress.label}</p>
                  {saveProgress.detail && <p className="mt-0.5 text-xs text-slate-500">{saveProgress.detail}</p>}
                </div>
              </div>
            )}
          </div>
        </div>
      );
      default: return null;
    }
  };

  return (
    <div className="saas-page space-y-6">
      {/* Phones: sticky back / title / step bar (the page header scrolls away). */}
      <FormPageBar
        title="Create Invoice"
        onBack={() => navigate("/billing/invoices")}
        backLabel="Back to invoices"
        step={step}
        totalSteps={WIZARD_STEPS.length}
      />
      {/* From sm up the full header shows; on phones the sticky bar above replaces it. */}
      <div className="max-sm:hidden">
        <PageHeader
          crumbs={[{ label: "Billing", href: "/billing" }, { label: "Invoices", href: "/billing/invoices" }, { label: "Create Invoice" }]}
          title="Create Invoice"
          description={WIZARD_STEPS[step - 1]?.description}
          icon={Receipt}
          meta={<span className="text-xs font-medium text-slate-500">Step {step} of {WIZARD_STEPS.length}</span>}
        />
      </div>

      {draftAvailable && (
        <div className="flex flex-wrap items-center gap-x-2 gap-y-1 rounded-xl border border-brand-200 bg-brand-50 px-4 py-3 text-sm text-brand-800" role="status">
          <Clock size={15} className="shrink-0 text-brand-500" />
          <span>
            <strong>Unsaved draft found</strong>
            {draftAvailable.customerName ? <> for <strong>{draftAvailable.customerName}</strong></> : null}
            {draftAvailable.lineCount > 0 ? <> with {draftAvailable.lineCount} line item{draftAvailable.lineCount > 1 ? "s" : ""}</> : null}
            {draftAvailable.step && draftAvailable.step > 1 ? <> (step {draftAvailable.step})</> : null}
            {" "}— pick up where you left off.
          </span>
          <div className="ml-auto flex items-center gap-3">
            <button type="button" onClick={discardDraft} className="text-xs font-medium text-slate-500 underline hover:text-slate-700">
              Discard
            </button>
            <Button size="sm" variant="primary" onClick={restoreDraft}>
              Resume draft
            </Button>
          </div>
        </div>
      )}

      <div className="rounded-3xl border border-slate-200 bg-white p-6 card-shadow">
        <Stepper
          steps={WIZARD_STEPS.map((s) => ({ key: s.id, label: s.label }))}
          current={step - 1}
          onSelect={(idx) => {
            const target = idx + 1;
            // Jumping ahead must not skip the checks Next would have run.
            for (let s = step; s < target; s += 1) {
              const err = validateStep(s);
              if (err) { setStep(s); setFormError(err); return; }
            }
            setFormError(null);
            setStep(target);
          }}
        />
      </div>

      {formError && (
        <div className="p-3 rounded-lg bg-red-50 border border-red-200 text-sm text-red-700 flex items-center gap-2" role="alert">
          <AlertCircle className="h-4 w-4 shrink-0" /> {formError}
        </div>
      )}
      {limitError ? (
        <SubscriptionLimitReached error={limitError} terminology={{ singular, plural }} onClose={() => setLimitError(null)} />
      ) : error && (
        <div className="p-3 rounded-lg bg-red-50 border border-red-200 text-sm text-red-700 flex items-center gap-2" role="alert">
          <AlertCircle className="h-4 w-4 shrink-0" /> {error}
        </div>
      )}

      {step <= 3 && <RequiredNote />}
      <div className={FORM_SECTION_DENSE}>{renderStepContent()}</div>

      {/* Step actions stay pinned at the bottom of the screen while the step scrolls. */}
      <StickyFooter contentClassName="mx-auto flex max-w-6xl items-center gap-2 sm:gap-3">
        <Button variant="secondary" icon={ChevronLeft} onClick={handlePrev} disabled={step === 1 || saving || navigating} className="max-sm:min-h-11" aria-label="Back">
          <span className="max-sm:sr-only">Back</span>
        </Button>
        <div className="ml-auto flex items-center gap-2 sm:gap-3">
          {step < 7 ? (
            <Button variant="primary" onClick={handleNext} disabled={saving || navigating} className="max-sm:min-h-11">
              Next <ChevronRight size={16} />
            </Button>
          ) : (
            <>
              <Button variant="secondary" icon={FileText} loading={savingAction === "save"} onClick={handleSave} disabled={saving || navigating} className="max-sm:min-h-11">
                {savingAction === "save" ? "Saving..." : orgSettings.draft_behaviour === "auto_finalize" ? "Save & Issue" : "Save"}
              </Button>
              <Button variant="primary" icon={Send} loading={savingAction === "send"} onClick={handleSaveAndSend} disabled={saving || navigating} className="max-sm:min-h-11">
                {savingAction === "send" ? "Sending..." : "Save & Send"}
              </Button>
            </>
          )}
        </div>
      </StickyFooter>
    </div>
  );
}
