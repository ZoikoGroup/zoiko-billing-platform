import React, { useState, useEffect, useCallback, useRef, useMemo } from "react";

import { Save, RefreshCw, AlertCircle, CheckCircle, Check, Settings2,
  Building2, Globe, FileText, Receipt, Wallet, Percent,
  Bell, Shield, RotateCcw, MapPin, CreditCard,
  BadgePercent, Activity, ChevronDown, X, Search, Info,
  ArrowRight, Zap, Mail, Eye, Server, Hash, DollarSign,
  Thermometer, FileJson, Gauge, CalendarRange, Coins, CalendarClock } from "lucide-react"
import { settingsApi } from "../../../service/billingService";
import LogoField from "../utils/LogoField";
import { invalidateGlobalBillingConfig } from "../../../service/billingConfigCache";
import { SHARED_SETTINGS } from "../../../service/companyDetailsService";
import { invalidateOrganizationDetailsCache } from "../../../service/orgAdminService";
import CompanyDetails from "../../../components/CompanyDetails";
import { setOrgClock } from "../utils/DateRangeContext";
import {
  formatCurrency, getCurrencySelectOptions, amountDecimalsError, amountInputProps,
} from "../../../utils/currency";
import { formatNumber, getEffectiveLocale } from "../../../utils/locale";
import { formatLastUpdated, DashboardHeader, ErrorState } from "../../../components/billing-shared";
import useLatestRequest from "../utils/useLatestRequest";
import { KpiGrid, KpiCard } from "../utils/KpiGrid";
import { SettingsSaveBar, OverflowMenu, DataTable, useUnsavedChangesGuard } from "../../../components/billing-ui";
import useMediaQuery, { BELOW_SM } from "../../../hooks/useMediaQuery";
import { formatDisplayDate, formatDisplayDateTime, parseInstant } from "../../../utils/billing-helpers";
import { countryCodeOf, postcodeField, postcodeWarning } from "../../../utils/addressHelp";
import { numberProblems, settingsNumbers } from "../../../utils/companyNumbers";
import TestNumberNote from "../../../components/TestNumberNote";
import useCapabilities from "../../../hooks/useCapabilities";
import { phoneInput, phoneProblem } from "../../../utils/phone-rules";

const TABS = [
  { id: "general", label: "General", icon: Building2 },
  { id: "invoicing", label: "Invoicing", icon: FileText },
  { id: "payments", label: "Payments", icon: Wallet },
  { id: "tax", label: "Tax", icon: Receipt },
  { id: "dunning", label: "Collections", icon: AlertCircle },
  { id: "notifications", label: "Notifications", icon: Bell },
  { id: "advanced", label: "Advanced", icon: Shield },
  { id: "administration", label: "Administration", icon: Server },
];

const CURRENCY_OPTIONS_WITH_INFO = getCurrencySelectOptions();
// The timezones System Health accepts (the same list the validator checks against).
const TIMEZONE_OPTIONS = ["UTC", "US/Eastern", "US/Central", "US/Pacific", "America/New_York", "America/Chicago", "America/Denver",
  "America/Los_Angeles", "America/Sao_Paulo", "Europe/London", "Europe/Paris", "Europe/Berlin", "Africa/Cairo", "Africa/Johannesburg",
  "Asia/Dubai", "Asia/Kolkata", "Asia/Singapore", "Asia/Shanghai", "Asia/Tokyo", "Australia/Sydney", "Pacific/Auckland"];

const FIELD_STATUS = {
  AUTO_CONFIGURED: "auto",
  CUSTOMIZED: "custom",
  SUGGESTED: "suggested",
  NEEDS_REVIEW: "review",
  MISSING: "missing",
  INVALID: "invalid"
};

const defaultForm = {
  company_name: "", billing_email: "", billing_phone: "", website: "", logo_url: "",
  country: "", state: "", city: "", postal_code: "", address_line1: "", address_line2: "",
  support_email: "", short_name: "",
  business_registration_number: "", gst_number: "", vat_number: "", pan_number: "", tin_number: "",
  fiscal_year_start: "01-01", fiscal_year_end: "12-31",
  default_currency: "USD", home_currency: "USD", base_currency: "USD",
  supported_currencies: ["USD"],
  date_format: "DD-MM-YYYY", timezone: "UTC", language: "en",
  currency_precision: 2, currency_symbol_position: "before",

  invoice_prefix: "INV-", invoice_number_format: "PREFIX-{YYYY}-{SEQ}", invoice_sequence_reset: "annually",
  quote_prefix: "QTE-", quote_number_format: "PREFIX-{YYYY}-{SEQ}", quote_sequence_reset: "annually",
  credit_note_prefix: "CN-", credit_note_number_format: "PREFIX-{YYYY}-{SEQ}", credit_note_sequence_reset: "annually",
  refund_prefix: "RF-", refund_number_format: "PREFIX-{YYYY}-{SEQ}", refund_sequence_reset: "annually",
  auto_generate_invoice_number: true,
  invoice_footer: "", invoice_terms: "", invoice_notes: "",
  invoice_logo_url: "", invoice_watermark: "", invoice_template: "standard",
  invoice_pdf_template: "standard", draft_behaviour: "save_as_draft",
  invoice_terms_and_conditions: "",
  show_tax_breakdown: true, show_discount: true, show_shipping: false,
  default_due_days: 30, payment_reminder_days_before: 3,
  late_payment_fee_percentage: 0, late_payment_fee_flat: 0,

  default_payment_terms: "net_30",
  payment_term_options: ["net_30", "net_15", "net_7", "due_on_receipt"],
  supported_payment_methods: ["credit_card", "bank_transfer", "cash", "offline"],
  auto_send_receipts: true,
  exchange_rate_provider: "manual", exchange_rate_auto_update: false,
  rounding_method: "half_up", rounding_precision: 2,

  gateway_stripe_enabled: false, gateway_razorpay_enabled: false,
  gateway_paypal_enabled: true, gateway_cash_enabled: true,
  gateway_bank_transfer_enabled: true, gateway_upi_enabled: false,
  gateway_offline_enabled: true,
  auto_capture_enabled: true,
  grace_period_days: 0, credit_limit: 0,

  tax_calculation_method: "exclusive", default_tax_rate_id: null,
  tax_label: "VAT", tax_number: "", tax_profiles: [],
  is_tax_inclusive_default: false, show_tax_on_invoice: true,
  enable_auto_tax_calculation: false,
  gst_enabled: false, sales_tax_enabled: false, service_tax_enabled: false,
  withholding_tax_enabled: false, reverse_charge_enabled: false, compound_tax_enabled: false,
  tax_rounding_method: "per_line",

  auto_dunning: false, dunning_level_count: 4, dunning_wait_days: 3,
  dunning_action_types: ["email_reminder"],
  enable_escalation_to_collections: false, collections_wait_days: 30,
  dunning_email_template: "",
  reminder_sms_enabled: false, reminder_whatsapp_enabled: false,
  auto_suspend_enabled: false, grace_days: 0,

  enable_revenue_recognition: false,
  revenue_recognition_method: "immediate", revenue_recognition_deferral_days: 0,
  recognized_revenue_method: "accrual", recognition_frequency: "monthly",

  enable_multi_currency: false,

  notification_preferences: {}, email_templates: {}, sms_templates: {},
  notify_invoice_created: true, notify_invoice_sent: true,
  notify_invoice_paid: true, notify_invoice_overdue: true,
  notify_subscription_renewed: true, notify_subscription_cancelled: true,
  notify_payment_failed: true, notify_payment_success: true,
  notify_customer_created: false,

  enable_approval_workflow: false, enable_credit_notes: true,
  enable_discounts: true, enable_retainers: false,
  enable_schedule_invoicing: false, enable_partial_payments: true,
  enable_auto_apply_credits: true,
  enable_quotes: true, enable_contracts: true,
  enable_usage_billing: false, enable_refunds: true,
  enable_audit_logs: true,
  security_settings: {},
  penalty_settings: {}, interest_settings: {}, customer_extra_settings: {},
};

const registrationFieldConfig = (country) => {
  const c = country || "";
  const isPhase = SUPPORTED_PHASE1.includes(c);
  // Default: show all fields
  const defaults = {
    business_registration_number: { show: true, label: "Business Registration Number" },
    gst_number: { show: true, label: "GSTIN" },
    vat_number: { show: true, label: "VAT Number" },
    pan_number: { show: true, label: "PAN Number" },
    tin_number: { show: true, label: "Tax ID / Sales Tax ID" },
  };
  if (!isPhase) return defaults;
  if (c === "India") {
    return {
      business_registration_number: { show: true, label: "CIN / Business Reg. Number" },
      gst_number: { show: true, label: "GSTIN" },
      vat_number: { show: false, label: "VAT Number" },
      pan_number: { show: true, label: "PAN Number" },
      tin_number: { show: false, label: "TIN Number" },
    };
  }
  if (c === "United States") {
    return {
      business_registration_number: { show: true, label: "EIN" },
      gst_number: { show: false, label: "GSTIN" },
      vat_number: { show: false, label: "VAT Number" },
      pan_number: { show: false, label: "PAN Number" },
      tin_number: { show: true, label: "Sales Tax ID" },
    };
  }
  if (c === "United Kingdom") {
    return {
      business_registration_number: { show: true, label: "Company Number" },
      gst_number: { show: false, label: "GSTIN" },
      vat_number: { show: true, label: "VAT Number" },
      pan_number: { show: false, label: "PAN Number" },
      tin_number: { show: false, label: "TIN Number" },
    };
  }
  if (c === "Australia") {
    return {
      business_registration_number: { show: true, label: "ABN" },
      gst_number: { show: true, label: "GST" },
      vat_number: { show: false, label: "VAT Number" },
      pan_number: { show: false, label: "PAN Number" },
      tin_number: { show: false, label: "TIN Number" },
    };
  }
  if (c === "UAE") {
    return {
      business_registration_number: { show: true, label: "Trade License" },
      gst_number: { show: false, label: "GSTIN" },
      vat_number: { show: true, label: "VAT Number" },
      pan_number: { show: false, label: "PAN Number" },
      tin_number: { show: false, label: "TIN Number" },
    };
  }
  return defaults;
};


const COUNTRY_DEFAULTS = {
  "India": {
    default_currency: "INR",
    home_currency: "INR",
    base_currency: "INR",
    supported_currencies: ["INR", "USD", "EUR", "GBP"],
    timezone: "Asia/Kolkata",
    language: "en",
    date_format: "DD-MM-YYYY",
    currency_symbol: "\u20B9",
    currency_symbol_position: "before",
    number_format: "en-IN",
    invoice_prefix: "INV-",
    invoice_number_format: "PREFIX-{YYYY}-{SEQ}",
    invoice_sequence_reset: "annually",
    quote_prefix: "QTE-IN-",
    quote_number_format: "PREFIX-{YYYY}-{SEQ}",
    credit_note_prefix: "CN-IN-",
    credit_note_number_format: "PREFIX-{YYYY}-{SEQ}",
    refund_prefix: "RF-IN-",
    refund_number_format: "PREFIX-{YYYY}-{SEQ}",
    default_payment_terms: "net_30",
    default_due_days: 30,
    fiscal_year_start: "04-01",
    fiscal_year_end: "03-31",
    tax_label: "GST",
    tax_type: "GST",
    tax_calculation_method: "exclusive",
    is_tax_inclusive_default: false,
    gst_enabled: true,
    sales_tax_enabled: false,
  },
  "United States": {
    default_currency: "USD",
    home_currency: "USD",
    base_currency: "USD",
    supported_currencies: ["USD", "CAD", "EUR", "GBP"],
    timezone: "America/New_York",
    language: "en",
    date_format: "MM-DD-YYYY",
    currency_symbol: "$",
    currency_symbol_position: "before",
    number_format: "en-US",
    invoice_prefix: "INV-",
    invoice_number_format: "PREFIX-{YYYY}-{SEQ}",
    invoice_sequence_reset: "annually",
    quote_prefix: "QTE-US-",
    quote_number_format: "PREFIX-{YYYY}-{SEQ}",
    credit_note_prefix: "CN-US-",
    credit_note_number_format: "PREFIX-{YYYY}-{SEQ}",
    refund_prefix: "RF-US-",
    refund_number_format: "PREFIX-{YYYY}-{SEQ}",
    default_payment_terms: "net_30",
    default_due_days: 30,
    fiscal_year_start: "01-01",
    fiscal_year_end: "12-31",
    tax_label: "Sales Tax",
    tax_type: "Sales Tax",
    tax_calculation_method: "exclusive",
    is_tax_inclusive_default: false,
    gst_enabled: false,
    sales_tax_enabled: true,
  },
  "United Kingdom": {
    default_currency: "GBP",
    home_currency: "GBP",
    base_currency: "GBP",
    supported_currencies: ["GBP", "EUR", "USD"],
    timezone: "Europe/London",
    language: "en",
    date_format: "DD-MM-YYYY",
    currency_symbol: "\u00A3",
    currency_symbol_position: "before",
    number_format: "en-GB",
    invoice_prefix: "INV-",
    invoice_number_format: "PREFIX-{YYYY}-{SEQ}",
    invoice_sequence_reset: "annually",
    quote_prefix: "QTE-UK-",
    quote_number_format: "PREFIX-{YYYY}-{SEQ}",
    credit_note_prefix: "CN-UK-",
    credit_note_number_format: "PREFIX-{YYYY}-{SEQ}",
    refund_prefix: "RF-UK-",
    refund_number_format: "PREFIX-{YYYY}-{SEQ}",
    default_payment_terms: "net_30",
    default_due_days: 30,
    fiscal_year_start: "04-01",
    fiscal_year_end: "03-31",
    tax_label: "VAT",
    tax_type: "VAT",
    tax_calculation_method: "exclusive",
    is_tax_inclusive_default: false,
    gst_enabled: false,
    sales_tax_enabled: true,
  },
  "UAE": {
    default_currency: "AED",
    home_currency: "AED",
    base_currency: "AED",
    supported_currencies: ["AED", "USD", "EUR", "GBP"],
    timezone: "Asia/Dubai",
    language: "en",
    date_format: "DD-MM-YYYY",
    currency_symbol: "AED",
    currency_symbol_position: "before",
    number_format: "ar-AE",
    invoice_prefix: "INV-",
    invoice_number_format: "PREFIX-{YYYY}-{SEQ}",
    invoice_sequence_reset: "annually",
    quote_prefix: "QTE-AE-",
    quote_number_format: "PREFIX-{YYYY}-{SEQ}",
    credit_note_prefix: "CN-AE-",
    credit_note_number_format: "PREFIX-{YYYY}-{SEQ}",
    refund_prefix: "RF-AE-",
    refund_number_format: "PREFIX-{YYYY}-{SEQ}",
    default_payment_terms: "net_30",
    default_due_days: 30,
    fiscal_year_start: "01-01",
    fiscal_year_end: "12-31",
    tax_label: "VAT",
    tax_type: "VAT",
    tax_calculation_method: "exclusive",
    is_tax_inclusive_default: false,
    gst_enabled: false,
    sales_tax_enabled: true,
  },
  "Singapore": {
    default_currency: "SGD",
    home_currency: "SGD",
    base_currency: "SGD",
    supported_currencies: ["SGD", "USD", "EUR", "GBP"],
    timezone: "Asia/Singapore",
    language: "en",
    date_format: "DD-MM-YYYY",
    currency_symbol: "S$",
    currency_symbol_position: "before",
    number_format: "en-SG",
    invoice_prefix: "INV-",
    invoice_number_format: "PREFIX-{YYYY}-{SEQ}",
    invoice_sequence_reset: "annually",
    quote_prefix: "QTE-SG-",
    quote_number_format: "PREFIX-{YYYY}-{SEQ}",
    credit_note_prefix: "CN-SG-",
    credit_note_number_format: "PREFIX-{YYYY}-{SEQ}",
    refund_prefix: "RF-SG-",
    refund_number_format: "PREFIX-{YYYY}-{SEQ}",
    default_payment_terms: "net_30",
    default_due_days: 30,
    fiscal_year_start: "01-01",
    fiscal_year_end: "12-31",
    tax_label: "GST",
    tax_type: "GST",
    tax_calculation_method: "exclusive",
    is_tax_inclusive_default: false,
    gst_enabled: true,
    sales_tax_enabled: false,
  },
  "Australia": {
    default_currency: "AUD",
    home_currency: "AUD",
    base_currency: "AUD",
    supported_currencies: ["AUD", "USD", "NZD"],
    timezone: "Australia/Sydney",
    language: "en",
    date_format: "DD-MM-YYYY",
    currency_symbol: "A$",
    currency_symbol_position: "before",
    number_format: "en-AU",
    invoice_prefix: "INV-",
    invoice_number_format: "PREFIX-{YYYY}-{SEQ}",
    invoice_sequence_reset: "annually",
    quote_prefix: "QTE-AU-",
    quote_number_format: "PREFIX-{YYYY}-{SEQ}",
    credit_note_prefix: "CN-AU-",
    credit_note_number_format: "PREFIX-{YYYY}-{SEQ}",
    refund_prefix: "RF-AU-",
    refund_number_format: "PREFIX-{YYYY}-{SEQ}",
    default_payment_terms: "net_30",
    default_due_days: 30,
    fiscal_year_start: "07-01",
    fiscal_year_end: "06-30",
    tax_label: "GST",
    tax_type: "GST",
    tax_calculation_method: "exclusive",
    is_tax_inclusive_default: false,
    gst_enabled: true,
    sales_tax_enabled: false,
  },
};

const SUPPORTED_PHASE1 = ["India","United States","United Kingdom","Australia","UAE","Singapore"];

const getCountryDefaults = (country) => {
  return COUNTRY_DEFAULTS[country] || {};
};

// Mirrors the backend's render_document_number (services/base.py): the prefix
// is followed directly by the date part, and the sequence is 5 digits.
const generateInvoicePreview = (prefix, format, seq = 1, now = new Date()) => {
  const year = String(now.getFullYear());
  const month = String(now.getMonth() + 1).padStart(2, "0");
  const p = prefix || "";
  const templates = {
    "PREFIX-{SEQ}": `${p}{SEQ}`,
    "PREFIX-{YYYY}-{SEQ}": `${p}${year}-{SEQ}`,
    "PREFIX-{YYYYMM}-{SEQ}": `${p}${year}${month}-{SEQ}`,
    "PREFIX-{YYYY}-{MM}-{SEQ}": `${p}${year}-${month}-{SEQ}`,
    "PREFIX-{MM}-{YYYY}-{SEQ}": `${p}${month}-${year}-{SEQ}`,
  };
  const tpl = templates[format] || templates["PREFIX-{YYYY}-{SEQ}"];
  const render = (n) => tpl.replace("{SEQ}", String(n).padStart(5, "0"));
  return { current: render(seq), next: render(seq + 1) };
};

const isManualOverride = (field, value, previousCountry) => {
  if (value === undefined || value === null || value === "") return false;
  const baseDefault = defaultForm[field];
  const previousCountryDefault = getCountryDefaults(previousCountry)[field];
  return value !== baseDefault && value !== previousCountryDefault;
};

const HighlightContext = React.createContext(null);
// Item 382: true for someone who only reads the shared company details (a Billing Admin).
const SharedLockContext = React.createContext(false);
const useSharedLock = (id) => React.useContext(SharedLockContext) && SHARED_SETTINGS.includes(id);
const withShared = (form, from) => ({ ...form, ...Object.fromEntries(SHARED_SETTINGS.filter((k) => from && k in from).map((k) => [k, from[k] ?? ""])) });

// Offline payment methods the public invoice page can offer.
const OFFLINE_PAYMENT_METHODS = [
  { value: "bank_transfer", label: "Bank Transfer", description: "Show your bank details for a transfer" },
  { value: "upi", label: "UPI", description: "Accept UPI payments (India)" },
  { value: "cash", label: "Cash", description: "Accept cash payments" },
  { value: "offline", label: "Other offline payment", description: "Cheque or another offline method" },
];

// Document numbering rows (Invoicing tab). Each document type offers only
// the formats its numbering service generates.
const FORMAT_LABELS = {
  "PREFIX-{SEQ}": "Prefix + number",
  "PREFIX-{YYYY}-{SEQ}": "Prefix + year + number",
  "PREFIX-{YYYYMM}-{SEQ}": "Prefix + year-month + number",
  "PREFIX-{YYYY}-{MM}-{SEQ}": "Prefix + year + month + number",
  "PREFIX-{MM}-{YYYY}-{SEQ}": "Prefix + month + year + number",
};
const NUMBERING_DOCS = [
  { key: "invoice", label: "Invoices", formats: ["PREFIX-{SEQ}", "PREFIX-{YYYY}-{SEQ}", "PREFIX-{YYYYMM}-{SEQ}", "PREFIX-{YYYY}-{MM}-{SEQ}", "PREFIX-{MM}-{YYYY}-{SEQ}"] },
  { key: "quote", label: "Quotes", formats: ["PREFIX-{SEQ}", "PREFIX-{YYYY}-{SEQ}", "PREFIX-{YYYYMM}-{SEQ}", "PREFIX-{YYYY}-{MM}-{SEQ}"] },
  { key: "credit_note", label: "Credit notes", formats: ["PREFIX-{SEQ}", "PREFIX-{YYYY}-{SEQ}", "PREFIX-{YYYYMM}-{SEQ}"] },
  { key: "refund", label: "Refunds", formats: ["PREFIX-{SEQ}", "PREFIX-{YYYY}-{SEQ}", "PREFIX-{YYYYMM}-{SEQ}"] },
];
const SEQUENCE_RESET_OPTIONS = [
  { value: "never", label: "Never (one continuous sequence)" },
  { value: "annually", label: "Every year" },
  { value: "quarterly", label: "Every quarter" },
  { value: "monthly", label: "Every month" },
];
const NUMBERING_GRID = "md:grid-cols-[8rem_minmax(0,0.8fr)_minmax(0,1.5fr)_minmax(0,1.1fr)_minmax(0,1fr)]";

const ROUNDING_OPTIONS = [
  { value: "half_up", label: "Round half up (2.345 → 2.35)" },
  { value: "half_even", label: "Banker's rounding (2.345 → 2.34)" },
  { value: "half_down", label: "Round half down (2.345 → 2.34)" },
  { value: "up", label: "Always round up" },
  { value: "down", label: "Always round down" },
  { value: "none", label: "No rounding" },
];

// Live rates are fetched only from ExchangeRate-API; "manual" means rates are
// entered by hand. Other stored providers are kept but not offered.
const EXCHANGE_PROVIDER_OPTIONS = [
  { value: "manual", label: "Manual (enter rates yourself)" },
  { value: "open_er_api", label: "ExchangeRate-API (free, daily)" },
];

const NOTIFICATION_EVENTS = [
  { id: "notify_invoice_created", label: "Invoice issued", description: "An invoice is issued." },
  { id: "notify_invoice_sent", label: "Invoice sent", description: "An invoice is emailed to a customer." },
  { id: "notify_invoice_paid", label: "Invoice paid", description: "An invoice is paid in full." },
  { id: "notify_invoice_overdue", label: "Invoice overdue", description: "An invoice passes its due date and grace period." },
  { id: "notify_payment_success", label: "Payment received", description: "A payment is recorded. Also required for automatic customer receipts." },
  { id: "notify_payment_failed", label: "Payment failed", description: "An online payment attempt fails." },
  { id: "notify_subscription_renewed", label: "Subscription renewed", description: "A subscription renews for a new period." },
  { id: "notify_subscription_cancelled", label: "Subscription cancelled", description: "A subscription is cancelled." },
  { id: "notify_customer_created", label: "Customer added", description: "A new customer is created." },
];

const FEATURE_MODULES = [
  { id: "enable_quotes", label: "Quotes", description: "Send quotations and convert accepted ones to invoices." },
  { id: "enable_contracts", label: "Contracts", description: "Track customer contracts, terms and renewal dates." },
  { id: "enable_credit_notes", label: "Credit notes", description: "Issue credit notes against invoices." },
  { id: "enable_refunds", label: "Refunds", description: "Record and process refunds of payments." },
  { id: "enable_discounts", label: "Discounts", description: "Discount codes and rules on invoices and quotes." },
  { id: "enable_usage_billing", label: "Usage-based billing", description: "Bill customers for metered usage." },
  { id: "enable_retainers", label: "Retainers", description: "Collect advance retainers and draw them down." },
  { id: "enable_schedule_invoicing", label: "Invoice schedules", description: "Create invoices automatically on a schedule." },
];

const TAB_INTROS = {
  general: "Your business identity and regional formats. These appear on every invoice, quote and email.",
  invoicing: "How documents are numbered, what new invoices start with and how they look.",
  payments: "How customers can pay you and how payments are handled once received.",
  tax: "How tax is calculated, labelled and rounded on your documents.",
  dunning: "What happens when invoices go unpaid: grace period, late fees, reminders and escalation.",
  notifications: "Which billing events notify your team in the notification bell.",
  advanced: "Turn whole billing features on or off for your organization.",
  administration: "Check that billing is set up correctly: health, email delivery, templates and diagnostics. Nothing here changes your settings.",
};

const COUNTRY_CHOICES = ["United States", "United Kingdom", "Canada", "Australia", "India", "UAE", "Saudi Arabia", "Qatar", "Kuwait", "Japan",
  "China", "Singapore", "Malaysia", "Thailand", "South Africa", "Nigeria", "Pakistan", "Bangladesh", "Sri Lanka", "Nepal", "Bahrain", "Oman",
  "Germany", "France", "Italy", "Spain", "Netherlands", "Brazil", "Mexico", "Sweden", "Norway", "Denmark", "Switzerland", "New Zealand",
  "Hong Kong", "South Korea"];
const DATE_FORMATS = ["DD-MM-YYYY", "MM-DD-YYYY", "YYYY-MM-DD", "DD-MM-YY", "MM-DD-YY"];
const sampleDate = (fmt, d = new Date()) => {
  const yyyy = String(d.getFullYear());
  return (fmt || "DD-MM-YYYY").replace("YYYY", yyyy).replace("YY", yyyy.slice(-2))
    .replace("MM", String(d.getMonth() + 1).padStart(2, "0")).replace("DD", String(d.getDate()).padStart(2, "0"));
};
// The tax types each supported country uses (others see every type).
const COUNTRY_TAX_TYPES = {
  India: ["gst_enabled"], Australia: ["gst_enabled"], Singapore: ["gst_enabled"],
  "United States": ["sales_tax_enabled"], "United Kingdom": ["sales_tax_enabled"], UAE: ["sales_tax_enabled"],
};
// Settings edited through another control (Validate / System Health "Fix" links).
const FIELD_ALIASES = {
  penalty_settings: "penalty_type", interest_settings: "interest_rate", invoice_pdf_template: "invoice_template",
  invoice_terms: "invoice_terms_and_conditions", home_currency: "base_currency",
};

const CONTROL_BASE = "w-full rounded-lg border border-slate-300 bg-white px-3 text-sm text-slate-900 shadow-sm placeholder:text-slate-400 transition-colors focus:outline-none focus:border-brand-500 focus:ring-2 focus:ring-brand-500/20 disabled:cursor-not-allowed disabled:bg-slate-50 disabled:text-slate-500";

function useHighlightClass(id) {
  const highlightedField = React.useContext(HighlightContext);
  return highlightedField && highlightedField === id ? "field-highlight-active" : "";
}

// A labelled on/off row. The whole row is the switch (role="switch"), so the
// label and its explanation are announced together.
function Toggle({ id, checked, onChange, label, description, disabled = false }) {
  const highlightClass = useHighlightClass(id);
  return (
    <label htmlFor={id}
      className={`flex items-start justify-between gap-4 rounded-xl border px-4 py-3 transition-colors ${checked ? "border-brand-200 bg-brand-50/40" : "border-slate-200 bg-white"} ${disabled ? "cursor-not-allowed opacity-60" : "cursor-pointer hover:border-slate-300"} focus:outline-none focus-visible:ring-2 focus-visible:ring-brand-500/40 ${highlightClass}`}
      role="switch" aria-checked={checked} aria-label={label} aria-describedby={description ? `${id}-desc` : undefined} tabIndex={0}
      onKeyDown={(e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); if (!disabled) onChange(); } }}>
      <span className="min-w-0">
        <span className="block text-sm font-medium text-slate-900">{label}</span>
        {description && <span id={`${id}-desc`} className="mt-0.5 block text-xs leading-relaxed text-slate-500">{description}</span>}
      </span>
      <span className="relative mt-0.5 inline-flex shrink-0">
        <input id={id} type="checkbox" checked={checked} onChange={onChange} disabled={disabled} className="peer sr-only" aria-hidden="true" tabIndex={-1} />
        <span aria-hidden="true" className={`block h-5 w-9 rounded-full transition-colors ${checked ? "bg-brand-600" : "bg-slate-300"}`} />
        <span aria-hidden="true" className={`absolute left-0.5 top-0.5 h-4 w-4 rounded-full bg-white shadow-sm transition-transform ${checked ? "translate-x-4" : ""}`} />
      </span>
    </label>
  );
}

// Label on top, control, then one line of guidance (or the error) underneath.
// Keeping guidance below the control lines every input up across a grid row.
/** `empty`: item 333, a field with no saved value says so, so an example never looks like a saved address. */
function Field({ label, description, tooltip, children, className = "", error, id, empty = false }) {
  const help = description || tooltip;
  return (
    <div className={`min-w-0 ${className}`} role="group" aria-label={label} data-field={id}>
      <div className="mb-1.5 flex items-center justify-between gap-2">
        <label htmlFor={id} className="block text-sm font-medium text-slate-700">{label}</label>
        {empty && <span data-testid={`${id}-not-set`} className="rounded-md border border-dashed border-amber-600 bg-amber-50 px-1.5 text-xs font-medium italic text-amber-800">Not set</span>}
      </div>
      {children}
      {error
        ? <p className="mt-1.5 text-xs text-red-600" role="alert">{error}</p>
        : help && <p id={id ? `${id}-help` : undefined} className="mt-1.5 text-xs leading-relaxed text-slate-500">{help}</p>}
    </div>
  );
}

function Card({ title, description, children, icon: Icon, action }) {
  return (
    <section data-settings-card className="rounded-2xl border border-slate-200 bg-white shadow-sm">
      <header className="flex flex-col gap-3 border-b border-slate-100 px-5 py-4 sm:flex-row sm:items-start sm:justify-between sm:px-6">
        <div className="flex min-w-0 items-start gap-3">
          {Icon && (
            <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg bg-brand-50 text-brand-600">
              <Icon size={18} aria-hidden="true" />
            </span>
          )}
          <div className="min-w-0">
            <h3 className="text-base font-semibold text-slate-900">{title}</h3>
            {description && <p className="mt-0.5 text-sm leading-relaxed text-slate-500">{description}</p>}
          </div>
        </div>
        {action && <div className="shrink-0 sm:pt-0.5">{action}</div>}
      </header>
      <div className="px-5 py-5 sm:px-6">{children}</div>
    </section>
  );
}

function Select({ id, value, onChange, options, className = "", ariaLabel, ariaDescribedBy, disabled: off }) {
  const highlightClass = useHighlightClass(id);
  const disabled = useSharedLock(id) || off;
  return (
    <select id={id} value={value ?? ""} onChange={onChange} aria-label={ariaLabel} aria-describedby={ariaDescribedBy} disabled={disabled}
      className={`${CONTROL_BASE} h-10 pr-8 ${highlightClass} ${className}`}>
      {options.map((opt) => {
        const val = typeof opt === "string" ? opt : opt.value;
        const lbl = typeof opt === "string" ? opt : opt.label;
        return <option key={val} value={val}>{lbl}</option>;
      })}
    </select>
  );
}

function Input({ id, value, onChange, onBlur, type = "text", placeholder, min, max, step, className = "", ariaLabel, ariaDescribedBy, suffix, disabled }) {
  const highlightClass = useHighlightClass(id);
  const locked = useSharedLock(id);
  const input = (
    <input id={id} type={type} value={value ?? ""} onChange={onChange} onBlur={onBlur} placeholder={placeholder} disabled={disabled} readOnly={locked || undefined}
      min={min} max={max} step={step} aria-label={ariaLabel} aria-describedby={ariaDescribedBy}
      className={`${CONTROL_BASE} h-10 ${suffix ? "pr-14" : ""} ${locked ? "!bg-slate-100 text-slate-700" : ""} ${highlightClass} ${className}`} />
  );
  if (!suffix) return input;
  return (
    <div className="relative">
      {input}
      <span className="pointer-events-none absolute inset-y-0 right-3 flex items-center text-xs text-slate-500">{suffix}</span>
    </div>
  );
}

function Textarea({ id, value, onChange, rows = 3, placeholder, ariaLabel, ariaDescribedBy }) {
  const highlightClass = useHighlightClass(id);
  return (
    <textarea id={id} value={value ?? ""} onChange={onChange} rows={rows} placeholder={placeholder}
      aria-label={ariaLabel} aria-describedby={ariaDescribedBy}
      className={`${CONTROL_BASE} py-2 leading-relaxed ${highlightClass}`} />
  );
}

// Plain-text note inside a card (info or caution).
function Note({ tone = "info", children }) {
  const tones = {
    info: "border-slate-200 bg-slate-50 text-slate-600",
    warn: "border-amber-200 bg-amber-50 text-amber-800",
  };
  const Icon = tone === "warn" ? AlertCircle : Info;
  return (
    <div className={`flex items-start gap-2 rounded-lg border px-3 py-2.5 text-xs leading-relaxed ${tones[tone]}`}>
      <Icon size={14} className="mt-0.5 shrink-0" aria-hidden="true" />
      <div>{children}</div>
    </div>
  );
}

function SearchableSelect({ id, value, onChange, options, placeholder = "Search...", className = "" }) {
  const [open, setOpen] = useState(false);
  const [search, setSearch] = useState("");
  const [activeIndex, setActiveIndex] = useState(-1);
  const ref = useRef(null);
  const inputRef = useRef(null);
  const listRef = useRef(null);

  const highlightedField = React.useContext(HighlightContext);
  const isHighlighted = highlightedField && highlightedField === id;
  const highlightClass = isHighlighted ? "field-highlight-active" : "";

  const filtered = useMemo(() => {
    if (!search) return options;
    const q = search.toLowerCase();
    return options.filter((opt) => {
      const lbl = (opt.label || "").toLowerCase();
      const val = (opt.value || "").toLowerCase();
      const srch = (opt.searchLabel || opt.label || "").toLowerCase();
      return lbl.includes(q) || val.includes(q) || srch.includes(q);
    });
  }, [options, search]);

  const selectedLabel = useMemo(() => {
    const found = options.find((o) => o.value === value);
    return found ? found.label : value;
  }, [options, value]);

  useEffect(() => {
    function handleClickOutside(e) {
      if (ref.current && !ref.current.contains(e.target)) {
        setOpen(false);
        setSearch("");
        setActiveIndex(-1);
      }
    }
    document.addEventListener("mousedown", handleClickOutside);
    return () => document.removeEventListener("mousedown", handleClickOutside);
  }, []);

  useEffect(() => {
    if (open && activeIndex >= 0 && listRef.current) {
      const item = listRef.current.children[activeIndex];
      if (item) item.scrollIntoView({ block: "nearest" });
    }
  }, [activeIndex, open]);

  const handleKeyDown = (e) => {
    if (e.key === "Escape") {
      setOpen(false);
      setSearch("");
      setActiveIndex(-1);
      return;
    }
    if (!open) {
      if (e.key === "ArrowDown" || e.key === "ArrowUp") {
        setOpen(true);
        setActiveIndex(0);
        e.preventDefault();
      }
      return;
    }
    if (e.key === "ArrowDown") {
      e.preventDefault();
      setActiveIndex((prev) => Math.min(prev + 1, filtered.length - 1));
    } else if (e.key === "ArrowUp") {
      e.preventDefault();
      setActiveIndex((prev) => Math.max(prev - 1, 0));
    } else if (e.key === "Enter") {
      e.preventDefault();
      if (activeIndex >= 0 && activeIndex < filtered.length) {
        onChange(filtered[activeIndex].value);
        setOpen(false);
        setSearch("");
        setActiveIndex(-1);
      }
    } else if (e.key === "Tab") {
      setOpen(false);
      setSearch("");
      setActiveIndex(-1);
    }
  };

  return (
    <div className={`relative ${className}`} ref={ref}>
      <button id={id} type="button" onClick={() => { setOpen(!open); setActiveIndex(-1); setTimeout(() => inputRef.current?.focus(), 50); }}
        aria-haspopup="listbox" aria-expanded={open} aria-label={placeholder}
        className={`w-full h-10 flex items-center justify-between rounded-lg border border-slate-300 bg-white px-3 text-sm text-slate-900 shadow-sm transition-colors focus:outline-none focus:border-brand-500 focus:ring-2 focus:ring-brand-500/20 ${highlightClass}`}>
        <span className="truncate text-left">{selectedLabel || placeholder}</span>
        {open ? <X size={14} className="shrink-0 ml-1 text-slate-500" onClick={(e) => { e.stopPropagation(); setOpen(false); setSearch(""); setActiveIndex(-1); }} /> : <ChevronDown size={14} className="shrink-0 ml-1 text-slate-500" />}
      </button>
      {open && (
        <div className="absolute z-50 mt-1 w-full bg-white border border-slate-200 rounded-lg shadow-lg max-h-60 overflow-hidden">
          <div className="flex items-center gap-1 px-2 py-1.5 border-b border-slate-100">
            <Search size={14} className="text-slate-500 shrink-0" />
            <input ref={inputRef} type="text" value={search} onChange={(e) => { setSearch(e.target.value); setActiveIndex(0); }} onKeyDown={handleKeyDown}
              placeholder={placeholder} autoFocus aria-label="Search options"
              className="w-full text-sm outline-none border-none bg-transparent py-1" />
          </div>
          <div ref={listRef} className="overflow-y-auto max-h-48" role="listbox">
            {filtered.length === 0 ? (
              <div className="px-3 py-2 text-sm text-slate-500 text-center">No results</div>
            ) : (
              filtered.map((opt, idx) => (
                <button key={opt.value} type="button" role="option" aria-selected={value === opt.value}
                  onClick={() => { onChange(opt.value); setOpen(false); setSearch(""); setActiveIndex(-1); }}
                  onMouseEnter={() => setActiveIndex(idx)}
                  className={`w-full text-left px-3 py-2 text-sm hover:bg-brand-50 transition-colors flex items-center gap-2 ${idx === activeIndex ? "bg-brand-50" : ""} ${value === opt.value ? "text-brand-700 font-medium" : "text-slate-700"}`}>
                  {opt.label}
                </button>
              ))
            )}
          </div>
        </div>
      )}
    </div>
  );
}

// Which tab each field lives on: used to jump to a field and to badge tabs.
const FIELD_TAB = {
  company_name: "general", billing_email: "general", support_email: "general",
  website: "general", logo_url: "general", address_line1: "general",
  address_line2: "general", city: "general", state: "general",
  postal_code: "general", country: "general", short_name: "general",
  billing_phone: "general", default_currency: "general", home_currency: "general",
  base_currency: "general", timezone: "general", language: "general",
  date_format: "general", fiscal_year_start: "general", fiscal_year_end: "general",
  currency_precision: "general", currency_symbol_position: "general",
  business_registration_number: "general", gst_number: "general", vat_number: "general",
  pan_number: "general", tin_number: "general",

  invoice_prefix: "invoicing", invoice_number_format: "invoicing", invoice_sequence_reset: "invoicing",
  quote_prefix: "invoicing", quote_number_format: "invoicing", quote_sequence_reset: "invoicing",
  credit_note_prefix: "invoicing", credit_note_number_format: "invoicing", credit_note_sequence_reset: "invoicing",
  refund_prefix: "invoicing", refund_number_format: "invoicing", refund_sequence_reset: "invoicing",
  default_due_days: "invoicing", payment_reminder_days_before: "invoicing",
  late_payment_fee_percentage: "dunning", late_payment_fee_flat: "dunning",
  invoice_template: "invoicing", invoice_pdf_template: "invoicing", draft_behaviour: "invoicing",
  invoice_logo_url: "invoicing", invoice_watermark: "invoicing",
  auto_generate_invoice_number: "invoicing", show_tax_breakdown: "invoicing",
  show_discount: "invoicing", show_shipping: "invoicing",
  invoice_footer: "invoicing", invoice_terms: "invoicing", invoice_notes: "invoicing",
  invoice_terms_and_conditions: "invoicing",

  default_payment_terms: "payments", rounding_method: "tax", rounding_precision: "tax",
  exchange_rate_provider: "payments", grace_period_days: "dunning", credit_limit: "payments",
  enable_partial_payments: "payments", enable_auto_apply_credits: "payments", supported_payment_methods: "payments",
  auto_send_receipts: "payments", exchange_rate_auto_update: "payments", auto_capture_enabled: "payments",
  gateway_stripe_enabled: "payments", gateway_razorpay_enabled: "payments",
  gateway_paypal_enabled: "payments", gateway_cash_enabled: "payments",
  gateway_bank_transfer_enabled: "payments", gateway_upi_enabled: "payments",
  gateway_offline_enabled: "payments",

  tax_calculation_method: "tax", tax_label: "tax", tax_number: "tax",
  tax_rounding_method: "tax", is_tax_inclusive_default: "tax", show_tax_on_invoice: "tax",
  enable_auto_tax_calculation: "tax", gst_enabled: "tax", sales_tax_enabled: "tax",
  service_tax_enabled: "tax", withholding_tax_enabled: "tax", reverse_charge_enabled: "tax",
  compound_tax_enabled: "tax",

  dunning_level_count: "dunning", dunning_wait_days: "dunning", collections_wait_days: "dunning",
  grace_days: "dunning", auto_dunning: "dunning", enable_escalation_to_collections: "dunning",
  reminder_sms_enabled: "dunning", reminder_whatsapp_enabled: "dunning", auto_suspend_enabled: "dunning",
  penalty_settings: "dunning", interest_settings: "dunning",

  notify_invoice_created: "notifications", notify_invoice_sent: "notifications",
  notify_invoice_paid: "notifications", notify_invoice_overdue: "notifications",
  notify_subscription_renewed: "notifications", notify_subscription_cancelled: "notifications",
  notify_payment_failed: "notifications", notify_payment_success: "notifications",
  notify_customer_created: "notifications",

  enable_approval_workflow: "advanced", enable_credit_notes: "advanced", enable_discounts: "advanced",
  enable_retainers: "advanced", enable_schedule_invoicing: "advanced",
  enable_quotes: "advanced", enable_contracts: "advanced",
  enable_usage_billing: "advanced", enable_refunds: "advanced",
  enable_audit_logs: "advanced", security_settings: "advanced"
};

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
const fmtMonthDay = (v) => {
  const [m, d] = String(v || "").split("-").map(Number);
  return m >= 1 && m <= 12 && d ? `${MONTHS[m - 1]} ${d}` : (v || "—");
};
// One value for the whole format preview, so only the formatting differs (BUG-40).
const SAMPLE_AMOUNT = 123456.78;

const PROFILE_FIELDS = ["company_name", "billing_email", "address_line1", "city", "postal_code", "country"];

export default function BillingSettingsPage() {
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [validating, setValidating] = useState(false);
  const [error, setError] = useState(null);
  // True when the organization's configuration could not be read. The page
  // then shows an error with Retry instead of an editable form, so Save can
  // never write defaults over configuration it never saw.
  const [loadFailed, setLoadFailed] = useState(false);
  const [saved, setSaved] = useState(false);
  const [validationResult, setValidationResult] = useState(null);
  const [fieldErrors, setFieldErrors] = useState({});
  const [activeTab, setActiveTab] = useState("general");
  const [fieldStatus, setFieldStatus] = useState({}); // FIELD_STATUS values
  const [suggestedDefaults, setSuggestedDefaults] = useState(null); // {country, suggestions}

  const [form, setForm] = useState({ ...defaultForm });
  const [original, setOriginal] = useState(null);
  const [feeSetIn, setFeeSetIn] = useState(null);       // late_payment_fee_currency, set by the server
  // A flat fee keeps the currency it was set in; a new amount is in the base currency (item 101).
  const sameFlatFee = Number(form.late_payment_fee_flat || 0) > 0 && Number(original?.late_payment_fee_flat || 0) === Number(form.late_payment_fee_flat || 0);
  const lateFeeCurrency = (sameFlatFee && (feeSetIn || original.base_currency)) || form.base_currency;
  const [confirmReset, setConfirmReset] = useState(false);
  const { testOrganization, can, role } = useCapabilities();
  const ownsDetails = can("org_settings.write");
  const [showUnsavedWarning, setShowUnsavedWarning] = useState(false);
  const [highlightedField, setHighlightedField] = useState(null);
  const [validationExpanded, setValidationExpanded] = useState(false);

  const savedTimerRef = useRef(null);
  const confirmResetTimerRef = useRef(null);

  const hasChanges = original ? JSON.stringify(form) !== JSON.stringify(original) : false;
  // Reload is covered by the beforeunload effect below; this adds in-app links.
  useUnsavedChangesGuard(hasChanges, "You have unsaved billing settings. Leave this page and discard them?");
  const isPhone = useMediaQuery(BELOW_SM);


  const [lastSavedTimestamp, setLastSavedTimestamp] = useState(null);
  const [exchangeRates, setExchangeRates] = useState(null);
  const [refreshingRates, setRefreshingRates] = useState(false);
  const [exchangeRateError, setExchangeRateError] = useState(null);

  const modifiedFieldsCount = useMemo(() => {
    if (!original) return 0;
    let count = 0;
    Object.keys(defaultForm).forEach((k) => {
      if (JSON.stringify(form[k]) !== JSON.stringify(original[k])) count++;
    });
    return count;
  }, [form, original]);

  // Per-tab badges: unsaved edits and validation errors on that tab.
  const tabBadges = useMemo(() => {
    const out = {};
    const bump = (field, key) => {
      const tab = FIELD_TAB[field];
      if (!tab) return;
      out[tab] = out[tab] || { changes: 0, errors: 0 };
      out[tab][key] += 1;
    };
    if (original) Object.keys(defaultForm).forEach((k) => { if (JSON.stringify(form[k]) !== JSON.stringify(original[k])) bump(k, "changes"); });
    const errFields = new Set([...Object.keys(fieldErrors || {}).filter((k) => fieldErrors[k]),
      ...((validationResult?.checkDetails?.errors || []).map((e) => e?.field).filter(Boolean))]);
    errFields.forEach((f) => bump(f, "errors"));
    return out;
  }, [form, original, fieldErrors, validationResult]);

  // Highlight Field System
  const highlightField = useCallback((fieldId) => {
    if (!fieldId) return;


    const tab = FIELD_TAB[fieldId] || "general";
    setActiveTab(tab);
    const target = FIELD_ALIASES[fieldId] || fieldId;

    setTimeout(() => {
      let element = document.getElementById(target);
      if (!element) {
        element = document.querySelector(`[data-field="${target}"]`);
      }
      if (!element) {
        const input = document.getElementById(target);
        if (input) element = input.closest('[role="group"]') || input.parentElement;
      }
      if (element) {
        element.scrollIntoView({ behavior: "smooth", block: "center" });
        const focusable = element.querySelector('input, select, textarea, button, [tabindex]');
        if (focusable) focusable.focus();
        else element.focus();
        setHighlightedField(target);
        setTimeout(() => {
          setHighlightedField((curr) => curr === target ? null : curr);
        }, 5000);
      } else {
        window.scrollTo({ top: 0, behavior: "smooth" });
      }
    }, 200);
  }, []);

  const handleRecommendationClick = useCallback((rec) => {
    highlightField(rec.field);
  }, [highlightField]);

  const [transientFields, setTransientFields] = useState(new Set());
  const transientTimersRef = useRef({});

  // Browser Exit/Reload Warning
  useEffect(() => {
    const handleBeforeUnload = (e) => {
      if (hasChanges) {
        const message = "You have unsaved changes.";
        e.returnValue = message;
        return message;
      }
    };
    window.addEventListener("beforeunload", handleBeforeUnload);
    return () => {
      window.removeEventListener("beforeunload", handleBeforeUnload);
    };
  }, [hasChanges]);

  useEffect(() => {
    if (hasChanges && !showUnsavedWarning) {
      setShowUnsavedWarning(true);
    }
  }, [form, hasChanges]);

  const flashField = useCallback((field) => {
    setTransientFields((prev) => new Set(prev).add(field));
    if (transientTimersRef.current[field]) clearTimeout(transientTimersRef.current[field]);
    transientTimersRef.current[field] = setTimeout(() => {
      setTransientFields((prev) => {
        const next = new Set(prev);
        next.delete(field);
        return next;
      });
      delete transientTimersRef.current[field];
    }, 5000);
  }, []);

  useEffect(() => {
    return () => {
      if (savedTimerRef.current) clearTimeout(savedTimerRef.current);
      if (confirmResetTimerRef.current) clearTimeout(confirmResetTimerRef.current);
      Object.values(transientTimersRef.current).forEach((t) => clearTimeout(t));
    };
  }, []);

  const fetchConfig = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      // Deliberately NOT routed through loadGlobalBillingConfig(): this is
      // the org config EDITOR populating an editable form (and its dirty-diff
      // `original` baseline below) — it must always see the true current
      // server state when the page opens, not a shared cache that might be
      // serving a snapshot from before another tab's save. The save path
      // below calls invalidateGlobalBillingConfig() so every other (read-only)
      // consumer picks up this page's changes on its next read.
      const [configData, ratesData] = await Promise.allSettled([
        settingsApi.getConfig(),
        settingsApi.getExchangeRates(),
      ]);

      if (configData.status === "rejected") {
        const reason = configData.reason?.message || String(configData.reason || "Unknown error");
        // Do NOT fall back to an editable form of defaults: Save would then
        // overwrite the organization's real (unloaded) configuration with
        // them. Show the error with Retry instead.
        setError(`Failed to load billing configuration: ${reason}`);
        setLoadFailed(true);
        setLoading(false);
        return;
      }

      if (!configData.value || (typeof configData.value === "object" && Object.keys(configData.value).length === 0)) {
        // getConfig returned empty data, using defaults
      }

      const data = configData.value || {};
      const merged = { ...defaultForm };
      Object.keys(defaultForm).forEach((key) => {
        if (data[key] !== undefined && data[key] !== null) {
          merged[key] = data[key];
        }
      });
      // One terms box: the PDF prints Terms & Conditions, falling back to the
      // older Invoice Terms. Show that fallback text in the one box.
      if (!String(merged.invoice_terms_and_conditions || "").trim() && String(merged.invoice_terms || "").trim()) {
        merged.invoice_terms_and_conditions = merged.invoice_terms;
      }
      setForm(merged);
      setFeeSetIn(data.late_payment_fee_currency || null);
      const deep = JSON.parse(JSON.stringify(merged));
      setOriginal(deep);
      setLoadFailed(false);

      const initialStatus = {};
      const country = merged.country;
      const backendDefaults = configData.value || {};
      const countryDefaults = getCountryDefaults(country);
      Object.keys(defaultForm).forEach((k) => {
        const backendValue = backendDefaults[k];
        const formValue = merged[k];
        if (backendValue !== undefined && backendValue !== null && formValue !== undefined && formValue !== null && formValue === backendValue) {
          initialStatus[k] = FIELD_STATUS.AUTO_CONFIGURED;
        } else if (!backendValue && countryDefaults[k] !== undefined && formValue !== undefined && formValue !== null && formValue === countryDefaults[k]) {
          initialStatus[k] = FIELD_STATUS.SUGGESTED;
        }
      });
      setFieldStatus(initialStatus);

      if (ratesData.status === "fulfilled" && ratesData.value) {
        setExchangeRates(ratesData.value);
      }
    } catch (err) {
      console.error("[BillingConfiguration] fetchConfig threw after fetch resolved:", err);
      setError("Failed to load billing configuration. The backend may not be available.");
      setLoadFailed(true);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    fetchConfig();
  }, [fetchConfig]);

  const handleRefreshExchangeRates = async () => {
    setRefreshingRates(true);
    setExchangeRateError(null);
    try {
      const result = await settingsApi.refreshExchangeRates();
      if (result) {
        setExchangeRates(result);
      } else {
        const rates = await settingsApi.getExchangeRates();
        if (rates) setExchangeRates(rates);
      }
    } catch (err) {
      const apiError = err?.response?.data || err?.data || {};
      const message = apiError.message || apiError.detail || err.message || "Failed to refresh exchange rates. Please try again.";
      setExchangeRateError(message);
    } finally {
      setRefreshingRates(false);
    }
  };

  const update = (field, value) => {
    if (field === 'website') {
      let domain = "";
      try {
        const u = value.startsWith('http') ? new URL(value) : new URL('https://' + value);
        domain = u.hostname.replace(/^www\./, '');
      } catch (e) {
        domain = value.replace(/^www\./, '');
      }
      setForm((prev) => {
        const next = { ...prev, website: value };
        if (fieldStatus.billing_email !== FIELD_STATUS.CUSTOMIZED && (!prev.billing_email || fieldStatus.billing_email === FIELD_STATUS.AUTO_CONFIGURED)) {
          next.billing_email = `billing@${domain}`;
        }
        if (fieldStatus.support_email !== FIELD_STATUS.CUSTOMIZED && (!prev.support_email || fieldStatus.support_email === FIELD_STATUS.AUTO_CONFIGURED)) {
          next.support_email = `support@${domain}`;
        }
        if (!fieldStatus.short_name || fieldStatus.short_name !== FIELD_STATUS.CUSTOMIZED) {
          const short = domain.split('.')[0];
          next.short_name = (short || '').replace(/[^a-zA-Z0-9]/g, '').slice(0, 20);
        }
        return next;
      });
      
      setFieldStatus((prev) => {
        const nextStatus = { ...prev };
        nextStatus.website = FIELD_STATUS.CUSTOMIZED;
        if (prev.billing_email !== FIELD_STATUS.CUSTOMIZED) nextStatus.billing_email = FIELD_STATUS.AUTO_CONFIGURED;
        if (prev.support_email !== FIELD_STATUS.CUSTOMIZED) nextStatus.support_email = FIELD_STATUS.AUTO_CONFIGURED;
        if (prev.short_name !== FIELD_STATUS.CUSTOMIZED) nextStatus.short_name = FIELD_STATUS.AUTO_CONFIGURED;
        return nextStatus;
      });
      
      setFieldErrors((prev) => ({ ...prev, [field]: undefined }));
      return;
    }
    setForm((prev) => ({ ...prev, [field]: value }));
    setFieldErrors((prev) => ({ ...prev, [field]: undefined }));
    
    if (fieldStatus[field] !== FIELD_STATUS.CUSTOMIZED) {
      setFieldStatus((prev) => ({ ...prev, [field]: FIELD_STATUS.CUSTOMIZED }));
    }
  };

  const applyCountryDefaults = (country, previousCountry, currentForm) => {
    const defaults = getCountryDefaults(country);
    if (!defaults || Object.keys(defaults).length === 0) return currentForm;

    const updatedForm = { ...currentForm };
    Object.entries(defaults).forEach(([field, defaultValue]) => {
      if (!isManualOverride(field, currentForm[field], previousCountry)) {
        updatedForm[field] = defaultValue;
      }
    });
    return updatedForm;
  };

  const handleCountryChange = (country) => {
    const defaults = getCountryDefaults(country);
    const suggestions = {};
    Object.entries(defaults).forEach(([field, val]) => {
      if (form[field] === undefined || form[field] === null || form[field] !== val) {
        suggestions[field] = val;
      }
    });
    if (Object.keys(suggestions).length === 0) {
      setForm((prev) => ({ ...prev, country }));
      setFieldErrors((prev) => ({ ...prev, country: undefined }));
      setSuggestedDefaults(null);
      return;
    }
    setSuggestedDefaults({ country, suggestions, previousCountry: form.country });
    setFieldStatus((prev) => {
      const next = { ...prev };
      Object.keys(suggestions).forEach((k) => { next[k] = FIELD_STATUS.NEEDS_REVIEW; });
      return next;
    });
    setForm((prev) => ({ ...prev, country }));
    setFieldErrors((prev) => ({ ...prev, country: undefined }));
  };

  const applySuggestedDefaults = () => {
    if (!suggestedDefaults) return;
    const { suggestions } = suggestedDefaults;
    const flashed = [];
    
    setForm((prev) => {
      const next = { ...prev };
      Object.entries(suggestions).forEach(([field, val]) => {
        if (!fieldStatus[field] || fieldStatus[field] === 'auto' || fieldStatus[field] === 'review') {
          next[field] = val;
          flashed.push(field);
        }
      });
      return next;
    });

    setFieldStatus((prev) => {
      const nextStatus = { ...prev };
      flashed.forEach((field) => {
        nextStatus[field] = FIELD_STATUS.AUTO_CONFIGURED;
      });
      return nextStatus;
    });

    setSuggestedDefaults(null);
    setTimeout(() => flashed.forEach((f) => flashField(f)), 50);
  };

  const keepCurrentSettings = () => {
    setSuggestedDefaults(null);
  };

  const resetToCountryDefaults = () => {
    const country = form.country;
    if (!country) return;
    const defaults = getCountryDefaults(country);
    if (!defaults) return;
    const intelligentFields = Object.keys(defaults);
    setForm((prev) => {
      const next = { ...prev };
      intelligentFields.forEach((f) => { next[f] = defaults[f]; });
      return next;
    });
    setFieldStatus((prev) => {
      const next = { ...prev };
      intelligentFields.forEach((f) => { next[f] = FIELD_STATUS.AUTO_CONFIGURED; });
      return next;
    });
    setTimeout(() => intelligentFields.forEach((f) => flashField(f)), 50);
  };

  const updateToggle = (field) => {
    setForm((prev) => ({ ...prev, [field]: !prev[field] }));
  };

  // The selected country sets the length of a number typed without its country
  // code; a number saved earlier is only held to the general rule.
  const billingPhoneProblem = () => phoneProblem(
    form.billing_phone,
    form.billing_phone === original?.billing_phone ? {} : { country: form.country },
  );

  // Item 381: the message shows while typing, and Save waits until the number is right.
  const numbers = settingsNumbers(form, original, testOrganization);
  const badNumbers = numberProblems(numbers);
  const blocked = Object.keys(badNumbers).length > 0;

  const handleSave = async () => {
    if (blocked) return false;
    const badPhone = billingPhoneProblem();
    if (badPhone) {
      setSaved(false);
      setFieldErrors({ billing_phone: badPhone });
      setError(`Billing Phone: ${badPhone}`);
      setActiveTab("general");
      setTimeout(() => highlightField("billing_phone"), 200);
      return false;
    }
    const penalty = form.penalty_settings;
    const moneyError = amountDecimalsError(String(form.late_payment_fee_flat ?? ""), form.base_currency, "Late fee (fixed)")
      || (penalty?.type === "flat" ? amountDecimalsError(String(penalty.value ?? ""), form.base_currency, "Penalty value") : null);
    if (moneyError) {
      setError(moneyError);
      setSaved(false);
      return false;
    }
    setSaving(true);
    setError(null);
    setSaved(false);
    setFieldErrors({});
    try {
      // Sanitize payload: backend validates certain fields as strings.
      // Strip out null/undefined values for optional fields so the backend
      // treats them as absent rather than invalid.
      const nullableStringFields = [
        "default_tax_rate_id", "default_tax_rate",
        "dunning_email_template", "final_notice_template",
        "invoice_footer", "invoice_terms", "invoice_notes", "invoice_logo_url",
        "invoice_watermark", "invoice_terms_and_conditions",
        "tax_number", "logo_url", "support_email", "billing_phone", "website",
        "company_name", "short_name", "address_line1", "address_line2",
        "city", "state", "postal_code", "country",
        "business_registration_number", "gst_number", "vat_number", "pan_number", "tin_number",
        "default_category_id", "default_tax_rate", "auto_archive_days",
      ];
      const data = { ...form };
      nullableStringFields.forEach((field) => {
        if (data[field] === null || data[field] === undefined) {
          delete data[field];
        }
      });
      // Item 382: these are saved in My Organization and the company record too, so only the ones changed here are sent.
      SHARED_SETTINGS.forEach((k) => { if ((form[k] ?? "") === (original?.[k] ?? "")) delete data[k]; });
      if (data.default_tax_rate !== undefined && data.default_tax_rate !== null) {
        data.default_tax_rate = String(data.default_tax_rate);
      }
      const saved = await settingsApi.updateConfig(data);
      invalidateOrganizationDetailsCache();
      // This page is the org-wide config editor: every other page's cached
      // config (CurrencyContext, TerminologyContext, and every read-only
      // consumer of loadGlobalBillingConfig()) must pick up this save on its
      // very next read instead of showing a stale snapshot until reload.
      invalidateGlobalBillingConfig();
      setOrgClock({ timezone: form.timezone, fiscalStart: form.fiscal_year_start, fiscalEnd: form.fiscal_year_end });
      setSaved(true);
      setLastSavedTimestamp(new Date());
      setFeeSetIn(lateFeeCurrency);
      setForm((f) => withShared(f, saved));
      setOriginal(JSON.parse(JSON.stringify(withShared(form, saved))));
      setShowUnsavedWarning(false);
      if (savedTimerRef.current) clearTimeout(savedTimerRef.current);
      savedTimerRef.current = setTimeout(() => { setSaved(false); savedTimerRef.current = null; }, 3000);
      return true;
    } catch (err) {
      const msg = err.message || "Failed to save configuration. Please try again.";
      setError(msg);
      if (msg.includes(":")) {
        // "Validation failed: billing_phone: <reason>; website: <reason>"
        const errs = {};
        msg.replace(/^Validation failed:\s*/i, "").split(";").forEach((p) => {
          const at = p.indexOf(":");
          const key = p.slice(0, at).trim();
          if (at > 0 && /^[a-z0-9_]+$/.test(key)) errs[key] = p.slice(at + 1).trim();
        });
        if (Object.keys(errs).length > 0) setFieldErrors(errs);
      }
      return false;
    } finally {
      setSaving(false);
    }
  };

  // An uploaded or removed logo is already saved (item 312): it is not an unsaved change of this page.
  // Item 382: a choice was saved for details that differed. Show it here without losing what is typed in the other boxes.
  const detailsChosen = async () => {
    const saved = await settingsApi.getConfig().catch(() => null);
    setForm((f) => withShared(f, saved));
    setOriginal((o) => (o ? withShared(o, saved) : o));
  };

  const logoSaved = (field, url) => {
    invalidateGlobalBillingConfig();
    setForm((f) => ({ ...f, [field]: url }));
    setOriginal((o) => (o ? { ...o, [field]: url } : o));
  };

  const parseApiErrorField = (errStr) => {
    if (typeof errStr !== "string") return null;
    const parts = errStr.split(":");
    if (parts.length > 1) {
      const field = parts[0].trim();
      const knownFields = [
        "company_name", "billing_email", "support_email", "billing_phone", "website", 
        "logo_url", "country", "address_line1", "city", "state", "postal_code", 
        "gst_number", "pan_number", "vat_number", "business_registration_number", "tin_number", 
        "invoice_prefix", "quote_prefix", "credit_note_prefix", "refund_prefix", 
        "default_currency", "home_currency", "base_currency", "timezone", "language", 
        "date_format", "fiscal_year_start", "fiscal_year_end", "default_due_days", 
        "payment_reminder_days_before", "late_payment_fee_percentage", "late_payment_fee_flat", 
        "default_payment_terms", "gst_enabled", "sales_tax_enabled"
      ];
      if (knownFields.includes(field)) return field;
    }
    return null;
  };

  const handleValidate = async () => {
    setValidating(true);
    setValidationResult(null);
    setValidationExpanded(false);
    setFieldErrors({});
    try {
      let apiResult = null;
      let apiError = null;
      try {
        apiResult = await settingsApi.validateConfig();
      } catch (e) {
        apiError = e?.message || "Backend validation service is temporarily unavailable.";
      }

      const extraWarnings = [];
      const extraErrors = [];

      if (form.invoice_prefix && form.quote_prefix && form.invoice_prefix === form.quote_prefix) {
        extraWarnings.push({ field: "invoice_prefix", label: "Duplicate Prefix", message: "Invoice and quote prefixes are identical — this may cause numbering conflicts" });
      }
      if (form.credit_note_prefix && form.invoice_prefix && form.credit_note_prefix === form.invoice_prefix) {
        extraWarnings.push({ field: "credit_note_prefix", label: "Duplicate Prefix", message: "Credit note prefix matches invoice prefix" });
      }
      if (form.refund_prefix && form.invoice_prefix && form.refund_prefix === form.invoice_prefix) {
        extraWarnings.push({ field: "refund_prefix", label: "Duplicate Prefix", message: "Refund prefix matches invoice prefix" });
      }
      if (form.payment_reminder_days_before > form.default_due_days) {
        extraErrors.push({ field: "payment_reminder_days_before", label: "Reminder Days", message: "Reminder days cannot exceed default due days" });
      }
      if (form.late_payment_fee_percentage > 100) {
        extraErrors.push({ field: "late_payment_fee_percentage", label: "Late Fee", message: "Late fee percentage cannot exceed 100%" });
      }
      if (form.late_payment_fee_percentage < 0) {
        extraErrors.push({ field: "late_payment_fee_percentage", label: "Late Fee", message: "Late fee percentage cannot be negative" });
      }
      if (form.logo_url && !/^https?:\/\/.+/.test(form.logo_url)) {
        extraWarnings.push({ field: "logo_url", label: "Logo URL", message: "Logo URL should start with http:// or https://" });
      }

      let backendPassed = [];
      let backendWarnings = [];
      let backendErrors = [];
      let readinessScore = 0;
      let fieldCount = 0;
      let sectionScores = {};

      if (apiResult && !apiError) {
        readinessScore = apiResult.readiness_score || 0;
        fieldCount = apiResult.field_count || 0;
        sectionScores = apiResult.section_scores || {};
        backendPassed = (apiResult.passed || []).map((p) => ({
          field: p.field, label: p.field, message: p.message, severity: p.severity || "passed",
        }));
        backendWarnings = (apiResult.warnings || []).map((w) => ({
          field: w.field, label: w.field, message: w.message, severity: w.severity || "warning", code: w.code,
        }));
        backendErrors = (apiResult.errors || []).map((e) => ({
          field: e.field, label: e.field, message: e.message, severity: e.severity || "error", code: e.code,
        }));
      }

      const allWarnings = [...backendWarnings, ...extraWarnings];
      const allErrors = [...backendErrors, ...extraErrors];
      const allPassed = [...backendPassed];

      const mergedFieldErrors = {};
      allErrors.forEach((e) => { if (e.field) mergedFieldErrors[e.field] = e.message; });

      const result = {
        valid: allErrors.length === 0,
        score: readinessScore,
        passed: allPassed.length,
        warnings: allWarnings.length,
        errors: allErrors.length,
        sectionScores,
        checkDetails: {
          passed: allPassed,
          warnings: allWarnings,
          errors: allErrors,
        },
        fieldErrors: mergedFieldErrors,
        field_count: fieldCount,
        apiErrors: apiError ? [{ message: apiError }] : [],
      };
      setValidationResult(result);
      setFieldErrors(mergedFieldErrors);
      setValidationExpanded(false);
      const firstError = mergedFieldErrors ? Object.keys(mergedFieldErrors)[0] : null;
      if (firstError) {
        setTimeout(() => highlightField(firstError), 200);
      }
    } catch (err) {
      setValidationResult({
        valid: false, errors: 1, score: 0, passed: 0, warnings: 1,
        checkDetails: {
          passed: [],
          warnings: [{ field: "validation", label: "Validation Error", message: "An unexpected error occurred during validation." }],
          errors: [{ message: "Failed to validate configuration" }],
        },
        fieldErrors: {}, apiErrors: [],
      });
    } finally {
      setValidating(false);
    }
  };

  const handleReset = () => {
    if (!confirmReset) {
      setConfirmReset(true);
      if (confirmResetTimerRef.current) clearTimeout(confirmResetTimerRef.current);
      confirmResetTimerRef.current = setTimeout(() => { setConfirmReset(false); confirmResetTimerRef.current = null; }, 4000);
      return;
    }
    if (original) {
      setForm(JSON.parse(JSON.stringify(original)));
    }
    setValidationResult(null);
    setFieldErrors({});
    setFieldStatus({});
    setSuggestedDefaults(null);
    setShowUnsavedWarning(false);
    setSaved(false);
    setConfirmReset(false);
    setError(null);
    if (confirmResetTimerRef.current) {
      clearTimeout(confirmResetTimerRef.current);
      confirmResetTimerRef.current = null;
    }
    setSaved(true);
    if (savedTimerRef.current) clearTimeout(savedTimerRef.current);
    savedTimerRef.current = setTimeout(() => { setSaved(false); savedTimerRef.current = null; }, 3000);
  };

  if (loading) {
    return (
      <div className="mx-auto max-w-7xl text-slate-800 space-y-6" aria-label="Loading billing configuration">
        <div className="rounded-2xl bg-white border border-slate-200 p-6 md:p-8 shadow-sm animate-pulse">
          <div className="flex items-center gap-3">
            <div className="h-10 w-10 rounded-2xl bg-slate-200 shrink-0" />
            <div className="space-y-2">
              <div className="h-6 bg-slate-200 rounded w-56" />
              <div className="h-3.5 bg-slate-100 rounded w-72" />
            </div>
          </div>
        </div>
        <div className="animate-pulse space-y-4" aria-hidden="true">
          {[1,2,3].map((i) => (
            <div key={i} className="bg-white rounded-2xl border border-slate-200 p-6 shadow-sm">
              <div className="flex items-center gap-3 mb-5">
                <div className="h-9 w-9 rounded-lg bg-slate-200 shrink-0" />
                <div className="space-y-2">
                  <div className="h-4 w-32 bg-slate-200 rounded" />
                  <div className="h-3 w-48 bg-slate-100 rounded" />
                </div>
              </div>
              <div className="grid grid-cols-1 md:grid-cols-2 gap-5">
                {[1,2,3,4,5,6].map((j) => (
                  <div key={j}>
                    <div className="h-3 w-20 bg-slate-100 rounded mb-2" />
                    <div className="h-10 bg-slate-100 rounded-lg" />
                  </div>
                ))}
              </div>
            </div>
          ))}
        </div>
      </div>
    );
  }

  if (loadFailed) {
    return (
      <div className="mx-auto max-w-7xl text-slate-800 space-y-6">
        <ErrorState title="Couldn't load billing configuration" message={error} onRetry={fetchConfig} />
      </div>
    );
  }

  return (
    <HighlightContext.Provider value={highlightedField}>
    <SharedLockContext.Provider value={!ownsDetails}>
    <div className="mx-auto max-w-7xl text-slate-800 space-y-6">
      <style>{`
        @keyframes fieldHighlightPulse {
          0% { box-shadow: 0 0 0 0 rgba(234, 179, 8, 0.5); border-color: #eab308; }
          50% { box-shadow: 0 0 12px 4px rgba(234, 179, 8, 0.3); border-color: #facc15; }
          100% { box-shadow: 0 0 0 0 rgba(234, 179, 8, 0); border-color: #eab308; }
        }
        .field-highlight-active {
          border-color: #eab308 !important;
          box-shadow: 0 0 8px 2px rgba(234, 179, 8, 0.35);
          animation: fieldHighlightPulse 1s ease-in-out 3;
          transition: box-shadow 0.3s, border-color 0.3s;
        }
      `}</style>
      <DashboardHeader
        title="Billing Configuration"
        subtitle="How your organization invoices, gets paid, charges tax and follows up on late payments"
        icon={Settings2}
        iconGradient="from-[var(--color-brand)] to-[var(--color-brand-700)]"
        crumbs={[{ label: "Billing", href: "/billing" }, { label: "Settings" }]}
        lastUpdated={lastSavedTimestamp}
        primaryAction={
          <div className="flex flex-wrap items-center gap-3">
            {saved && (
              <div className="flex items-center gap-2 px-3 py-1.5 bg-green-50 border border-green-200 rounded-xl text-green-700 text-sm font-medium animate-in fade-in">
                <CheckCircle size={16} />
                <span>Saved Successfully</span>
                {formatLastUpdated(lastSavedTimestamp) && (
                  <span className="text-green-500 font-normal text-xs">
                    at {formatLastUpdated(lastSavedTimestamp)}
                  </span>
                )}
              </div>
            )}
            {showUnsavedWarning && hasChanges && (
              <div className="flex items-center gap-2 px-3 py-1.5 bg-amber-50 border border-amber-200 rounded-xl text-amber-700 text-sm font-medium">
                <AlertCircle size={16} />
                <span>{modifiedFieldsCount} field{modifiedFieldsCount !== 1 ? 's' : ''} modified</span>
                <button onClick={() => { setForm(JSON.parse(JSON.stringify(original))); setFieldStatus({}); setShowUnsavedWarning(false); }} className="ml-2 text-amber-600 underline text-xs hover:text-amber-800 focus:outline-none focus-visible:ring-2 focus-visible:ring-amber-400 rounded">Undo all</button>
              </div>
            )}
          </div>
        }
      />

      {error && (
        <div className="flex items-center gap-3 p-4 bg-red-50 border border-red-200 rounded-2xl text-red-700 text-sm" role="alert">
          <AlertCircle size={18} className="shrink-0" />
          {error}
        </div>
      )}

      {validationResult && (
        <div className="space-y-3">
          <div className={`p-4 border rounded-2xl text-sm ${validationResult.valid ? "bg-green-50 border-green-200" : "bg-amber-50 border-amber-200"}`}>
            <div className="flex items-center justify-between mb-2">
              <div className="flex items-center gap-2 font-medium">
                {validationResult.valid ? <CheckCircle size={16} className="text-green-600" /> : <AlertCircle size={16} className="text-amber-600" />}
                <span className={validationResult.valid ? "text-green-700" : "text-amber-700"}>
                  {validationResult.valid ? "Configuration is valid" : "Configuration needs attention"}
                </span>
              </div>
              <div className="flex items-center gap-3">
                {validationResult.score !== undefined && (
                  <div className="flex items-center gap-2">
                    <span className="text-xs text-slate-500">Score:</span>
                    <span className={`text-sm font-bold ${validationResult.score >= 80 ? "text-green-600" : validationResult.score >= 50 ? "text-amber-600" : "text-red-600"}`}>
                      {validationResult.score}%
                    </span>
                  </div>
                )}
                {!validationResult.valid && (
                  <button onClick={() => setValidationExpanded(!validationExpanded)}
                    className="text-xs text-slate-500 hover:text-slate-700 underline transition-colors">
                    {validationExpanded ? "Hide Details" : "View Details"}
                  </button>
                )}
              </div>
            </div>
            <div className="flex gap-4 text-xs mt-2">
              <span className="text-green-600">{validationResult.passed || 0} passed</span>
              {(validationResult.warnings || 0) > 0 && <span className="text-amber-600">{validationResult.warnings} warnings</span>}
              {(validationResult.errors || 0) > 0 && <span className="text-red-600">{validationResult.errors} errors</span>}
              {validationResult.field_count && <span className="text-slate-500">{validationResult.field_count} fields configured</span>}
            </div>
            {validationExpanded && (
              <>
                {(validationResult.checkDetails?.warnings || []).length > 0 && (
                  <div className="mt-3">
                    <p className="text-xs font-medium text-amber-700 mb-1">Warnings:</p>
                    <ul className="list-none text-xs text-amber-600 space-y-1">
                      {validationResult.checkDetails.warnings.map((w, i) => (
                        <li key={i}
                          onClick={() => w.field && w.field !== 'backend' && w.field !== 'validation' && highlightField(w.field)}
                          className={`flex items-start gap-1.5 px-2 py-1 rounded ${w.field && w.field !== 'backend' && w.field !== 'validation' ? 'cursor-pointer hover:bg-amber-100 transition-colors' : ''}`}
                          title={w.field && w.field !== 'backend' && w.field !== 'validation' ? `Click to navigate to ${w.label || w.field}` : undefined}
                        >
                          <span className="mt-0.5 shrink-0">⚠</span>
                          <span>{w.message || (typeof w === "string" ? w : `${w.label || w.field}: ${w.message}`)}</span>
                          {w.field && w.field !== 'backend' && w.field !== 'validation' && <ArrowRight size={10} className="mt-0.5 shrink-0 text-amber-400" />}
                        </li>
                      ))}
                    </ul>
                  </div>
                )}
                {(validationResult.checkDetails?.errors || []).length > 0 && (
                  <div className="mt-3">
                    <p className="text-xs font-medium text-red-700 mb-1">Errors:</p>
                    <ul className="list-none text-xs text-red-600 space-y-1">
                      {validationResult.checkDetails.errors.map((e, i) => (
                        <li key={i}
                          onClick={() => e.field && highlightField(e.field)}
                          className={`flex items-start gap-1.5 px-2 py-1 rounded ${e.field ? 'cursor-pointer hover:bg-red-100 transition-colors' : ''}`}
                          title={e.field ? `Click to navigate to ${e.label || e.field}` : undefined}
                        >
                          <span className="mt-0.5 shrink-0">✕</span>
                          <span>{e.message || (typeof e === "string" ? e : `${e.label || e.field}: ${e.message}`)}</span>
                          {e.field && <ArrowRight size={10} className="mt-0.5 shrink-0 text-red-400" />}
                        </li>
                      ))}
                    </ul>
                  </div>
                )}
                {(validationResult.checkDetails?.passed || []).length > 0 && (
                  <div className="mt-3">
                    <p className="text-xs font-medium text-green-700 mb-1">Passed Checks:</p>
                    <div className="flex flex-wrap gap-1.5">
                      {validationResult.checkDetails.passed.map((p, i) => (
                        <span key={i} className="inline-flex items-center gap-1 px-2 py-0.5 rounded text-xs bg-green-100 text-green-700">
                          <CheckCircle size={10} /> {p.label || p.field || p}
                        </span>
                      ))}
                    </div>
                  </div>
                )}
                {validationResult.apiErrors?.length > 0 && (
                  <div className="mt-3">
                    <p className="text-xs font-medium text-slate-700 mb-1">Backend validation:</p>
                    <ul className="list-none text-xs text-slate-600 space-y-1">
                      {validationResult.apiErrors.map((e, i) => {
                        const fieldId = parseApiErrorField(e);
                        return (
                          <li key={i}
                            onClick={() => fieldId && highlightField(fieldId)}
                            className={`flex items-start gap-1.5 px-2 py-1 rounded ${fieldId ? 'cursor-pointer hover:bg-slate-100 transition-colors' : ''}`}
                            title={fieldId ? `Click to navigate to ${fieldId}` : undefined}
                          >
                            <span className="mt-0.5 shrink-0">•</span>
                            <span>{e}</span>
                            {fieldId && <ArrowRight size={10} className="mt-0.5 shrink-0 text-slate-500" />}
                          </li>
                        );
                      })}
                    </ul>
                  </div>
                )}
              </>
            )}
          </div>
        </div>
      )}

      {(() => {
        const profileDone = PROFILE_FIELDS.filter((f) => String(form[f] || "").trim()).length;
        const firstMissing = PROFILE_FIELDS.find((f) => !String(form[f] || "").trim());
        const score = validationResult?.score;
        const inv = generateInvoicePreview(form.invoice_prefix, form.invoice_number_format, 1).current;
        const resetLabel = { never: "Never restarts", monthly: "Restarts monthly", quarterly: "Restarts quarterly", annually: "Restarts yearly" }[form.invoice_sequence_reset] || "";
        const supported = Array.isArray(form.supported_currencies) ? form.supported_currencies.length : 0;
        return (
          <KpiGrid count={8} label="Configuration summary">
            <KpiCard label="Readiness" icon={Gauge}
              value={score === undefined ? "Not checked" : `${score}%`}
              hint={score === undefined ? "Click to validate your setup" : validationResult.valid ? "Configuration is valid" : `${validationResult.errors || 0} errors · ${validationResult.warnings || 0} warnings`}
              tone={score === undefined ? "slate" : score >= 80 ? "emerald" : score >= 50 ? "amber" : "rose"}
              progress={score} onClick={validating ? undefined : handleValidate}
              tooltip="Runs the same checks as Validate: required details, numbering, tax and collections" />
            <KpiCard label="Business profile" icon={Building2} value={`${profileDone}/${PROFILE_FIELDS.length}`}
              hint={firstMissing ? "Details missing on invoices" : "Ready for invoices"} tone={firstMissing ? "amber" : "emerald"}
              progress={(profileDone / PROFILE_FIELDS.length) * 100} onClick={() => highlightField(firstMissing || "company_name")}
              tooltip="Company name, billing email and address printed on every invoice" />
            <KpiCard label="Currency" icon={Coins} value={form.default_currency || "—"}
              hint={`${supported} supported · ${form.currency_precision ?? 2} decimals`} tone="sky"
              onClick={() => highlightField("default_currency")} tooltip="Default currency for new products, plans and prices" />
            <KpiCard label="Fiscal year" icon={CalendarRange} value={`${fmtMonthDay(form.fiscal_year_start)} – ${fmtMonthDay(form.fiscal_year_end)}`}
              hint={form.timezone || "UTC"} tone="violet" onClick={() => highlightField("fiscal_year_start")}
              tooltip="Drives the Financial year filter on dashboards and reports" />
            <KpiCard label="Next invoice" icon={Hash} value={inv} hint={form.auto_generate_invoice_number === false ? "Numbers entered by hand" : resetLabel}
              tone="indigo" onClick={() => highlightField("invoice_prefix")} tooltip="How the next invoice number will look" />
            <KpiCard label="Invoices due" icon={CalendarClock} value={`${form.default_due_days || 0} days`}
              hint={form.enable_partial_payments ? "Partial payments accepted" : "Full payment only"} tone="cyan"
              onClick={() => highlightField("default_due_days")} tooltip="Days after issue a new invoice falls due when no payment terms apply" />
            <KpiCard label="Tax" icon={Receipt} value={form.tax_label || "Tax"}
              hint={`${form.tax_calculation_method === "inclusive" ? "Prices include tax" : "Tax added to prices"} · auto ${form.enable_auto_tax_calculation ? "on" : "off"}`}
              tone={form.enable_auto_tax_calculation ? "emerald" : "amber"} onClick={() => highlightField("tax_calculation_method")}
              tooltip="How tax is named and calculated on invoices" />
            <KpiCard label="Collections" icon={AlertCircle} value={form.auto_dunning ? "Automatic" : "Manual"}
              hint={form.auto_dunning ? `${form.dunning_level_count || 0} levels · every ${form.dunning_wait_days || 0} days` : "Reminders sent by hand"}
              tone={form.auto_dunning ? "emerald" : "rose"} onClick={() => highlightField("auto_dunning")}
              tooltip="Whether overdue invoices are chased automatically" />
          </KpiGrid>
        );
      })()}

      <div className="rounded-2xl border border-slate-200 bg-gradient-to-b from-white to-slate-50/95 p-1.5 shadow-sm">
        {/* BUG-25: the active underline sits 6px below its tab. The strip's own
            padding (-m/p-1.5) holds it, or it overflows and adds a vertical scrollbar. */}
        <div className="-m-1.5 flex gap-1 overflow-x-auto overflow-y-hidden p-1.5" role="tablist" aria-label="Billing settings tabs">
          {TABS.map((tab) => {
            const isActive = activeTab === tab.id;
            return (
              <button key={tab.id} id={`tab-${tab.id}`} onClick={() => setActiveTab(tab.id)} role="tab" aria-selected={isActive} aria-controls={`panel-${tab.id}`}
                tabIndex={isActive ? 0 : -1}
                onKeyDown={(e) => {
                  const idx = TABS.findIndex((t) => t.id === tab.id);
                  if (e.key === "ArrowRight") setActiveTab(TABS[(idx + 1) % TABS.length].id);
                  if (e.key === "ArrowLeft") setActiveTab(TABS[(idx - 1 + TABS.length) % TABS.length].id);
                }}
                className={`group relative flex items-center gap-2 whitespace-nowrap rounded-xl px-3.5 py-2 text-sm font-medium transition-all duration-200 max-sm:min-h-11 focus:outline-none focus-visible:ring-2 focus-visible:ring-brand-500/40 ${
                  isActive ? "bg-white text-brand-700 shadow-sm ring-1 ring-brand-100" : "text-slate-500 hover:-translate-y-px hover:bg-white hover:text-slate-800 hover:shadow-sm"
                }`}>
                <span className={`flex h-6 w-6 items-center justify-center rounded-lg transition-colors ${isActive ? "bg-brand-50 text-brand-600" : "bg-slate-100 text-slate-500 group-hover:bg-brand-50 group-hover:text-brand-600"}`}>
                  <tab.icon className="h-3.5 w-3.5" aria-hidden="true" />
                </span>
                {tab.label}
                {tabBadges[tab.id]?.errors > 0 ? (
                  <span className="rounded-full bg-red-100 px-1.5 text-[10px] font-bold text-red-700" title={`${tabBadges[tab.id].errors} to fix`}>
                    <span className="sr-only">, issues: </span>{tabBadges[tab.id].errors}
                  </span>
                ) : tabBadges[tab.id]?.changes > 0 ? (
                  <span className="h-2 w-2 rounded-full bg-amber-400 ring-2 ring-amber-100" title={`${tabBadges[tab.id].changes} unsaved`}>
                    <span className="sr-only">, unsaved changes</span>
                  </span>
                ) : null}
                {isActive && <span aria-hidden="true" className="absolute inset-x-4 -bottom-1.5 h-0.5 rounded-full bg-gradient-to-r from-brand to-brand-hover" />}
              </button>
            );
          })}
        </div>
      </div>

      <p className="-mt-2 flex items-start gap-2 rounded-xl border border-sky-100 bg-sky-50/60 px-3 py-2 text-sm text-sky-900" data-testid="tab-intro">
        <Info size={15} className="mt-0.5 shrink-0 text-sky-500" aria-hidden="true" />
        <span>{TAB_INTROS[activeTab]}</span>
      </p>

      {activeTab === "general" && (
        <div className="space-y-6" role="tabpanel" aria-labelledby="tab-general" id="panel-general">
          <div className="empty:hidden"><CompanyDetails admin={role === "org_admin"} reload={SHARED_SETTINGS.map((k) => original?.[k] ?? "").join("|")} onDone={detailsChosen} /></div>
          <Card title="Business details" icon={Building2}
            description={`Shown in the header of invoices, quotes and customer emails. ${ownsDetails ? "Company details are shared: a change also updates My Organization and your company record." : "Only an Organization Admin can change the company's details. You can change the emails, the logo and the other billing settings."}`}>
            <div className="grid grid-cols-1 gap-x-5 gap-y-5 md:grid-cols-2">
              <Field id="company_name" empty={!String(form.company_name || "").trim()} label="Company Name" description="Your trading name as customers should see it.">
                <Input id="company_name" ariaLabel="Company Name" value={form.company_name} onChange={(e) => update("company_name", e.target.value)} />
              </Field>
              <Field id="website" empty={!String(form.website || "").trim()} label="Website" description="Filling this in suggests billing@ and support@ addresses for your domain." error={fieldErrors.website}>
                <Input id="website" ariaLabel="Website" type="url" placeholder="e.g. https://example.com" value={form.website} onChange={(e) => update("website", e.target.value)} />
              </Field>
              <Field id="billing_email" empty={!String(form.billing_email || "").trim()} label="Billing Email" description="Invoices are sent from and replies go to this address." error={fieldErrors.billing_email}>
                <Input id="billing_email" ariaLabel="Billing Email" type="email" placeholder="e.g. billing@example.com" value={form.billing_email} onChange={(e) => update("billing_email", e.target.value)} />
              </Field>
              <Field id="support_email" empty={!String(form.support_email || "").trim()} label="Support Email" description="Shown to customers as the place to ask questions." error={fieldErrors.support_email}>
                <Input id="support_email" ariaLabel="Support Email" type="email" placeholder="e.g. support@example.com" value={form.support_email} onChange={(e) => update("support_email", e.target.value)} />
              </Field>
              <Field id="billing_phone" empty={!String(form.billing_phone || "").trim()} label="Billing Phone" description="Printed on invoices. Include the country code." error={fieldErrors.billing_phone}>
                <Input id="billing_phone" ariaLabel="Billing Phone" type="tel" placeholder="e.g. +1 555 010 0000" value={form.billing_phone} onChange={phoneInput((e) => update("billing_phone", e.target.value))}
                  onBlur={() => { const problem = billingPhoneProblem(); if (problem) setFieldErrors((prev) => ({ ...prev, billing_phone: problem })); }} />
              </Field>
              <Field id="logo_url" label="Logo URL" description="Upload the picture, or paste a public https:// link to it. Used on invoices, quotes, emails and the public invoice page." error={fieldErrors.logo_url}>
                <LogoField kind="company" value={form.logo_url} onSaved={(url) => logoSaved("logo_url", url)}><div className="flex items-center gap-3">
                  <div className="min-w-0 flex-1">
                    <Input id="logo_url" ariaLabel="Logo URL" type="url" placeholder="e.g. https://example.com/logo.png" value={form.logo_url} onChange={(e) => update("logo_url", e.target.value)} />
                  </div>
                  {/^https?:\/\/.+/.test(form.logo_url || "") && (
                    <img src={form.logo_url} alt="Logo preview" className="h-10 w-16 shrink-0 rounded-md border border-slate-200 bg-white object-contain p-1"
                      onError={(e) => { e.currentTarget.style.visibility = "hidden"; }} onLoad={(e) => { e.currentTarget.style.visibility = "visible"; }} />
                  )}
                </div></LogoField>
              </Field>
            </div>
          </Card>

          <Card title="Business registration" icon={BadgePercent}
            description={form.country
              ? `The identifiers required in ${form.country}. They are printed on invoices and checked by System Health.`
              : "Printed on invoices and checked by System Health. Choose your country under Address to see only the identifiers it uses."}>
            {(() => {
              const cfg = registrationFieldConfig(form.country);
              const help = {
                business_registration_number: "Your official company or business registration number.",
                gst_number: "Goods and Services Tax registration number.",
                vat_number: "Value Added Tax registration number.",
                pan_number: "Permanent Account Number issued by the tax authority.",
                tin_number: "Tax identification or sales-tax permit number.",
              };
              const keys = Object.keys(help).filter((k) => cfg[k].show);
              return (
                <div className="grid grid-cols-1 gap-x-5 gap-y-5 md:grid-cols-2">
                  {keys.map((k) => (
                    <Field key={k} id={k} label={cfg[k].label} description={help[k]} error={badNumbers[k] || fieldErrors[k]}>
                      <Input id={k} ariaLabel={cfg[k].label} value={form[k]} onChange={(e) => update(k, e.target.value)} />
                      <TestNumberNote check={numbers[k]} />
                    </Field>
                  ))}
                </div>
              );
            })()}
          </Card>

          <Card title="Address" icon={MapPin}
            description="Your registered business address, printed on invoices. The country also sets which registration and tax fields apply.">
            <div className="grid grid-cols-1 gap-x-5 gap-y-5 md:grid-cols-2">
              <Field id="address_line1" empty={!String(form.address_line1 || "").trim()} label="Address Line 1" className="md:col-span-2" error={fieldErrors.address_line1}>
                <Input id="address_line1" ariaLabel="Address Line 1" placeholder="Street and number" value={form.address_line1} onChange={(e) => update("address_line1", e.target.value)} />
              </Field>
              <Field id="address_line2" label="Address Line 2" className="md:col-span-2" description="Optional: suite, floor, building.">
                <Input id="address_line2" ariaLabel="Address Line 2" value={form.address_line2} onChange={(e) => update("address_line2", e.target.value)} />
              </Field>
              <Field id="city" empty={!String(form.city || "").trim()} label="City" error={fieldErrors.city}>
                <Input id="city" ariaLabel="City" value={form.city} onChange={(e) => update("city", e.target.value)} />
              </Field>
              <Field id="state" label="State / Province" error={fieldErrors.state}>
                <Input id="state" ariaLabel="State / Province" value={form.state} onChange={(e) => update("state", e.target.value)} />
              </Field>
              <Field id="postal_code" empty={!String(form.postal_code || "").trim()} label="Postal Code" error={fieldErrors.postal_code}>
                <Input id="postal_code" ariaLabel="Postal Code" {...postcodeField(form.postal_code, countryCodeOf(form.country), (v) => update("postal_code", v))} />
                {!fieldErrors.postal_code && postcodeWarning(form.postal_code, countryCodeOf(form.country)) && (
                  <p role="status" className="mt-1 text-xs font-medium text-amber-900">{postcodeWarning(form.postal_code, countryCodeOf(form.country))}</p>
                )}
              </Field>
              <Field id="country" label="Country" error={fieldErrors.country}
                description={form.country && !SUPPORTED_PHASE1.includes(form.country)
                  ? "Automatic regional defaults aren't available for this country yet. Set the regional settings below yourself."
                  : "Changing the country offers matching currency, timezone, tax and fiscal-year defaults."}>
                <Select id="country" value={form.country} onChange={(e) => handleCountryChange(e.target.value)} ariaLabel="Country"
                  options={[{ value: "", label: "Select a country" }, ...[...new Set([...COUNTRY_CHOICES, form.country].filter(Boolean))]]} />
              </Field>
            </div>

            {suggestedDefaults && suggestedDefaults.country === form.country && (
              <div className="mt-5 rounded-xl border border-brand-200 bg-brand-50/50 p-4" role="region" aria-label="Suggested defaults">
                <p className="text-sm font-semibold text-slate-900">Use the recommended settings for {suggestedDefaults.country}?</p>
                <p className="mt-0.5 text-xs text-slate-600">These change regional, numbering and tax settings. Nothing is saved until you click Save Changes.</p>
                <div className="mt-3 grid max-h-56 grid-cols-1 gap-x-6 gap-y-1 overflow-y-auto sm:grid-cols-2">
                  {Object.entries(suggestedDefaults.suggestions).map(([field, newVal]) => {
                    const currentVal = form[field];
                    const hasCurrent = currentVal !== undefined && currentVal !== null && currentVal !== "" && currentVal !== newVal;
                    return (
                      <div key={field} className="flex items-center justify-between gap-3 border-b border-brand-100/70 py-1 text-xs">
                        <span className="capitalize text-slate-600">{field.replace(/_/g, " ")}</span>
                        <span className="flex min-w-0 items-center gap-1.5">
                          {hasCurrent && <span className="truncate text-slate-400 line-through">{Array.isArray(currentVal) ? currentVal.join(", ") : String(currentVal)}</span>}
                          {hasCurrent && <ArrowRight size={10} className="shrink-0 text-slate-400" aria-hidden="true" />}
                          <span className="truncate font-medium text-slate-900">{Array.isArray(newVal) ? newVal.join(", ") : String(newVal)}</span>
                        </span>
                      </div>
                    );
                  })}
                </div>
                <div className="mt-4 flex flex-wrap gap-2">
                  <button type="button" onClick={applySuggestedDefaults} className="rounded-lg bg-brand-600 px-3 py-2 text-sm font-medium text-white hover:bg-brand-700 focus:outline-none focus-visible:ring-2 focus-visible:ring-brand-500/40">
                    Apply recommended settings
                  </button>
                  <button type="button" onClick={keepCurrentSettings} className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm font-medium text-slate-700 hover:bg-slate-50 focus:outline-none focus-visible:ring-2 focus-visible:ring-brand-500/40">
                    Keep my current settings
                  </button>
                </div>
              </div>
            )}
          </Card>

          <Card title="Regional settings" icon={Globe}
            description="Currency, dates and the fiscal year used across documents, dashboards and reports."
            action={form.country && COUNTRY_DEFAULTS[form.country] ? (
              <button type="button" onClick={resetToCountryDefaults}
                className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50 focus:outline-none focus-visible:ring-2 focus-visible:ring-brand-500/40">
                <RotateCcw size={12} aria-hidden="true" /> Use {form.country} defaults
              </button>
            ) : null}>
            <div className="grid grid-cols-1 gap-x-5 gap-y-5 md:grid-cols-2 xl:grid-cols-3">
              <Field id="base_currency" label="Base Currency" description="Your accounting currency. Reports and exchange rates are converted to it.">
                <SearchableSelect id="base_currency" value={form.base_currency} onChange={(v) => update("base_currency", v)}
                  options={CURRENCY_OPTIONS_WITH_INFO} placeholder="Search currency..." />
              </Field>
              <Field id="default_currency" label="Default Currency" description="Pre-selected for new products, plans and prices.">
                <SearchableSelect id="default_currency" value={form.default_currency} onChange={(v) => update("default_currency", v)}
                  options={CURRENCY_OPTIONS_WITH_INFO} placeholder="Search currency..." />
              </Field>
              <Field id="timezone" label="Timezone" description="Decides 'today' for due dates, overdue checks, reports and scheduled jobs." error={fieldErrors.timezone}>
                <Select id="timezone" value={form.timezone} onChange={(e) => update("timezone", e.target.value)} ariaLabel="Timezone"
                  options={[...new Set([form.timezone, ...TIMEZONE_OPTIONS].filter(Boolean))]} />
              </Field>
              <Field id="date_format" label="Date Format" description="Used on invoices, quotes, emails and the public invoice page." error={fieldErrors.date_format}>
                <Select id="date_format" value={form.date_format} onChange={(e) => update("date_format", e.target.value)} ariaLabel="Date Format"
                  options={[...new Set([...DATE_FORMATS, form.date_format].filter(Boolean))].map((f) => ({ value: f, label: `${f}  (${sampleDate(f)})` }))} />
              </Field>
              <Field id="currency_precision" label="Currency Precision" description="Decimal places shown for amounts (0–4).">
                <Input id="currency_precision" ariaLabel="Currency Precision" type="number" value={form.currency_precision} min={0} max={4}
                  onChange={(e) => { const n = parseInt(e.target.value, 10); update("currency_precision", Number.isNaN(n) ? 2 : Math.max(0, Math.min(n, 4))); }} />
              </Field>
              <Field id="currency_symbol_position" label="Currency Symbol Position" description="Where the symbol sits next to an amount.">
                <Select id="currency_symbol_position" value={form.currency_symbol_position} onChange={(e) => update("currency_symbol_position", e.target.value)}
                  ariaLabel="Currency Symbol Position"
                  options={[
                    { value: "before", label: `Before the amount (${formatCurrency(100, form.base_currency, "before")})` },
                    { value: "after", label: `After the amount (${formatCurrency(100, form.base_currency, "after")})` },
                  ]} />
              </Field>
              <Field id="fiscal_year_start" label="Fiscal Year Start" description="MM-DD, e.g. 04-01. Drives the 'Financial year' filter on dashboards and reports." error={fieldErrors.fiscal_year_start}>
                <Input id="fiscal_year_start" ariaLabel="Fiscal Year Start" value={form.fiscal_year_start} onChange={(e) => update("fiscal_year_start", e.target.value)} placeholder="MM-DD" />
              </Field>
              <Field id="fiscal_year_end" label="Fiscal Year End" description="MM-DD, the day before the start, e.g. 03-31." error={fieldErrors.fiscal_year_end}>
                <Input id="fiscal_year_end" ariaLabel="Fiscal Year End" value={form.fiscal_year_end} onChange={(e) => update("fiscal_year_end", e.target.value)} placeholder="MM-DD" />
              </Field>
            </div>

            <dl className="mt-6 grid grid-cols-2 gap-px overflow-hidden rounded-xl border border-slate-200 bg-slate-200 text-sm sm:grid-cols-4" aria-label="How your settings look">
              {[
                ["Amount", formatCurrency(SAMPLE_AMOUNT, form.base_currency, form.currency_symbol_position)],
                ["Number", formatNumber(SAMPLE_AMOUNT, getEffectiveLocale(form.language, form.base_currency), form.currency_precision)],
                ["Today", sampleDate(form.date_format)],
                ["Fiscal year", `${form.fiscal_year_start || "—"} → ${form.fiscal_year_end || "—"}`],
              ].map(([k, v]) => (
                <div key={k} className="bg-slate-50 px-4 py-3">
                  <dt className="text-[11px] font-medium uppercase tracking-wide text-slate-500">{k}</dt>
                  <dd className="mt-0.5 truncate font-medium text-slate-900">{v}</dd>
                </div>
              ))}
            </dl>
          </Card>
        </div>
      )}

      {activeTab === "invoicing" && (
        <div className="space-y-6" role="tabpanel" aria-labelledby="tab-invoicing" id="panel-invoicing">
          <Card title="Document numbering" icon={Hash}
            description="How each document number is built. Changes apply to the next document; numbers already issued never change.">
            <div className={`hidden gap-3 border-b border-slate-100 pb-2 text-[11px] font-medium uppercase tracking-wide text-slate-500 md:grid ${NUMBERING_GRID}`} aria-hidden="true">
              <span>Document</span><span>Prefix</span><span>Format</span><span>Restart numbering</span><span>Example</span>
            </div>
            <div className="divide-y divide-slate-100">
              {NUMBERING_DOCS.map((doc) => {
                const prefixKey = `${doc.key}_prefix`;
                const formatKey = `${doc.key}_number_format`;
                const resetKey = `${doc.key}_sequence_reset`;
                const noun = doc.label.replace(/s$/, "").toLowerCase();
                const formats = [...new Set([...doc.formats, form[formatKey]].filter(Boolean))];
                return (
                  <div key={doc.key} className={`grid grid-cols-1 gap-3 py-4 md:items-start md:py-3 ${NUMBERING_GRID}`} data-field={prefixKey}>
                    <div className="pt-0 text-sm font-semibold text-slate-800 md:pt-2.5">{doc.label}</div>
                    <div>
                      <span className="mb-1 block text-xs text-slate-500 md:hidden">Prefix</span>
                      <Input id={prefixKey} value={form[prefixKey]} onChange={(e) => update(prefixKey, e.target.value)} ariaLabel={`${noun.charAt(0).toUpperCase()}${noun.slice(1)} prefix`} />
                      {fieldErrors[prefixKey] && <p className="mt-1 text-xs text-red-600" role="alert">{fieldErrors[prefixKey]}</p>}
                    </div>
                    <div>
                      <span className="mb-1 block text-xs text-slate-500 md:hidden">Format</span>
                      <Select id={formatKey} value={form[formatKey]} onChange={(e) => update(formatKey, e.target.value)}
                        ariaLabel={`${noun.charAt(0).toUpperCase()}${noun.slice(1)} number format`}
                        options={formats.map((f) => ({ value: f, label: FORMAT_LABELS[f] || f }))} />
                    </div>
                    <div>
                      <span className="mb-1 block text-xs text-slate-500 md:hidden">Restart numbering</span>
                      <Select id={resetKey} value={form[resetKey]} onChange={(e) => update(resetKey, e.target.value)}
                        ariaLabel={`${noun.charAt(0).toUpperCase()}${noun.slice(1)} sequence reset`} options={SEQUENCE_RESET_OPTIONS} />
                    </div>
                    <div className="md:pt-2.5">
                      <span className="mb-1 block text-xs text-slate-500 md:hidden">Example</span>
                      <code className="inline-block max-w-full truncate rounded-md bg-slate-100 px-2 py-1 font-mono text-xs text-slate-800">
                        {generateInvoicePreview(form[prefixKey], form[formatKey], 1).current}
                      </code>
                    </div>
                  </div>
                );
              })}
            </div>
            <div className="mt-4 grid grid-cols-1 gap-3 lg:grid-cols-2">
              <Toggle id="auto_generate_invoice_number" label="Number invoices automatically"
                description="Off lets you type each invoice number yourself."
                checked={form.auto_generate_invoice_number} onChange={() => updateToggle("auto_generate_invoice_number")} />
              <Note tone="warn">Changing a prefix or format part-way through a year can produce numbers out of order. Make changes at the start of a period where possible.</Note>
            </div>
          </Card>

          <Card title="New invoice defaults" icon={Settings2}
            description="What a new invoice starts with. Each invoice can still be changed before it is issued.">
            <div className="grid grid-cols-1 gap-x-5 gap-y-5 md:grid-cols-2">
              <Field id="default_due_days" label="Default Due Days" error={fieldErrors.default_due_days}
                description="Due date = issue date + this many days (1–365). A customer's own payment terms (Customer Settings) take priority.">
                <Input id="default_due_days" type="number" value={form.default_due_days} min={1} max={365} suffix="days"
                  onChange={(e) => update("default_due_days", Math.max(1, Math.min(parseInt(e.target.value, 10) || 30, 365)))} ariaLabel="Default due days" />
              </Field>
              <Field id="payment_reminder_days_before" label="Payment Reminder" error={fieldErrors.payment_reminder_days_before}
                description="Email the customer this many days before the due date. 0 turns reminders off.">
                <Input id="payment_reminder_days_before" type="number" value={form.payment_reminder_days_before} min={0} max={form.default_due_days || 90} suffix="days before"
                  onChange={(e) => {
                    const val = Math.max(0, parseInt(e.target.value, 10) || 0);
                    setFieldErrors((prev) => ({ ...prev, payment_reminder_days_before: val > (form.default_due_days || 30) ? "Can't be more than the default due days." : undefined }));
                    update("payment_reminder_days_before", val);
                  }} ariaLabel="Payment reminder days before due" />
              </Field>
              <Field id="draft_behaviour" label="When an invoice is saved"
                description={form.draft_behaviour === "auto_finalize"
                  ? "Saved invoices are numbered and issued straight away."
                  : "Saved invoices stay as drafts until you issue them."}>
                <Select id="draft_behaviour" value={form.draft_behaviour} onChange={(e) => update("draft_behaviour", e.target.value)} ariaLabel="Draft behaviour"
                  options={[{ value: "save_as_draft", label: "Keep as draft for review" }, { value: "auto_finalize", label: "Issue immediately" }]} />
              </Field>
              <Field id="invoice_template" label="Invoice Layout"
                description={form.invoice_template === "compact"
                  ? "Fewer columns and smaller type: more lines fit on a page. Applies to the web view and PDF."
                  : "Full layout with item code, HSN/SAC and amount in words. Applies to the web view and PDF."}>
                <Select id="invoice_template" value={form.invoice_template} ariaLabel="Invoice template"
                  onChange={(e) => { const v = e.target.value; update("invoice_template", v); update("invoice_pdf_template", v); }}
                  options={[{ value: "standard", label: "Standard" }, { value: "compact", label: "Compact" }]} />
              </Field>
            </div>
          </Card>

          <Card title="Invoice appearance" icon={Eye} description="Optional overrides and which lines appear on the invoice.">
            <div className="grid grid-cols-1 gap-x-5 gap-y-5 md:grid-cols-2">
              <Field id="invoice_logo_url" label="Invoice Logo (optional)" error={fieldErrors.invoice_logo_url}
                description="Only if invoices need a different logo. Leave empty to use the company logo from General.">
                <LogoField kind="invoice" value={form.invoice_logo_url} onSaved={(url) => logoSaved("invoice_logo_url", url)}>
                  <Input id="invoice_logo_url" type="url" value={form.invoice_logo_url} onChange={(e) => update("invoice_logo_url", e.target.value)} ariaLabel="Invoice logo URL" placeholder="https://example.com/invoice-logo.png" />
                </LogoField>
              </Field>
              <Field id="invoice_watermark" label="Watermark (optional)"
                description="Typed text prints on EVERY invoice, whatever its status, on the PDF and the public page (e.g. COPY). Leave empty to show DRAFT, PAID or VOID automatically; an issued invoice then has no watermark.">
                <Input id="invoice_watermark" value={form.invoice_watermark} onChange={(e) => update("invoice_watermark", e.target.value)} ariaLabel="Invoice watermark" placeholder="e.g. COPY" />
              </Field>
            </div>
            <div className="mt-5 grid grid-cols-1 gap-3 md:grid-cols-3">
              <Toggle id="show_tax_breakdown" label="Tax breakdown" description="List each tax rate separately in the totals."
                checked={form.show_tax_breakdown} onChange={() => updateToggle("show_tax_breakdown")} />
              <Toggle id="show_discount" label="Discount line" description="Show the discount amount in the totals."
                checked={form.show_discount} onChange={() => updateToggle("show_discount")} />
              <Toggle id="show_shipping" label="Shipping line" description="Show shipping charges in the totals."
                checked={form.show_shipping} onChange={() => updateToggle("show_shipping")} />
            </div>
          </Card>

          <Card title="Default invoice text" icon={FileText} description="Standard wording added to every new invoice. Leave a box empty to omit it.">
            <div className="grid grid-cols-1 gap-x-5 gap-y-5 md:grid-cols-2">
              <Field id="invoice_notes" label="Notes" description="Pre-filled in the Notes box of a new invoice, e.g. a thank-you message.">
                <Textarea id="invoice_notes" value={form.invoice_notes} onChange={(e) => update("invoice_notes", e.target.value)} rows={3} ariaLabel="Invoice notes" />
              </Field>
              <Field id="invoice_footer" label="Footer" description="Printed at the bottom of every invoice and invoice email, e.g. bank details.">
                <Textarea id="invoice_footer" value={form.invoice_footer} onChange={(e) => update("invoice_footer", e.target.value)} rows={3} ariaLabel="Invoice footer text" />
              </Field>
              <Field id="invoice_terms_and_conditions" label="Terms & Conditions" className="md:col-span-2" description="Printed in the Terms section of the invoice PDF.">
                <Textarea id="invoice_terms_and_conditions" value={form.invoice_terms_and_conditions}
                  onChange={(e) => { update("invoice_terms_and_conditions", e.target.value); update("invoice_terms", e.target.value); }} rows={4} ariaLabel="Terms and conditions" />
              </Field>
            </div>
          </Card>
        </div>
      )}

      {activeTab === "payments" && (
        <div className="space-y-6" role="tabpanel" aria-labelledby="tab-payments" id="panel-payments">
          <Card title="Payment methods shown to customers" icon={CreditCard}
            description="Offline options listed on the public invoice page. Card payments appear automatically once Stripe Connect is set up (Organization → Stripe Connect).">
            <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
              {OFFLINE_PAYMENT_METHODS.map((m) => (
                <Toggle key={m.value} id={`payment_method_${m.value}`} label={m.label} description={m.description}
                  checked={(form.supported_payment_methods || []).includes(m.value)}
                  onChange={() => setForm((prev) => {
                    const current = prev.supported_payment_methods || [];
                    const next = current.includes(m.value) ? current.filter((v) => v !== m.value) : [...current, m.value];
                    return { ...prev, supported_payment_methods: next };
                  })} />
              ))}
            </div>
          </Card>

          <Card title="Payment handling" icon={Wallet} description="What happens when a customer pays.">
            <div className="grid grid-cols-1 gap-3 md:grid-cols-3">
              <Toggle id="auto_send_receipts" label="Email receipts automatically"
                description="Send the customer a receipt when a payment is recorded (needs the Payment received notification on)."
                checked={form.auto_send_receipts} onChange={() => updateToggle("auto_send_receipts")} />
              <Toggle id="enable_partial_payments" label="Accept partial payments"
                description="Allow a payment smaller than the invoice balance; the rest stays due."
                checked={form.enable_partial_payments} onChange={() => updateToggle("enable_partial_payments")} />
              <Toggle id="enable_auto_apply_credits" label="Apply customer credit automatically"
                description="Use a customer's available credit against their new invoices."
                checked={form.enable_auto_apply_credits} onChange={() => updateToggle("enable_auto_apply_credits")} />
            </div>
          </Card>

          <Card title="Exchange rates" icon={RefreshCw}
            description={`Used to convert foreign-currency amounts into your base currency (${form.base_currency}).`}
            action={
              <button type="button" onClick={handleRefreshExchangeRates} disabled={refreshingRates}
                className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50 disabled:cursor-not-allowed disabled:opacity-50 focus:outline-none focus-visible:ring-2 focus-visible:ring-brand-500/40">
                <RefreshCw size={12} className={refreshingRates ? "animate-spin" : ""} aria-hidden="true" />
                {refreshingRates ? "Refreshing..." : "Refresh rates now"}
              </button>
            }>
            <div className="grid grid-cols-1 gap-x-5 gap-y-5 md:grid-cols-2">
              <Field id="exchange_rate_provider" label="Rate Source"
                description={form.exchange_rate_provider === "open_er_api" ? "Rates are downloaded from open.er-api.com." : "Rates are only what you enter or refresh by hand."}>
                <Select id="exchange_rate_provider" value={form.exchange_rate_provider} onChange={(e) => update("exchange_rate_provider", e.target.value)} ariaLabel="Exchange rate provider"
                  options={EXCHANGE_PROVIDER_OPTIONS.some((o) => o.value === form.exchange_rate_provider)
                    ? EXCHANGE_PROVIDER_OPTIONS
                    : [...EXCHANGE_PROVIDER_OPTIONS, { value: form.exchange_rate_provider, label: `${form.exchange_rate_provider} (no live updates)` }]} />
              </Field>
              <div className="md:pt-6">
                <Toggle id="exchange_rate_auto_update" label="Update rates daily"
                  description="Download fresh rates automatically every day from the rate source."
                  checked={form.exchange_rate_auto_update} onChange={() => updateToggle("exchange_rate_auto_update")} />
              </div>
            </div>
            {exchangeRateError && <div className="mt-4 rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-700" role="alert">{exchangeRateError}</div>}
            {exchangeRates?.rates && Object.keys(exchangeRates.rates).length > 0 ? (
              <div className="mt-5">
                <div className="mb-2 flex flex-wrap items-baseline justify-between gap-2">
                  <p className="text-xs font-medium uppercase tracking-wide text-slate-500">Current rates · 1 {exchangeRates.base_currency}</p>
                  {(exchangeRates.last_refreshed || exchangeRates.timestamp) && (
                    <p className="text-xs text-slate-500">Updated {formatDisplayDateTime(exchangeRates.last_refreshed || exchangeRates.timestamp)}</p>
                  )}
                </div>
                <div className="grid max-h-60 grid-cols-2 gap-2 overflow-y-auto sm:grid-cols-3 lg:grid-cols-5">
                  {Object.entries(exchangeRates.rates).map(([code, rate]) => (
                    <div key={code} className="flex items-center justify-between rounded-lg border border-slate-200 px-3 py-2 text-sm">
                      <span className="font-medium text-slate-900">{code}</span>
                      <span className="tabular-nums text-slate-600">{rate}</span>
                    </div>
                  ))}
                </div>
              </div>
            ) : (
              <p className="mt-5 text-sm text-slate-500">No rates loaded yet. Click Refresh rates now to fetch them.</p>
            )}
          </Card>
        </div>
      )}

      {activeTab === "tax" && (
        <div className="space-y-6" role="tabpanel" aria-labelledby="tab-tax" id="panel-tax">
          <Card title="Tax basics" icon={Receipt} description="How tax is added to prices and shown on invoices.">
            <div className="grid grid-cols-1 gap-x-5 gap-y-5 md:grid-cols-3">
              <Field id="tax_calculation_method" label="Prices Are Entered"
                description="Exclusive: tax is added on top of the price. Inclusive: the price already contains tax.">
                <Select id="tax_calculation_method" value={form.tax_calculation_method} onChange={(e) => update("tax_calculation_method", e.target.value)} ariaLabel="Tax calculation method"
                  options={[{ value: "exclusive", label: "Excluding tax (tax added on top)" }, { value: "inclusive", label: "Including tax" }]} />
              </Field>
              <Field id="tax_label" label="Tax Label" description="The name printed for tax, e.g. VAT, GST or Sales Tax.">
                <Input id="tax_label" value={form.tax_label} onChange={(e) => update("tax_label", e.target.value)} ariaLabel="Tax label" />
              </Field>
              <Field id="tax_number" label="Tax Registration Number" description="Printed next to the tax label on invoices." error={badNumbers.tax_number || fieldErrors.tax_number}>
                <Input id="tax_number" value={form.tax_number} onChange={(e) => update("tax_number", e.target.value)} ariaLabel="Tax registration number" />
                <TestNumberNote check={numbers.tax_number} />
              </Field>
            </div>
            <div className="mt-5 grid grid-cols-1 gap-3 md:grid-cols-2">
              <Toggle id="enable_auto_tax_calculation" label="Calculate tax automatically"
                description="Apply the matching tax rate to each line instead of entering tax by hand."
                checked={form.enable_auto_tax_calculation} onChange={() => updateToggle("enable_auto_tax_calculation")} />
              <Toggle id="is_tax_inclusive_default" label="New items include tax"
                description="New products and line items start with tax-inclusive prices."
                checked={form.is_tax_inclusive_default} onChange={() => updateToggle("is_tax_inclusive_default")} />
              <Toggle id="show_tax_on_invoice" label="Show tax on invoices"
                description="Print tax amounts and your tax number on invoices."
                checked={form.show_tax_on_invoice} onChange={() => updateToggle("show_tax_on_invoice")} />
              <Toggle id="require_tax_id_on_invoices" label="Require tax ID"
                description="Block issuing an invoice to a customer who has no tax ID (tax ID, GST, VAT or PAN)."
                checked={form.customer_extra_settings?.require_tax_id_on_invoices === true}
                onChange={() => update("customer_extra_settings", { ...(form.customer_extra_settings || {}), require_tax_id_on_invoices: form.customer_extra_settings?.require_tax_id_on_invoices !== true })} />
            </div>
          </Card>

          <Card title="Tax types" icon={BadgePercent}
            description={COUNTRY_TAX_TYPES[form.country] ? `The tax types that apply in ${form.country}.` : "Turn on each tax type you charge."}>
            <div className="grid grid-cols-1 gap-3 md:grid-cols-3">
              {(() => {
                const c = form.country;
                const vatCountry = c === "United Kingdom" || c === "UAE";
                const all = {
                  gst_enabled: <Toggle id="gst_enabled" key="gst" label="GST" description="Goods and Services Tax." checked={form.gst_enabled} onChange={() => updateToggle("gst_enabled")} />,
                  sales_tax_enabled: <Toggle id="sales_tax_enabled" key="sales" label={vatCountry ? "VAT" : "Sales Tax"} description={vatCountry ? "Value Added Tax." : "State or provincial sales tax."} checked={form.sales_tax_enabled} onChange={() => updateToggle("sales_tax_enabled")} />,
                  service_tax_enabled: <Toggle id="service_tax_enabled" key="service" label="Service Tax" description="Tax on specified services." checked={form.service_tax_enabled} onChange={() => updateToggle("service_tax_enabled")} />,
                };
                return (COUNTRY_TAX_TYPES[c] || Object.keys(all)).map((k) => all[k]);
              })()}
            </div>
          </Card>

          <Card title="Rounding" icon={Percent} description="How amounts and tax are rounded when totals are calculated.">
            <div className="grid grid-cols-1 gap-x-5 gap-y-5 md:grid-cols-3">
              <Field id="rounding_method" label="Rounding Method" description="Applied to line amounts and totals.">
                <Select id="rounding_method" value={form.rounding_method} onChange={(e) => update("rounding_method", e.target.value)} ariaLabel="Rounding method"
                  options={ROUNDING_OPTIONS} />
              </Field>
              <Field id="rounding_precision" label="Rounding Precision" description="Decimal places amounts are rounded to (0–4).">
                <Input id="rounding_precision" type="number" value={form.rounding_precision} min={0} max={4} ariaLabel="Rounding precision"
                  onChange={(e) => { const n = parseInt(e.target.value, 10); update("rounding_precision", Number.isNaN(n) ? 2 : Math.max(0, Math.min(n, 4))); }} />
              </Field>
              <Field id="tax_rounding_method" label="Tax Rounding" description="Round tax on each line, or once on the invoice total.">
                <Select id="tax_rounding_method" value={form.tax_rounding_method} onChange={(e) => update("tax_rounding_method", e.target.value)} ariaLabel="Tax rounding method"
                  options={[{ value: "per_line", label: "Per line" }, { value: "per_invoice", label: "Per invoice total" }]} />
              </Field>
            </div>
          </Card>
        </div>
      )}

      {activeTab === "dunning" && (
        <div className="space-y-6" role="tabpanel" aria-labelledby="tab-dunning" id="panel-dunning">
          <Card title="Overdue invoices" icon={AlertCircle} description="When an unpaid invoice counts as overdue, and the late fee added to it then.">
            <div className="grid grid-cols-1 gap-x-5 gap-y-5 md:grid-cols-3">
              <Field id="grace_period_days" label="Grace Period" description="Days after the due date before an invoice is marked overdue.">
                <Input id="grace_period_days" type="number" value={form.grace_period_days} min={0} max={365} suffix="days" ariaLabel="Grace period days"
                  onChange={(e) => update("grace_period_days", Math.max(0, parseInt(e.target.value, 10) || 0))} />
              </Field>
              <Field id="late_payment_fee_percentage" label="Late Fee (%)" error={fieldErrors.late_payment_fee_percentage}
                description="Percentage of the unpaid amount added once overdue (0–100). 0 for none.">
                <Input id="late_payment_fee_percentage" type="number" value={form.late_payment_fee_percentage} min={0} max={100} step={0.01} suffix="%" ariaLabel="Late payment fee percentage"
                  onChange={(e) => {
                    const val = parseFloat(e.target.value) || 0;
                    setFieldErrors((prev) => ({ ...prev, late_payment_fee_percentage: val > 100 ? "Can't be more than 100%." : val < 0 ? "Can't be negative." : undefined }));
                    update("late_payment_fee_percentage", val);
                  }} />
              </Field>
              <Field id="late_payment_fee_flat" label="Late Fee (Fixed)" description={`A fixed amount in ${lateFeeCurrency}, added once overdue to ${lateFeeCurrency} invoices only. Invoices in other currencies get only the percentage. 0 for none.`}>
                <Input id="late_payment_fee_flat" type="number" value={form.late_payment_fee_flat} {...amountInputProps(lateFeeCurrency)} suffix={lateFeeCurrency} ariaLabel="Late payment fee flat amount"
                  onChange={(e) => update("late_payment_fee_flat", Math.max(0, parseFloat(e.target.value) || 0))} />
              </Field>
            </div>
          </Card>

          <Card title="Dunning reminders" icon={Mail} description="An escalating series of reminder emails for overdue invoices.">
            <Toggle id="auto_dunning" label="Run dunning automatically"
              description="Start the reminder sequence for every overdue invoice without manual action."
              checked={form.auto_dunning} onChange={() => updateToggle("auto_dunning")} />
            <div className="mt-5 grid grid-cols-1 gap-x-5 gap-y-5 md:grid-cols-2">
              <Field id="dunning_level_count" label="Reminder Levels" description="How many reminders are sent, each firmer than the last (1–10).">
                <Input id="dunning_level_count" type="number" value={form.dunning_level_count} min={1} max={10} ariaLabel="Dunning level count"
                  onChange={(e) => update("dunning_level_count", Math.max(1, Math.min(parseInt(e.target.value, 10) || 4, 10)))} />
              </Field>
              <Field id="dunning_wait_days" label="Days Between Reminders" description="Wait this many days before moving to the next level.">
                <Input id="dunning_wait_days" type="number" value={form.dunning_wait_days} min={0} max={90} suffix="days" ariaLabel="Dunning wait days"
                  onChange={(e) => update("dunning_wait_days", Math.max(0, parseInt(e.target.value, 10) || 0))} />
              </Field>
            </div>
            <div className="mt-5">
              <Toggle id="auto_suspend_enabled" label="Suspend service after the final notice"
                description="Pause the customer's subscriptions once the final reminder is sent and the grace period has passed."
                checked={form.auto_suspend_enabled} onChange={() => updateToggle("auto_suspend_enabled")} />
            </div>
          </Card>

          <Card title="Dunning penalties & interest" icon={Percent} description="Charged by the dunning process, in addition to any invoice late fee above.">
            <div className="grid grid-cols-1 gap-x-5 gap-y-5 md:grid-cols-2 xl:grid-cols-4">
              <Field id="penalty_type" label="Penalty Type" description="A one-off penalty per dunning case.">
                <Select id="penalty_type" ariaLabel="Penalty type" value={(form.penalty_settings && form.penalty_settings.type) || "none"}
                  onChange={(e) => update("penalty_settings", { ...(form.penalty_settings || {}), type: e.target.value })}
                  options={[{ value: "none", label: "No penalty" }, { value: "percentage", label: "Percentage of balance" }, { value: "flat", label: "Fixed amount" }]} />
              </Field>
              <Field id="penalty_value" label="Penalty Value" description={form.penalty_settings?.type === "flat" ? `Amount in ${form.base_currency}.` : "Percent of the overdue balance."}>
                <Input id="penalty_value" ariaLabel="Penalty value" type="number" value={(form.penalty_settings && form.penalty_settings.value) || 0} {...(form.penalty_settings?.type === "flat" ? amountInputProps(form.base_currency) : { min: 0, step: 0.01 })}
                  disabled={!form.penalty_settings?.type || form.penalty_settings.type === "none"}
                  onChange={(e) => update("penalty_settings", { ...(form.penalty_settings || {}), value: Math.max(0, parseFloat(e.target.value) || 0) })} />
              </Field>
              <Field id="interest_rate" label="Annual Interest" description="Yearly rate charged on the overdue balance. 0 for none.">
                <Input id="interest_rate" ariaLabel="Interest annual rate" type="number" value={(form.interest_settings && form.interest_settings.annual_rate) || 0} min={0} max={100} step={0.01} suffix="%"
                  onChange={(e) => update("interest_settings", { ...(form.interest_settings || {}), annual_rate: Math.max(0, parseFloat(e.target.value) || 0) })} />
              </Field>
              <Field id="interest_compounding" label="Interest Type" description="Simple: on the balance only. Compound: on balance plus interest.">
                <Select id="interest_compounding" ariaLabel="Interest compounding" value={(form.interest_settings && form.interest_settings.compounding) || "simple"}
                  onChange={(e) => update("interest_settings", { ...(form.interest_settings || {}), compounding: e.target.value })}
                  options={[{ value: "simple", label: "Simple" }, { value: "compound", label: "Compound" }]} />
              </Field>
            </div>
          </Card>

          <Card title="Escalation & payment promises" icon={Shield} description="What happens after the reminders run out, and how long a customer's promise to pay is honoured.">
            <Toggle id="enable_escalation_to_collections" label="Escalate to collections"
              description="Move invoices still unpaid after dunning into the Collections queue."
              checked={form.enable_escalation_to_collections} onChange={() => updateToggle("enable_escalation_to_collections")} />
            <div className="mt-5 grid grid-cols-1 gap-x-5 gap-y-5 md:grid-cols-2">
              <Field id="collections_wait_days" label="Escalate After" description="Days overdue before an invoice moves to collections.">
                <Input id="collections_wait_days" type="number" value={form.collections_wait_days} min={0} max={365} suffix="days" ariaLabel="Collections wait days"
                  disabled={!form.enable_escalation_to_collections}
                  onChange={(e) => update("collections_wait_days", Math.max(0, parseInt(e.target.value, 10) || 0))} />
              </Field>
              <Field id="grace_days" label="Promise-to-Pay Grace" description="Days after a promised payment date before the promise counts as broken.">
                <Input id="grace_days" type="number" value={form.grace_days} min={0} max={365} suffix="days" ariaLabel="Promise to pay grace days"
                  onChange={(e) => update("grace_days", Math.max(0, parseInt(e.target.value, 10) || 0))} />
              </Field>
            </div>
          </Card>
        </div>
      )}

      {activeTab === "notifications" && (
        <div className="space-y-6" role="tabpanel" aria-labelledby="tab-notifications" id="panel-notifications">
          <Card title="Team notifications" icon={Bell}
            description="Choose the events that create a notification in the bell for organization and billing admins. Each person can still mark them read or clear them.">
            <div className="grid grid-cols-1 gap-3 md:grid-cols-2 xl:grid-cols-3">
              {NOTIFICATION_EVENTS.map((n) => (
                <Toggle key={n.id} id={n.id} label={n.label} description={n.description} checked={form[n.id]} onChange={() => updateToggle(n.id)} />
              ))}
            </div>
          </Card>
        </div>
      )}

      {activeTab === "advanced" && (
        <div className="space-y-6" role="tabpanel" aria-labelledby="tab-advanced" id="panel-advanced">
          <Card title="Billing features" icon={Shield}
            description="A feature that is off is hidden from the menu and can't be used. Records already created are kept and come back when you turn it on again.">
            <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
              {FEATURE_MODULES.map((f) => (
                <Toggle key={f.id} id={f.id} label={f.label} description={f.description} checked={form[f.id]} onChange={() => updateToggle(f.id)} />
              ))}
            </div>
          </Card>
        </div>
      )}

      {activeTab === "administration" && (
        <div role="tabpanel" aria-labelledby="tab-administration" id="panel-administration">
          <AdministrationPanel onFix={highlightField} />
        </div>
      )}

      <p className="px-1 text-xs text-slate-500">
        Changes apply to new invoices, quotes and payments. Documents already issued keep the settings they were created with.
      </p>

      {/* Validate / Reset / Save stay pinned at the bottom while the tabs scroll.
          Phones: Save plus a "⋯" menu with Validate and Reset (same handlers;
          Reset still asks for a second tap, shown as "Confirm Reset"). */}
      <SettingsSaveBar hasChanges={hasChanges} saved={saved}>
        {isPhone ? (
          <>
            <OverflowMenu
              direction="up"
              items={[
                { key: "validate", label: "Validate", icon: Check, disabled: validating, onClick: handleValidate },
                { key: "reset", label: confirmReset ? "Confirm Reset" : "Reset", icon: RotateCcw, danger: confirmReset, disabled: !hasChanges, onClick: handleReset },
              ]}
            />
            <button onClick={handleSave} disabled={saving || !hasChanges || blocked} title={blocked ? "Correct the highlighted number first." : undefined}
              className="flex items-center gap-2 px-5 py-2.5 bg-gradient-to-r from-[var(--color-brand)] to-[var(--color-brand-700)] text-white rounded-xl text-sm font-medium hover:shadow-lg transition-all disabled:opacity-50 disabled:cursor-not-allowed focus:outline-none focus-visible:ring-2 focus-visible:ring-[var(--color-brand)]/50 focus-visible:ring-offset-1">
              {saving ? <RefreshCw size={16} className="animate-spin" /> : <Save size={16} />}
              {saving ? "Saving..." : "Save Changes"}
            </button>
          </>
        ) : (
          <>
            <button onClick={handleValidate} disabled={validating}
              className="flex items-center gap-2 px-3.5 py-2 rounded-xl bg-slate-50 border border-slate-200 hover:bg-slate-100 text-slate-700 text-xs font-medium transition-colors disabled:opacity-50 shadow-sm focus:outline-none focus-visible:ring-2 focus-visible:ring-[var(--color-brand)]/50">
              <Check size={14} />
              Validate
            </button>
            <button onClick={handleReset} disabled={!hasChanges}
              className={`flex items-center gap-2 px-3.5 py-2 rounded-xl border text-xs font-medium transition-colors disabled:opacity-50 disabled:cursor-not-allowed shadow-sm focus:outline-none focus-visible:ring-2 focus-visible:ring-[var(--color-brand)]/50 ${
                confirmReset
                  ? "border-red-300 bg-red-50 text-red-700"
                  : "border-slate-200 bg-slate-50 text-slate-700 hover:bg-slate-100"
              }`}>
              <RotateCcw size={14} />
              {confirmReset ? "Confirm Reset" : "Reset"}
            </button>
            <button onClick={handleSave} disabled={saving || !hasChanges || blocked} title={blocked ? "Correct the highlighted number first." : undefined}
              className="flex items-center gap-2 px-5 py-2.5 bg-gradient-to-r from-[var(--color-brand)] to-[var(--color-brand-700)] text-white rounded-xl text-sm font-medium hover:shadow-lg transition-all disabled:opacity-50 disabled:cursor-not-allowed focus:outline-none focus-visible:ring-2 focus-visible:ring-[var(--color-brand)]/50 focus-visible:ring-offset-1">
              {saving ? <RefreshCw size={16} className="animate-spin" /> : <Save size={16} />}
              {saving ? "Saving..." : "Save Changes"}
            </button>
          </>
        )}
      </SettingsSaveBar>
    </div>
    </SharedLockContext.Provider>
    </HighlightContext.Provider>
  );
}

/* ── Administration Panel ──────────────────────────────────────────────── */

// SMTP reachability is served from a short server-side cache: say when it
// was last checked so a cached "healthy" is never mistaken for a live probe.
export function freshnessNote(details, now = Date.now()) {
  if (!details?.checked_at) return null;
  const mins = Math.max(0, Math.round((now - (parseInstant(details.checked_at)?.getTime() ?? now)) / 60000));
  const when = mins === 0 ? "checked just now" : `checked ${mins} min ago`;
  return details.stale ? `${when} (refreshing)` : when;
}

// Diagnostics payloads may carry a malformed/empty timestamp (or a stale
// pre-fix JSON-string cache); render "—" instead of the browser's
// "Invalid Date" so Appearance never shows junk values.
export function formatDiagDate(value) {
  if (!value) return "—";
  const parsed = parseInstant(value);
  return parsed ? parsed.toLocaleDateString() : "—";
}

function HealthStatusBadge({ status }) {
  const classes = {
    healthy: "bg-green-100 text-green-700 border-green-200",
    warning: "bg-amber-100 text-amber-700 border-amber-200",
    critical: "bg-red-100 text-red-700 border-red-200",
    unknown: "bg-slate-100 text-slate-500 border-slate-200",
  };
  const icons = {
    healthy: <CheckCircle size={12} />,
    warning: <AlertCircle size={12} />,
    critical: <AlertCircle size={12} />,
    unknown: <AlertCircle size={12} />,
  };
  // Backend health checks also report "degraded" / "down".
  const aliases = { degraded: "warning", down: "critical" };
  const raw = (status || "unknown").toLowerCase();
  const s = aliases[raw] || raw;
  return (
    <span className={`inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-xs font-medium border ${classes[s] || classes.unknown}`}>
      {icons[s] || icons.unknown}
      {s === "critical" ? "Failed" : s.charAt(0).toUpperCase() + s.slice(1)}
    </span>
  );
}

function AdminCard(props) {
  return <Card {...props} />;
}

function AdministrationPanel({ onFix }) {
  const [health, setHealth] = useState(null);
  const [healthLoading, setHealthLoading] = useState(false);
  const [healthError, setHealthError] = useState(null);

  const [smtpForm, setSmtpForm] = useState({ recipient_email: "", test_subject: "Billing SMTP Test" });
  const [smtpResult, setSmtpResult] = useState(null);
  const [smtpLoading, setSmtpLoading] = useState(false);
  const [smtpError, setSmtpError] = useState(null);

  const [templates, setTemplates] = useState([]);
  const [templatesLoading, setTemplatesLoading] = useState(false);
  const [templatesError, setTemplatesError] = useState(null);
  const [previewTemplate, setPreviewTemplate] = useState(null);
  const [previewData, setPreviewData] = useState(null);
  const [previewLoading, setPreviewLoading] = useState(false);
  const [previewError, setPreviewError] = useState(null);
  const [previewVariables, setPreviewVariables] = useState("{}");

  const [numberingDiag, setNumberingDiag] = useState(null);
  const [numberingDiagLoading, setNumberingDiagLoading] = useState(false);

  const [taxDiag, setTaxDiag] = useState(null);
  const [taxDiagLoading, setTaxDiagLoading] = useState(false);

  const [exchangeDiag, setExchangeDiag] = useState(null);
  const [exchangeDiagLoading, setExchangeDiagLoading] = useState(false);

  const [enhancedValidation, setEnhancedValidation] = useState(null);
  const [enhancedValidationLoading, setEnhancedValidationLoading] = useState(false);

  // Opening the panel uses the cached check; the Refresh button asks for a
  // live one (fresh=true bypasses the server's SMTP reachability cache).
  const loadHealth = useCallback(async (fresh = false) => {
    setHealthLoading(true);
    setHealthError(null);
    try {
      const data = await settingsApi.getHealth(fresh);
      setHealth(data);
    } catch (err) {
      setHealthError(err.message || "Failed to load health status");
    } finally {
      setHealthLoading(false);
    }
  }, []);

  const loadTemplates = useCallback(async () => {
    setTemplatesLoading(true);
    setTemplatesError(null);
    try {
      const data = await settingsApi.listEmailTemplates();
      setTemplates(Array.isArray(data) ? data : []);
    } catch (err) {
      setTemplatesError(err.message || "Failed to load templates");
    } finally {
      setTemplatesLoading(false);
    }
  }, []);

  const loadNumberingDiag = useCallback(async () => {
    setNumberingDiagLoading(true);
    try {
      const data = await settingsApi.getNumberingDiagnostics();
      setNumberingDiag(Array.isArray(data) ? data : []);
    } catch (err) {
      setNumberingDiag({ error: err.message || "Failed to load numbering diagnostics" });
    } finally {
      setNumberingDiagLoading(false);
    }
  }, []);

  const loadTaxDiag = useCallback(async () => {
    setTaxDiagLoading(true);
    try {
      const data = await settingsApi.getTaxDiagnostics();
      setTaxDiag(Array.isArray(data) ? data : []);
    } catch (err) {
      setTaxDiag({ error: err.message || "Failed to load tax diagnostics" });
    } finally {
      setTaxDiagLoading(false);
    }
  }, []);

  const loadExchangeDiag = useCallback(async () => {
    setExchangeDiagLoading(true);
    try {
      const data = await settingsApi.getExchangeRateDiagnostics();
      setExchangeDiag(data);
    } catch (err) {
      setExchangeDiag({ error: err.message || "Failed to load exchange rate diagnostics" });
    } finally {
      setExchangeDiagLoading(false);
    }
  }, []);

  const handleTestSmtp = useCallback(async () => {
    if (!smtpForm.recipient_email) return;
    setSmtpLoading(true);
    setSmtpError(null);
    setSmtpResult(null);
    try {
      const data = await settingsApi.testSmtp(smtpForm);
      setSmtpResult(data);
    } catch (err) {
      setSmtpError(err.message || "SMTP test failed");
    } finally {
      setSmtpLoading(false);
    }
  }, [smtpForm]);

  // B10: the preview panel renders below the whole template list, so a click
  // near the top looked like it did nothing -- bring the panel into view.
  // Only the latest click may fill it (clicking A then B could show A's
  // preview under B's name), and invalid variables JSON is reported instead
  // of being silently ignored.
  const previewPanelRef = useRef(null);
  const beginPreviewRequest = useLatestRequest();
  const handlePreviewTemplate = useCallback(async (name) => {
    const isCurrent = beginPreviewRequest();
    setPreviewTemplate(name);
    setPreviewError(null);
    setPreviewData(null);
    setTimeout(() => previewPanelRef.current?.scrollIntoView?.({ behavior: "smooth", block: "start" }), 0);
    let vars = {};
    const raw = (previewVariables || "").trim();
    if (raw) {
      try { vars = JSON.parse(raw); } catch { vars = null; }
      if (vars === null || typeof vars !== "object" || Array.isArray(vars)) {
        setPreviewError('Template variables must be a JSON object, e.g. {"customer_name": "Jane"}.');
        return;
      }
    }
    setPreviewLoading(true);
    try {
      const data = await settingsApi.previewEmailTemplate(name, vars);
      if (!isCurrent()) return;
      setPreviewData(data);
    } catch (err) {
      if (!isCurrent()) return;
      setPreviewError(err.message || "Failed to load template preview");
    } finally {
      if (isCurrent()) setPreviewLoading(false);
    }
  }, [previewVariables, beginPreviewRequest]);

  const handleEnhancedValidation = useCallback(async () => {
    setEnhancedValidationLoading(true);
    setEnhancedValidation(null);
    try {
      const data = await settingsApi.validateFull();
      setEnhancedValidation(data);
    } catch (err) {
      setEnhancedValidation({ error: err.message || "Enhanced validation failed" });
    } finally {
      setEnhancedValidationLoading(false);
    }
  }, []);

  React.useEffect(() => {
    loadHealth();
    loadTemplates();
  }, [loadHealth, loadTemplates]);

  const StatusLine = ({ label, status, detail }) => (
    <div className="flex items-center justify-between py-2 border-b border-slate-50 last:border-0">
      <span className="text-sm text-slate-600">{label}</span>
      <div className="flex items-center gap-2">
        <HealthStatusBadge status={status} />
        {detail && <span className="text-xs text-slate-500">{detail}</span>}
      </div>
    </div>
  );

  return (
    <div className="space-y-6">
      {/* Health Dashboard */}
      <AdminCard title="System Health" description="Live status of the services billing depends on, and a readiness score for your settings." icon={Thermometer} action={
        <button onClick={() => loadHealth(true)} disabled={healthLoading}
          className="inline-flex items-center gap-1 px-3 py-1.5 text-xs font-medium border border-slate-200 rounded-lg hover:bg-slate-50 disabled:opacity-50 transition-colors">
          <RefreshCw size={12} className={healthLoading ? "animate-spin" : ""} />
          Refresh
        </button>
      }>
        {healthLoading && !health ? (
          <div className="animate-pulse space-y-3">
            <div className="h-4 bg-slate-200 rounded w-1/3" />
            <div className="h-4 bg-slate-200 rounded w-1/2" />
            <div className="h-4 bg-slate-200 rounded w-2/3" />
          </div>
        ) : healthError ? (
          <div className="flex items-center gap-2 p-3 bg-red-50 border border-red-200 rounded-lg text-sm text-red-700">
            <AlertCircle size={14} /> {healthError}
          </div>
        ) : health ? (
          <div className="space-y-4">
            <div className="flex items-center gap-3">
              <span className="text-sm font-medium text-slate-700">Overall Status:</span>
              <HealthStatusBadge status={health.overall_status} />
              {health.readiness_score !== undefined && (
                <span className="text-xs text-slate-500">
                  Readiness Score: <span className="font-semibold text-slate-700">{health.readiness_score}%</span>
                </span>
              )}
            </div>
            {health.components && health.components.length > 0 && (
              <div className="bg-slate-50 rounded-xl p-4">
                <p className="text-xs font-semibold text-slate-500 uppercase tracking-wider mb-3">Components</p>
                <div className="space-y-1">
                  {health.components.map((comp, i) => (
                    <StatusLine key={i}
                      label={comp.name || comp.component || `Component #${i + 1}`}
                      status={comp.status}
                      detail={[comp.detail || comp.message, freshnessNote(comp.details)].filter(Boolean).join(" · ")} />
                  ))}
                </div>
              </div>
            )}
            {(() => {
              const readiness = (health.components || []).find((c) => c.name === "configuration_readiness");
              const b = readiness?.details?.breakdown;
              if (!b) return null;
              const issues = readiness.details.issues || [];
              return (
                <div className="bg-slate-50 rounded-xl p-4" data-testid="readiness-breakdown">
                  <p className="text-xs font-semibold text-slate-500 uppercase tracking-wider mb-1">How the {b.final_score}% readiness score is made</p>
                  <p className="text-xs text-slate-500 mb-3">{readiness.details.thresholds}. Each section is scored 0-100 and weighted; errors and warnings then subtract points.</p>
                  <table className="w-full text-xs">
                    <thead>
                      <tr className="text-left text-slate-500">
                        <th className="py-1 pr-2 font-medium">Section</th><th className="py-1 pr-2 font-medium">Weight</th>
                        <th className="py-1 pr-2 font-medium">Section score</th><th className="py-1 pr-2 font-medium">Points</th>
                        <th className="py-1 pr-2 font-medium">Points lost</th><th className="py-1 font-medium">Status</th>
                      </tr>
                    </thead>
                    <tbody>
                      {b.sections.map((sec) => (
                        <tr key={sec.section} className="border-t border-slate-200" data-testid={`readiness-section-${sec.section}`}>
                          <td className="py-1.5 pr-2 font-medium text-slate-700">{sec.label}</td>
                          <td className="py-1.5 pr-2">{sec.weight}</td>
                          <td className="py-1.5 pr-2">{sec.score}</td>
                          <td className="py-1.5 pr-2">{sec.points}</td>
                          <td className="py-1.5 pr-2">{sec.points_lost > 0 ? <span className="font-semibold text-amber-700">-{sec.points_lost}</span> : "0"}</td>
                          <td className="py-1.5"><HealthStatusBadge status={sec.status} /></td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                  <p className="mt-2 text-xs text-slate-600">
                    Base {b.base_score} − errors {b.error_penalty.points} ({b.error_penalty.count}) − warnings {b.warning_penalty.points} ({b.warning_penalty.count}) = <strong>{b.final_score}</strong>
                  </p>
                  {issues.length > 0 && (
                    <ul className="mt-3 space-y-2" data-testid="readiness-issues">
                      {issues.map((i, idx) => (
                        <li key={`${i.field}-${idx}`} className="rounded-lg border border-amber-200 bg-amber-50 p-3 text-xs text-amber-900">
                          <div className="flex items-start justify-between gap-3">
                            <div>
                              <p className="font-semibold">{i.message}</p>
                              {i.fix && <p className="mt-0.5">{i.fix}</p>}
                            </div>
                            {onFix && (
                              <button type="button" onClick={() => onFix(i.field)} aria-label={`Fix ${i.field}`}
                                className="shrink-0 rounded-md border border-amber-300 bg-white px-2 py-1 font-medium text-amber-800 hover:bg-amber-100">Fix</button>
                            )}
                          </div>
                        </li>
                      ))}
                    </ul>
                  )}
                </div>
              );
            })()}
            <p className="text-xs text-slate-500">Checked at: {health.checked_at_local ? health.checked_at_local : health.checked_at ? formatDisplayDateTime(health.checked_at) : "—"}</p>
          </div>
        ) : (
          <div className="flex items-center gap-2 p-3 bg-slate-50 border border-slate-200 rounded-lg text-sm text-slate-500">
            <Server size={14} /> Click refresh to check system health
          </div>
        )}
      </AdminCard>

      {/* SMTP Test */}
      <AdminCard title="SMTP Test" description="Send a test email to confirm invoice and reminder emails can be delivered." icon={Mail}>
        <div className="space-y-4">
          <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
            <div>
              <label className="block text-xs font-medium text-slate-600 mb-1">Recipient Email</label>
              <input type="email" value={smtpForm.recipient_email} onChange={(e) => setSmtpForm((p) => ({ ...p, recipient_email: e.target.value }))}
                placeholder="test@example.com"
                className="w-full px-3 py-2 border border-slate-200 rounded-lg text-sm focus:outline-none focus:ring-2 focus:ring-brand/30/20" />
            </div>
            <div>
              <label className="block text-xs font-medium text-slate-600 mb-1">Test Subject (optional)</label>
              <input type="text" value={smtpForm.test_subject} onChange={(e) => setSmtpForm((p) => ({ ...p, test_subject: e.target.value }))}
                placeholder="Billing SMTP Test"
                className="w-full px-3 py-2 border border-slate-200 rounded-lg text-sm focus:outline-none focus:ring-2 focus:ring-brand/30/20" />
            </div>
          </div>
          <button onClick={handleTestSmtp} disabled={smtpLoading || !smtpForm.recipient_email}
            className="inline-flex items-center gap-2 px-4 py-2 bg-slate-700 text-white text-sm font-medium rounded-lg hover:bg-slate-800 disabled:opacity-50 disabled:cursor-not-allowed transition-colors">
            {smtpLoading ? <RefreshCw size={14} className="animate-spin" /> : <Mail size={14} />}
            {smtpLoading ? "Testing..." : "Send Test Email"}
          </button>
          {smtpError && (
            <div className="p-3 bg-red-50 border border-red-200 rounded-lg text-sm text-red-700 flex items-start gap-2">
              <AlertCircle size={14} className="mt-0.5 shrink-0" /> {smtpError}
            </div>
          )}
          {smtpResult && (
            <div className="space-y-3 p-4 bg-slate-50 rounded-xl border border-slate-100">
              <div className={`flex items-center gap-2 text-sm font-medium ${smtpResult.success ? "text-green-700" : "text-red-700"}`}>
                {smtpResult.success ? <CheckCircle size={16} /> : <AlertCircle size={16} />}
                {smtpResult.success ? "SMTP connection successful" : "SMTP connection failed"}
              </div>
              {smtpResult.message && <p className="text-xs text-slate-500">{smtpResult.message}</p>}
              <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3 text-xs">
                <div className="p-2 bg-white rounded-lg border border-slate-100">
                  <span className="text-slate-500 block">Connection</span>
                  <HealthStatusBadge status={smtpResult.connection?.ok ? "healthy" : "critical"} />
                  {smtpResult.connection?.message && <p className="text-slate-500 mt-1">{smtpResult.connection.message}</p>}
                </div>
                <div className="p-2 bg-white rounded-lg border border-slate-100">
                  <span className="text-slate-500 block">TLS</span>
                  <HealthStatusBadge status={smtpResult.tls?.ok ? "healthy" : "critical"} />
                  {smtpResult.tls?.message && <p className="text-slate-500 mt-1">{smtpResult.tls.message}</p>}
                </div>
                <div className="p-2 bg-white rounded-lg border border-slate-100">
                  <span className="text-slate-500 block">Authentication</span>
                  <HealthStatusBadge status={smtpResult.authentication?.ok ? "healthy" : "critical"} />
                  {smtpResult.authentication?.message && <p className="text-slate-500 mt-1">{smtpResult.authentication.message}</p>}
                </div>
                <div className="p-2 bg-white rounded-lg border border-slate-100">
                  <span className="text-slate-500 block">Test Email</span>
                  <HealthStatusBadge status={smtpResult.test_email_sent?.ok ? "healthy" : "warning"} />
                  {smtpResult.test_email_sent?.message && <p className="text-slate-500 mt-1">{smtpResult.test_email_sent.message}</p>}
                </div>
              </div>
              {smtpResult.sender_identity && (
                <div className="p-2 bg-white rounded-lg border border-slate-100 text-xs">
                  <span className="text-slate-500 block">Sender Identity</span>
                  <HealthStatusBadge status={smtpResult.sender_identity?.ok ? "healthy" : "warning"} />
                  {smtpResult.sender_identity?.message && <p className="text-slate-500 mt-1">{smtpResult.sender_identity.message}</p>}
                </div>
              )}
            </div>
          )}
        </div>
      </AdminCard>

      {/* Email Templates */}
      <AdminCard title="Email Templates" description="Preview the emails your customers receive." icon={Eye} action={
        <button onClick={loadTemplates} disabled={templatesLoading}
          className="inline-flex items-center gap-1 px-3 py-1.5 text-xs font-medium border border-slate-200 rounded-lg hover:bg-slate-50 disabled:opacity-50 transition-colors">
          <RefreshCw size={12} className={templatesLoading ? "animate-spin" : ""} />
          Refresh
        </button>
      }>
        {templatesLoading && templates.length === 0 ? (
          <div className="animate-pulse space-y-2">
            {[1,2,3].map((i) => <div key={i} className="h-10 bg-slate-100 rounded-lg" />)}
          </div>
        ) : templatesError ? (
          <div className="flex items-center gap-2 p-3 bg-red-50 border border-red-200 rounded-lg text-sm text-red-700">
            <AlertCircle size={14} /> {templatesError}
          </div>
        ) : templates.length === 0 ? (
          <div className="p-3 bg-slate-50 border border-slate-200 rounded-lg text-sm text-slate-500 text-center">No email templates found</div>
        ) : (
          <div className="space-y-2">
            <div className="divide-y divide-slate-100">
              {templates.map((tpl, i) => (
                <div key={tpl.name || i} className="flex items-center justify-between py-2.5">
                  <div className="min-w-0 flex-1">
                    <p className="text-sm font-medium text-slate-800 truncate">{tpl.name}</p>
                    <p className="text-xs text-slate-500">
                      {tpl.size_bytes ? `${(tpl.size_bytes / 1024).toFixed(1)} KB` : ""}
                      {tpl.last_modified ? ` · ${formatDisplayDate(tpl.last_modified)}` : ""}
                    </p>
                  </div>
                  <button onClick={() => handlePreviewTemplate(tpl.name)}
                    className="inline-flex items-center gap-1 px-3 py-1.5 text-xs font-medium text-slate-600 border border-slate-200 rounded-lg hover:bg-slate-50 transition-colors shrink-0 ml-3">
                    <Eye size={12} /> Preview
                  </button>
                </div>
              ))}
            </div>

            {/* Template Preview Modal */}
            {previewTemplate && (
              <div ref={previewPanelRef} className="mt-4 p-4 bg-slate-50 rounded-xl border border-slate-200 scroll-mt-24" role="region" aria-label={`Preview of ${previewTemplate} template`}>
                <div className="flex items-center justify-between mb-3">
                  <h4 className="text-sm font-semibold text-slate-800">Preview: {previewTemplate}</h4>
                  <button onClick={() => { setPreviewTemplate(null); setPreviewData(null); setPreviewError(null); }} aria-label="Close preview"
                    className="text-slate-500 hover:text-slate-600"><X size={16} /></button>
                </div>
                <div className="mb-3">
                  <label htmlFor="preview-variables" className="block text-xs font-medium text-slate-600 mb-1">Template Variables (JSON)</label>
                  <div className="flex gap-2">
                    <input id="preview-variables" type="text" value={previewVariables} onChange={(e) => setPreviewVariables(e.target.value)}
                      placeholder='{"customer_name": "John", "invoice_number": "INV-001"}'
                      className="flex-1 px-3 py-1.5 border border-slate-200 rounded-lg text-xs font-mono focus:outline-none focus:ring-2 focus:ring-brand/30/20" />
                    <button onClick={() => handlePreviewTemplate(previewTemplate)} disabled={previewLoading}
                      className="px-3 py-1.5 text-xs font-medium bg-slate-700 text-white rounded-lg hover:bg-slate-800 disabled:opacity-50 transition-colors">
                      {previewLoading ? "Loading..." : "Apply"}
                    </button>
                  </div>
                </div>
                {previewLoading && <div className="animate-pulse h-32 bg-slate-200 rounded-lg" />}
                {previewError && <p role="alert" className="text-xs text-red-600">{previewError}</p>}
                {previewData && !previewLoading && (
                  <div className="space-y-3">
                    <div className="flex gap-3 text-xs">
                      <div className="p-2 bg-white rounded border border-slate-100">
                        <span className="text-slate-500 block">Subject</span>
                        <span className="font-medium text-slate-700">{previewData.subject || "—"}</span>
                      </div>
                      {previewData.variables_found?.length > 0 && (
                        <div className="p-2 bg-white rounded border border-slate-100">
                          <span className="text-slate-500 block">Variables Found</span>
                          <span className="font-medium text-slate-700">{previewData.variables_found.join(", ")}</span>
                        </div>
                      )}
                      {previewData.variables_missing?.length > 0 && (
                        <div className="p-2 bg-amber-50 rounded border border-amber-200">
                          <span className="text-amber-600 block">Missing Variables</span>
                          <span className="font-medium text-amber-700">{previewData.variables_missing.join(", ")}</span>
                        </div>
                      )}
                    </div>
                    {previewData.rendered_html && (
                      <div className="border border-slate-200 rounded-lg overflow-hidden">
                        <div className="px-3 py-1.5 bg-slate-100 border-b border-slate-200 flex items-center gap-2">
                          <FileText size={12} className="text-slate-500" />
                          <span className="text-xs text-slate-500">Rendered HTML Preview</span>
                        </div>
                        {/* Sandboxed iframe: template <style> rules (body, table, a…) must not
                            restyle the app, and template markup can never run scripts. */}
                        <iframe
                          title={`Preview of ${previewData.template_name}`}
                          sandbox=""
                          srcDoc={previewData.rendered_html}
                          className="block w-full h-96 bg-white"
                        />
                      </div>
                    )}
                    {previewData.html_content && !previewData.rendered_html && (
                      <div className="border border-slate-200 rounded-lg overflow-hidden">
                        <div className="px-3 py-1.5 bg-slate-100 border-b border-slate-200 flex items-center gap-2">
                          <FileText size={12} className="text-slate-500" />
                          <span className="text-xs text-slate-500">HTML Content</span>
                        </div>
                        <pre className="p-3 bg-white max-h-48 overflow-auto text-xs text-slate-600 font-mono whitespace-pre-wrap">{previewData.html_content}</pre>
                      </div>
                    )}
                  </div>
                )}
              </div>
            )}
          </div>
        )}
      </AdminCard>

      {/* Numbering Diagnostics */}
      <AdminCard title="Numbering Diagnostics" description="Inspect the current document number sequences." icon={Hash} action={
        <button onClick={loadNumberingDiag} disabled={numberingDiagLoading}
          className="inline-flex items-center gap-1 px-3 py-1.5 text-xs font-medium border border-slate-200 rounded-lg hover:bg-slate-50 disabled:opacity-50 transition-colors">
          <RefreshCw size={12} className={numberingDiagLoading ? "animate-spin" : ""} />
          Load
        </button>
      }>
        {numberingDiagLoading ? (
          <div className="animate-pulse space-y-2">
            {[1,2,3].map((i) => <div key={i} className="h-10 bg-slate-100 rounded-lg" />)}
          </div>
        ) : numberingDiag?.error ? (
          <div className="flex items-center gap-2 p-3 bg-red-50 border border-red-200 rounded-lg text-sm text-red-700"><AlertCircle size={14} /> {numberingDiag.error}</div>
        ) : numberingDiag && numberingDiag.length > 0 ? (
          <DataTable
            dense
            stickyHeader={false}
            data={numberingDiag}
            rowKey={(item, i) => item.entity || i}
            columns={[
              { key: "entity", label: "Entity", render: (item) => <span className="font-medium text-slate-800 capitalize">{item.entity}</span> },
              { key: "prefix", label: "Prefix", render: (item) => <span className="text-slate-600 font-mono">{item.prefix}</span> },
              { key: "format", label: "Format", render: (item) => <span className="text-slate-600 font-mono text-[11px]">{item.format}</span> },
              { key: "sequence_reset", label: "Reset", render: (item) => <span className="text-slate-600">{item.sequence_reset}</span> },
              { key: "valid", label: "Valid", mobileRole: "badge", render: (item) => (item.valid ? (
                <CheckCircle size={14} className="text-green-500 inline" />
              ) : (
                <AlertCircle size={14} className="text-red-500 inline" />
              )) },
              { key: "next_number", label: "Next #", render: (item) => <span className="text-slate-600 font-mono">{item.next_number ?? "—"}</span> },
              { key: "warnings", label: "Warnings", render: (item) => (item.warnings?.length > 0 ? (
                <span className="text-amber-600 text-[11px]">{item.warnings.join("; ")}</span>
              ) : item.suggestion ? (
                <span className="text-blue-600 text-[11px]">{item.suggestion}</span>
              ) : "—") },
            ]}
          />
        ) : (
          <div className="p-3 bg-slate-50 border border-slate-200 rounded-lg text-sm text-slate-500 text-center">Click "Load" to check numbering configuration</div>
        )}
      </AdminCard>

      {/* Tax Diagnostics */}
      <AdminCard title="Tax Diagnostics" description="Inspect the tax setup that applies to your organization." icon={Receipt} action={
        <button onClick={loadTaxDiag} disabled={taxDiagLoading}
          className="inline-flex items-center gap-1 px-3 py-1.5 text-xs font-medium border border-slate-200 rounded-lg hover:bg-slate-50 disabled:opacity-50 transition-colors">
          <RefreshCw size={12} className={taxDiagLoading ? "animate-spin" : ""} />
          Load
        </button>
      }>
        {taxDiagLoading ? (
          <div className="animate-pulse space-y-2">
            {[1,2,3].map((i) => <div key={i} className="h-10 bg-slate-100 rounded-lg" />)}
          </div>
        ) : taxDiag?.error ? (
          <div className="flex items-center gap-2 p-3 bg-red-50 border border-red-200 rounded-lg text-sm text-red-700"><AlertCircle size={14} /> {taxDiag.error}</div>
        ) : taxDiag && taxDiag.length > 0 ? (
          <DataTable
            dense
            stickyHeader={false}
            data={taxDiag}
            rowKey={(item, i) => item.field || i}
            columns={[
              { key: "field", label: "Field", render: (item) => <span className="font-medium text-slate-800">{item.field}</span> },
              { key: "value", label: "Value", render: (item) => <span className="block text-slate-600 font-mono max-w-[120px] truncate" title={String(item.value ?? "")}>{String(item.value ?? "—")}</span> },
              { key: "valid", label: "Valid", mobileRole: "badge", render: (item) => (item.valid ? (
                <CheckCircle size={14} className="text-green-500 inline" />
              ) : (
                <AlertCircle size={14} className="text-red-500 inline" />
              )) },
              { key: "suggestion", label: "Suggestion", render: (item) => <span className="block text-slate-600 text-[11px] max-w-[160px]">{item.suggestion || "—"}</span> },
              { key: "warnings", label: "Warnings", render: (item) => (item.warnings?.length > 0 ? (
                <span className="text-amber-600 text-[11px]">{item.warnings.join("; ")}</span>
              ) : "—") },
            ]}
          />
        ) : (
          <div className="p-3 bg-slate-50 border border-slate-200 rounded-lg text-sm text-slate-500 text-center">Click "Load" to check tax configuration</div>
        )}
      </AdminCard>

      {/* Exchange Rate Diagnostics */}
      <AdminCard title="Exchange Rate Diagnostics" description="Inspect the stored exchange rates and where they came from." icon={DollarSign} action={
        <button onClick={loadExchangeDiag} disabled={exchangeDiagLoading}
          className="inline-flex items-center gap-1 px-3 py-1.5 text-xs font-medium border border-slate-200 rounded-lg hover:bg-slate-50 disabled:opacity-50 transition-colors">
          <RefreshCw size={12} className={exchangeDiagLoading ? "animate-spin" : ""} />
          Load
        </button>
      }>
        {exchangeDiagLoading ? (
          <div className="animate-pulse space-y-3">
            <div className="h-4 bg-slate-200 rounded w-1/3" />
            <div className="h-4 bg-slate-200 rounded w-1/2" />
            <div className="h-4 bg-slate-200 rounded w-2/3" />
          </div>
        ) : exchangeDiag?.error ? (
          <div className="flex items-center gap-2 p-3 bg-red-50 border border-red-200 rounded-lg text-sm text-red-700"><AlertCircle size={14} /> {exchangeDiag.error}</div>
        ) : exchangeDiag ? (
          <div className="space-y-4">
            <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-6 gap-3 text-xs">
              <div className="p-3 bg-slate-50 rounded-lg">
                <span className="text-slate-500 block">Provider</span>
                <span className="font-medium text-slate-800">{exchangeDiag.provider?.value || "—"}</span>
              </div>
              <div className="p-3 bg-slate-50 rounded-lg">
                <span className="text-slate-500 block">Base Currency</span>
                <span className="font-medium text-slate-800">{exchangeDiag.base_currency?.value || "—"}</span>
              </div>
              <div className="p-3 bg-slate-50 rounded-lg">
                <span className="text-slate-500 block">Last Refreshed</span>
                <span className="font-medium text-slate-800">
                  {formatDiagDate(exchangeDiag.last_refreshed?.value)}
                </span>
              </div>
              <div className="p-3 bg-slate-50 rounded-lg">
                <span className="text-slate-500 block">Staleness</span>
                <span className="font-medium text-slate-800">
                  {exchangeDiag.staleness_hours != null ? `${exchangeDiag.staleness_hours}h` : "—"}
                </span>
              </div>
              <div className="p-3 bg-slate-50 rounded-lg">
                <span className="text-slate-500 block">Cached Rates</span>
                <span className="font-medium text-slate-800">{exchangeDiag.cached_rates_count ?? "—"}</span>
              </div>
              <div className="p-3 bg-slate-50 rounded-lg">
                <span className="text-slate-500 block">Status</span>
                <HealthStatusBadge status={exchangeDiag.valid ? "healthy" : "warning"} />
              </div>
            </div>
            {exchangeDiag.cached_rates && Object.keys(exchangeDiag.cached_rates).length > 0 && (
              <div>
                <p className="text-xs font-semibold text-slate-500 mb-2">Cached Rates</p>
                <div className="flex flex-wrap gap-1.5">
                  {Object.entries(exchangeDiag.cached_rates).slice(0, 20).map(([code, rate]) => (
                    <span key={code} className="inline-flex items-center gap-1 px-2 py-0.5 bg-white border border-slate-100 rounded text-xs font-mono text-slate-700">
                      {code}: {rate}
                    </span>
                  ))}
                  {Object.keys(exchangeDiag.cached_rates).length > 20 && (
                    <span className="text-xs text-slate-500">+{Object.keys(exchangeDiag.cached_rates).length - 20} more</span>
                  )}
                </div>
              </div>
            )}
            {exchangeDiag.rate_warnings?.length > 0 && (
              <div className="p-3 bg-amber-50 border border-amber-200 rounded-lg text-xs text-amber-700">
                <p className="font-medium mb-1">Warnings:</p>
                <ul className="list-disc pl-4 space-y-1">
                  {exchangeDiag.rate_warnings.map((w, i) => <li key={i}>{w}</li>)}
                </ul>
              </div>
            )}
            {exchangeDiag.inactive_currencies?.length > 0 && (
              <div className="p-3 bg-red-50 border border-red-200 rounded-lg text-xs text-red-700">
                <span className="font-medium">Inactive Currencies: </span>
                {exchangeDiag.inactive_currencies.join(", ")}
              </div>
            )}
          </div>
        ) : (
          <div className="p-3 bg-slate-50 border border-slate-200 rounded-lg text-sm text-slate-500 text-center">Click "Load" to check exchange rate health</div>
        )}
      </AdminCard>

      {/* Enhanced Validation */}
      <AdminCard title="Enhanced Validation" description="Run a full check of your configuration and list anything that needs fixing." icon={FileJson} action={
        <button onClick={handleEnhancedValidation} disabled={enhancedValidationLoading}
          className="inline-flex items-center gap-1 px-3 py-1.5 text-xs font-medium bg-slate-700 text-white rounded-lg hover:bg-slate-800 disabled:opacity-50 transition-colors">
          {enhancedValidationLoading ? <RefreshCw size={12} className="animate-spin" /> : <FileJson size={12} />}
          {enhancedValidationLoading ? "Running..." : "Run Full Validation"}
        </button>
      }>
        {enhancedValidationLoading ? (
          <div className="animate-pulse space-y-2">
            <div className="h-4 bg-slate-200 rounded w-1/2" />
            <div className="h-4 bg-slate-200 rounded w-1/3" />
          </div>
        ) : enhancedValidation?.error ? (
          <div className="flex items-center gap-2 p-3 bg-red-50 border border-red-200 rounded-lg text-sm text-red-700"><AlertCircle size={14} /> {enhancedValidation.error}</div>
        ) : enhancedValidation ? (
          <div className="space-y-4">
            <div className={`flex items-center gap-2 text-sm font-medium ${enhancedValidation.valid ? "text-green-700" : "text-amber-700"}`}>
              {enhancedValidation.valid ? <CheckCircle size={16} /> : <AlertCircle size={16} />}
              {enhancedValidation.valid ? "All checks passed" : "Configuration needs attention"}
            </div>
            {enhancedValidation.readiness_score !== undefined && (
              <div className="flex items-center gap-2">
                <span className="text-xs text-slate-500">Readiness Score:</span>
                <span className={`text-sm font-bold ${enhancedValidation.readiness_score >= 80 ? "text-green-600" : enhancedValidation.readiness_score >= 50 ? "text-amber-600" : "text-red-600"}`}>
                  {enhancedValidation.readiness_score}%
                </span>
              </div>
            )}
            <div className="flex gap-4 text-xs">
              <span className="text-green-600">{(enhancedValidation.passed_count ?? enhancedValidation.passed ?? 0)} passed</span>
              {(enhancedValidation.warning_count ?? enhancedValidation.warnings ?? 0) > 0 && <span className="text-amber-600">{(enhancedValidation.warning_count ?? enhancedValidation.warnings)} warnings</span>}
              {(enhancedValidation.error_count ?? enhancedValidation.errors ?? 0) > 0 && <span className="text-red-600">{(enhancedValidation.error_count ?? enhancedValidation.errors)} errors</span>}
              {enhancedValidation.field_count && <span className="text-slate-500">{enhancedValidation.field_count} fields</span>}
            </div>
            {enhancedValidation.diagnostics && (
              <div className="bg-slate-50 rounded-xl p-4">
                <p className="text-xs font-semibold text-slate-500 uppercase tracking-wider mb-2">Diagnostic Breakdown</p>
                <pre className="text-xs text-slate-600 font-mono whitespace-pre-wrap max-h-48 overflow-auto">
                  {JSON.stringify(enhancedValidation.diagnostics, null, 2)}
                </pre>
              </div>
            )}
            {enhancedValidation.passed?.length > 0 && Array.isArray(enhancedValidation.passed) && (
              <div>
                <p className="text-xs font-medium text-green-700 mb-1">Passed Checks:</p>
                <div className="flex flex-wrap gap-1.5">
                  {enhancedValidation.passed.map((p, i) => (
                    <span key={i} className="inline-flex items-center gap-1 px-2 py-0.5 rounded text-xs bg-green-100 text-green-700">
                      <CheckCircle size={10} /> {p.field || p.label || p}
                    </span>
                  ))}
                </div>
              </div>
            )}
            {enhancedValidation.warnings?.length > 0 && Array.isArray(enhancedValidation.warnings) && (
              <div>
                <p className="text-xs font-medium text-amber-700 mb-1">Warnings:</p>
                <ul className="list-disc pl-4 text-xs text-amber-600 space-y-0.5">
                  {enhancedValidation.warnings.map((w, i) => (
                    <li key={i}>{w.message || (typeof w === "string" ? w : `${w.field}: ${w.message}`)}</li>
                  ))}
                </ul>
              </div>
            )}
            {enhancedValidation.errors?.length > 0 && Array.isArray(enhancedValidation.errors) && (
              <div>
                <p className="text-xs font-medium text-red-700 mb-1">Errors:</p>
                <ul className="list-disc pl-4 text-xs text-red-600 space-y-0.5">
                  {enhancedValidation.errors.map((e, i) => (
                    <li key={i}>{e.message || (typeof e === "string" ? e : `${e.field}: ${e.message}`)}</li>
                  ))}
                </ul>
              </div>
            )}
            {enhancedValidation.validated_at && (
              <p className="text-xs text-slate-500">Validated at: {formatDisplayDateTime(enhancedValidation.validated_at)}</p>
            )}
          </div>
        ) : (
          <div className="p-3 bg-slate-50 border border-slate-200 rounded-lg text-sm text-slate-500 text-center flex items-center justify-center gap-2">
            <FileJson size={14} /> Click "Run Full Validation" for a comprehensive configuration check
          </div>
        )}
      </AdminCard>
    </div>
  );
}
