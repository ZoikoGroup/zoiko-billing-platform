import {
  FileText, Send, BadgeCheck, AlertTriangle, Wallet, XCircle, Repeat, Ban, UserPlus, FileCheck2, FileX2, MailWarning, Bell,
} from "lucide-react";

// Icon and colour for each in-app notification kind (backend
// modules/notifications/in_app.py). Unknown kinds fall back to a bell.
const KINDS = {
  invoice_issued: { icon: FileText, bg: "bg-blue-50", fg: "text-blue-600", label: "Invoice" },
  invoice_sent: { icon: Send, bg: "bg-sky-50", fg: "text-sky-600", label: "Invoice" },
  invoice_paid: { icon: BadgeCheck, bg: "bg-emerald-50", fg: "text-emerald-600", label: "Invoice" },
  invoice_overdue: { icon: AlertTriangle, bg: "bg-red-50", fg: "text-red-600", label: "Invoice" },
  payment_received: { icon: Wallet, bg: "bg-emerald-50", fg: "text-emerald-600", label: "Payment" },
  payment_failed: { icon: XCircle, bg: "bg-red-50", fg: "text-red-600", label: "Payment" },
  subscription_renewed: { icon: Repeat, bg: "bg-indigo-50", fg: "text-indigo-600", label: "Subscription" },
  subscription_cancelled: { icon: Ban, bg: "bg-amber-50", fg: "text-amber-600", label: "Subscription" },
  customer_created: { icon: UserPlus, bg: "bg-violet-50", fg: "text-violet-600", label: "Customer" },
  quote_accepted: { icon: FileCheck2, bg: "bg-emerald-50", fg: "text-emerald-600", label: "Quote" },
  quote_rejected: { icon: FileX2, bg: "bg-amber-50", fg: "text-amber-600", label: "Quote" },
  email_failed: { icon: MailWarning, bg: "bg-red-50", fg: "text-red-600", label: "Email" },
};
const FALLBACK = { icon: Bell, bg: "bg-slate-100", fg: "text-slate-600", label: "Notification" };

export const kindStyle = (kind) => KINDS[kind] || FALLBACK;

// Notifications page tabs. Categories match the backend
// (in_app.CATEGORIES); "unread" is a read-state filter, not a category.
export const FEED_TABS = [
  { id: "all", label: "All" },
  { id: "unread", label: "Unread" },
  { id: "invoices", label: "Invoices" },
  { id: "payments", label: "Payments" },
  { id: "subscriptions", label: "Subscriptions" },
  { id: "other", label: "Other" },
];

const CATEGORY_KINDS = {
  invoices: ["invoice_issued", "invoice_sent", "invoice_paid", "invoice_overdue"],
  payments: ["payment_received", "payment_failed"],
  subscriptions: ["subscription_renewed", "subscription_cancelled"],
};

export function categoryOf(kind) {
  for (const [cat, kinds] of Object.entries(CATEGORY_KINDS)) if (kinds.includes(kind)) return cat;
  return "other";
}

/** Does notification n belong in tab tabId? */
export function inTab(n, tabId) {
  if (tabId === "all") return true;
  if (tabId === "unread") return !n.read;
  return categoryOf(n.kind) === tabId;
}
