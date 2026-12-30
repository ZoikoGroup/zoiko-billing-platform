import { describe, it, expect } from "vitest";
import { financeApproverMayOpen } from "../config/roles";

describe("Finance Approver route guard", () => {
  it.each([
    "/billing", "/billing/my-work", "/billing/approvals", "/billing/finance/approval-limits", "/billing/tax/dashboard", "/organization-admin/accounting-export", "/billing/finance/period-close", "/billing/customers", "/billing/customers/12",
    "/billing/invoices", "/billing/invoices/5", "/billing/credit-notes/3", "/billing/debit-notes/2", "/billing/refunds",
    "/billing/write-offs/1", "/billing/payments", "/billing/subscriptions", "/billing/subscriptions/42", "/billing/tax/governance/registrations", "/billing/tax/exceptions",
  ])("may open %s", (p) => expect(financeApproverMayOpen(p)).toBe(true));

  it.each([
    "/billing/invoices/create", "/billing/invoices/settings", "/billing/products", "/billing/quotations/create",
    "/billing/subscriptions/create", "/billing/subscriptions/plans", "/billing/subscriptions/dashboard", "/billing/subscriptions/reports",
    "/billing/subscriptions/settings", "/billing/subscriptions/42/edit", "/billing/customers/settings", "/billing/payments/settings", "/billing/payments/stripe-connect/callback",
    "/billing/tax/configuration", "/billing/tax/settings", "/billing/workspace/organization", "/billing/contracts/4/edit",
    "/billing/pricing", "/billing/invoice-schedules", "/billing/invoices/5/edit", "/billing/invoices/dashboard", "/billing/payments/stripe", "/billing/dunning", "/billing/invoicesx",
  ])("may not open %s", (p) => expect(financeApproverMayOpen(p)).toBe(false));

  it("ignores a query string and a trailing slash", () => {
    expect(financeApproverMayOpen("/billing/invoices/?x=1")).toBe(true);
    expect(financeApproverMayOpen("/billing/invoices/create/?x=1")).toBe(false);
  });
});
