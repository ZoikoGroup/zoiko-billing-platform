import {
  BarChart3, CircleDollarSign, ClipboardCheck, FileText, Gauge, Landmark, LayoutDashboard, ListChecks, Lock, Receipt, Scale, ScrollText, ShieldAlert, Undo2,
  Users,
} from "lucide-react";

/* The Finance Approver's own menu (item 295, 30 Dec 2026). Written out, not filtered from the Billing Admin's: what they decide
 * first, then what they look up. Every link here is a page they may open (config/roles.js) and nothing here creates or edits.
 * It is screen only: the server decides who may do what. */
export const FINANCE_APPROVER_NAV = [
  {
    label: null,
    children: [
      { label: "My work", href: "/billing/my-work", icon: ListChecks },
      { label: "Approvals", href: "/billing/approvals", icon: ClipboardCheck, badge: true },
    ],
  },
  {
    label: "Look up",
    children: [
      { label: "Customers", href: "/billing/customers", icon: Users },
      { label: "Invoices", href: "/billing/invoices", icon: Receipt },
      { label: "Credit notes", href: "/billing/credit-notes", icon: FileText },
      { label: "Debit notes", href: "/billing/debit-notes", icon: FileText },
      { label: "Payments", href: "/billing/payments", icon: CircleDollarSign },
    ],
  },
  {
    label: "Money controls",
    children: [
      { label: "Refunds", href: "/billing/refunds", icon: Undo2 },
      { label: "Write-offs", href: "/billing/write-offs", icon: ScrollText },
      { label: "Credits", href: "/billing/credits", icon: CircleDollarSign },
      { label: "Disputes", href: "/billing/disputes", icon: ShieldAlert },
      { label: "Period close", href: "/billing/finance/period-close", icon: Lock },
      { label: "Approval limits", href: "/billing/finance/approval-limits", icon: Gauge },
    ],
  },
  {
    label: "Tax",
    children: [
      { label: "Overview", href: "/billing/tax/dashboard", icon: Landmark, match: ["/billing/tax/governance"] },
      { label: "Exceptions", href: "/billing/tax/exceptions", icon: ShieldAlert },
      { label: "Reports", href: "/billing/tax/governance/reports", icon: BarChart3 },
    ],
  },
  {
    label: "Reports & exports",
    children: [
      { label: "Billing dashboard", href: "/billing", icon: LayoutDashboard },
      { label: "Reports", href: "/billing/reports", icon: BarChart3 },
      { label: "Accounting export", href: "/organization-admin/accounting-export", icon: FileText },
      { label: "Payout reconciliation", href: "/organization-admin/payout-reconciliation", icon: Scale },
    ],
  },
];
