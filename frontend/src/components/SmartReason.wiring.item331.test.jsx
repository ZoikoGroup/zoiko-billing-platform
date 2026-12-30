import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { readFileSync } from "node:fs";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

// Item 331: the remaining screens ask for a suggestion, never for a rejection, and with a key the server knows.
const svc = vi.hoisted(() => ({ listMarketPauses: vi.fn(), requestMarketPause: vi.fn(), decideMarketPause: vi.fn(), help: vi.fn() }));
vi.mock("../modules/tax-control-center/taxRegistryService", async (original) => ({ ...(await original()), ...svc, listTaxPeople: () => Promise.resolve({ items: [] }) }));
vi.mock("../service/reasonHelpService", () => ({ getReasonHelp: (...a) => svc.help(...a) }));
import MarketPauseCard from "../modules/tax-control-center/MarketPauseCard";

const gb = { country: "GB", label: "UK", name: "UK VAT", state: "OPEN", sale_types: [], waiting: null, scheduled: [] };
beforeEach(() => { vi.clearAllMocks(); svc.help.mockResolvedValue({ token: "t", suggestion: "Pause UK VAT. New invoices are held." }); });
afterEach(cleanup);

it("offers a reason for a pause; the person puts it in the box and sends it", async () => {
  svc.listMarketPauses.mockResolvedValue({ items: [gb] });
  svc.requestMarketPause.mockResolvedValue(gb);
  render(<MarketPauseCard user={{ id: 1, role: "super_admin", platform_role: "tax_reviewer" }} />);
  fireEvent.click(await screen.findByRole("button", { name: "Pause UK VAT" }));
  fireEvent.click(await screen.findByRole("button", { name: "Use this reason" }));
  expect(svc.help).toHaveBeenCalledWith(expect.objectContaining({ staff: true, action: "request", type: "market_pause", flag: "GB", mode: "pause" }));
  expect(svc.requestMarketPause).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("button", { name: "Send for approval" }));
  await waitFor(() => expect(svc.requestMarketPause).toHaveBeenCalledWith("GB", { action: "pause", reason: "Pause UK VAT. New invoices are held." }));
});

it("a rejection gets no suggestion", async () => {
  svc.listMarketPauses.mockResolvedValue({ items: [{ ...gb, waiting: { action: "pause", reason: "Pilot paused", requested_by: 1, requested_at: "2026-12-29T08:00:00Z", versions: [1] } }] });
  render(<MarketPauseCard user={{ id: 2, role: "super_admin", platform_role: "tax_publisher" }} />);
  fireEvent.click(await screen.findByRole("button", { name: /^Reject/ }));
  await screen.findByRole("dialog");
  expect(svc.help).not.toHaveBeenCalled();
});

const SCREENS = [["billing/invoicing/credit-note-detail", "void", "credit_note"], ["billing/payments/credits", "void", "credit_note"], ["billing/invoicing/debit-note-detail", "void", "debit_note"],
  ["billing/payments/refund-detail", "cancel", "refund"], ["billing/payments/refunds", "cancel", "refund"], ["billing/payments/write-off-detail", "cancel", "write_off"], ["billing/payments/write-offs", "cancel", "write_off"],
  ["tax-governance/MigrationPanel", "cancel", "regime_migration"], ["tax-governance/MigrationPanel", "roll_back", "regime_migration"], ["super-admin/CommercialPlanVersionsPage", "submit", "plan_version"],
  ["super-admin/PlanChangesPage", "cancel", "plan_change"], ["super-admin/PlatformStaffPage", "deactivate", "staff"], ["super-admin/StaffInvitePanel", "request", "staff_invite"], ["super-admin/OrgAdmins", "deactivate", "org_admin"],
  ...["request", "submit", "revoke", "withdraw"].map((a) => ["super-admin/OverridesPage", a, "override"])];
it.each(SCREENS)("%s asks for %s:%s, a key the server has", (file, action, type) => {
  expect(readFileSync(`src/modules/${file}.jsx`, "utf8")).toContain(`action: "${action}", type: "${type}"`);
  expect(readFileSync("../backend/app/modules/tax/reason_help_more.py", "utf8")).toContain(`"${action}:${type}"`);
});
