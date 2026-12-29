import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";

vi.mock("./governanceService", () => ({
  getMigrationReadiness: vi.fn(), runMigrationDryRun: vi.fn(), listMigrations: vi.fn(), requestMigration: vi.fn(),
  decideMigration: vi.fn(), rollBackMigration: vi.fn(), cancelMigration: vi.fn(),
}));
import MigrationPanel from "./MigrationPanel";
import * as svc from "./governanceService";

const legacy = { id: 5, tax_regime: "LEGACY_MANUAL" };
const item = (key, status, over = {}) => ({ key, label: key, status, count: 0, detail: "d", fix_link: "/billing/tax/x", examples: [], ...over });
const ready = (over = {}) => ({ ready: true, blockers: [], items: [item("seller_entity_complete", "ok"), item("products_tax_class", "warning", { count: 2, examples: ["Thing"] })], ...over });
const show = (user = { role: "org_admin" }, entity = legacy) => render(<MemoryRouter><MigrationPanel entity={entity} user={user} /></MemoryRouter>);
beforeEach(() => { vi.clearAllMocks(); svc.listMigrations.mockResolvedValue({ items: [] }); svc.getMigrationReadiness.mockResolvedValue(ready()); });

describe("Migration panel on the Regime screen", () => {
  it("is hidden when the feature is not switched on (403)", async () => {
    svc.getMigrationReadiness.mockRejectedValue({ status: 403 });
    const { container } = show();
    await waitFor(() => expect(svc.getMigrationReadiness).toHaveBeenCalled());
    await waitFor(() => expect(container).toBeEmptyDOMElement());
  });

  it("shows the checklist with fix links and examples", async () => {
    show();
    const row = await screen.findByTestId("ready-products_tax_class");
    expect(row).toHaveTextContent("Check"); expect(row).toHaveTextContent("e.g. Thing");
    expect(within(row).getByRole("link", { name: "Open to fix" })).toHaveAttribute("href", "/billing/tax/x");
  });

  it("blocks the request until the blockers are fixed", async () => {
    svc.getMigrationReadiness.mockResolvedValue(ready({ ready: false, blockers: ["seller_entity_complete"], items: [item("seller_entity_complete", "blocker")] }));
    show();
    expect(await screen.findByText(/Fix the items marked/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Request the move" })).toBeDisabled();
  });

  it("says beside each button that is off what to do first (item 142)", async () => {
    show();
    const ask = await screen.findByRole("button", { name: "Request the move" });
    expect(ask).toHaveAccessibleDescription("Choose an effective date first.");
    await userEvent.type(screen.getByLabelText("Effective date"), "2027-01-01");
    expect(ask).toHaveAccessibleDescription("Type a reason of at least 5 characters.");
    await userEvent.type(screen.getByLabelText("Reason"), "Pilot is ready");
    expect(ask).toBeEnabled();
    expect(screen.queryByTestId("disabled-reason")).not.toBeInTheDocument();
  });

  it("tells the approver why Approve and Reject are off", async () => {
    svc.listMigrations.mockResolvedValue({ items: [{ id: 1, status: "REQUESTED", effective_date: "2027-01-01", reason: "Go" }] });
    show({ role: "finance_approver" }, { ...legacy, tax_regime: "GOVERNED", country_code: "GB" });
    expect(await screen.findByTestId("disabled-reason")).toHaveTextContent("Type a reason of at least 10 characters to approve or reject.");
    expect(screen.getByTestId("migration-1")).toHaveTextContent("From 1 Jan 2027");
  });

  it("runs a dry run and shows differences and not-determined cases, saying nothing was saved", async () => {
    svc.runMigrationDryRun.mockResolvedValue({ note: "Nothing was saved.", summary: { checked: 2, differ: 1, not_determined: 1 }, renewals: [],
      invoices: [{ invoice_id: 1, invoice_number: "INV-1", currency: "GBP", legacy_tax: "5.00", governed_tax: "20.00", difference: "15.00", differs: true, not_determined: false },
                 { invoice_id: 2, invoice_number: "INV-2", currency: "GBP", legacy_tax: "5.00", governed_tax: null, not_determined: true, reason: "No pack" }] });
    show();
    await userEvent.click(await screen.findByRole("button", { name: "Run a dry run" }));
    const dry = await screen.findByTestId("dry-run");
    expect(dry).toHaveTextContent("1 differ, 1 not determined"); expect(dry).toHaveTextContent("Differs by 15.00"); expect(dry).toHaveTextContent("Not determined");
  });

  it("sends the request with the effective date and reason", async () => {
    svc.requestMigration.mockResolvedValue({});
    show();
    await userEvent.type(await screen.findByLabelText("Effective date"), "2027-01-01");
    await userEvent.type(screen.getByLabelText("Reason"), "Pilot tenant is ready");
    await userEvent.click(screen.getByRole("button", { name: "Request the move" }));
    await waitFor(() => expect(svc.requestMigration).toHaveBeenCalledWith({ seller_entity_id: 5, effective_date: "2027-01-01", reason: "Pilot tenant is ready" }));
  });

  it("lets a Finance Approver decide but not request, and explains a closed rollback window", async () => {
    svc.listMigrations.mockResolvedValue({ items: [
      { id: 1, status: "REQUESTED", effective_date: "2027-01-01", reason: "Go" },
      { id: 2, status: "APPLIED", effective_date: "2026-12-01", reason: "Earlier", rollback: { can: false, reason: "Never edit an issued document. Follow the manual process." } }] });
    show({ role: "finance_approver" });
    expect(await screen.findByRole("button", { name: "Approve" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Request the move" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Run a dry run" })).not.toBeInTheDocument();
    expect(screen.getByRole("note")).toHaveTextContent("Never edit an issued document");
  });

  it("offers rollback while it is allowed", async () => {
    svc.listMigrations.mockResolvedValue({ items: [{ id: 2, status: "APPLIED", effective_date: "2026-12-01", reason: "Earlier", rollback: { can: true } }] });
    svc.rollBackMigration.mockResolvedValue({});
    show({ role: "org_admin" }, { id: 5, tax_regime: "GOVERNED" });
    await userEvent.type(await screen.findByLabelText(/Why roll back this move/), "Paused by finance");
    await userEvent.click(screen.getByRole("button", { name: "Roll back" }));
    await waitFor(() => expect(svc.rollBackMigration).toHaveBeenCalledWith(2, "Paused by finance"));
  });
});
