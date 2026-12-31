import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { render, screen, fireEvent, waitFor, within, cleanup } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";

// Super Admin Plan Management: every organization is listed with its plan,
// the summary tiles filter the table, and the change-plan dialog requires a
// plan and a reason, explains the consequence, and sends the change.

const m = vi.hoisted(() => ({ list: vi.fn(), assign: vi.fn(), first: vi.fn() }));
vi.mock("../../service/commercialService", () => ({
  listPlanManagementOrganizations: (...a) => m.list(...a),
  assignOrganizationPlan: (...a) => m.assign(...a),
  getFirstPlatformInvoice: (...a) => m.first(...a),
}));
vi.mock("../../service/reasonHelpService", () => ({ getReasonHelp: () => Promise.resolve({}) }));

import PlanManagementPage from "./PlanManagementPage";

const PLANS = [
  { id: 1, plan_code: "essentials", plan_name: "Essentials", status: "active", price_amount: "49.00", currency: "USD", billing_interval: "monthly", max_users: 5 },
  { id: 2, plan_code: "professional", plan_name: "Professional", status: "active", price_amount: "149.00", currency: "USD", billing_interval: "monthly", max_users: 25 },
];
const sub = (over) => ({ id: 10, status: "active", plan_id: 1, plan_code: "essentials", plan_name: "Essentials", price_amount: "49.00", currency: "USD", billing_interval: "monthly", ...over });
const DATA = {
  organizations: [
    { organization_id: 1, organization_name: "Acme", organization_code: "ACME", organization_active: true, user_count: 4, subscription: sub() },
    { organization_id: 2, organization_name: "Beta Trial", organization_code: "BETA", organization_active: true, user_count: 1,
      subscription: sub({ id: 11, status: "trialing", trial_ends_at: "2026-12-20T00:00:00" }) },
    { organization_id: 3, organization_name: "Gone Quiet", organization_code: "GQ", organization_active: true, user_count: 2,
      subscription: sub({ id: 12, status: "suspended" }) },
    { organization_id: 4, organization_name: "Newco", organization_code: "NEW", organization_active: true, user_count: 1, subscription: null },
  ],
  total: 4, total_organizations: 4, plans: PLANS,
  summary: { by_plan: { 1: 3, 2: 0 }, by_status: { active: 1, trialing: 1, suspended: 1 }, no_plan: 1 },
};

const renderPage = () => render(<MemoryRouter><PlanManagementPage /></MemoryRouter>);

beforeEach(() => {
  vi.clearAllMocks();
  m.list.mockResolvedValue(DATA);
  m.first.mockResolvedValue({ allowed: true, message: null, amount: "49.00", currency: "USD", interval: "monthly" });
  m.assign.mockResolvedValue({ action: "changed", status: "active", plan_id: 2 });
});
afterEach(() => cleanup());

describe("PlanManagementPage", () => {
  it("lists every organization, including ones without a plan", async () => {
    renderPage();
    for (const name of ["Acme", "Beta Trial", "Gone Quiet", "Newco"]) expect(await screen.findByText(name)).toBeInTheDocument();
    expect(within(screen.getByTestId("plan-row-4")).getByText("No plan")).toBeInTheDocument();
    expect(within(screen.getByTestId("plan-row-4")).getByRole("button", { name: /assign a plan to newco/i })).toBeInTheDocument();
    expect(screen.getByTestId("plan-row-count")).toHaveTextContent("4 of 4");
  });

  it("Clear filters resets search, plan and status and shows every organization again", async () => {
    renderPage();
    await screen.findByText("Acme");
    expect(screen.queryByRole("button", { name: "Clear filters" })).toBeNull();

    fireEvent.change(screen.getByLabelText("Filter by plan"), { target: { value: "2" } });
    fireEvent.change(screen.getByLabelText("Filter by status"), { target: { value: "suspended" } });
    fireEvent.change(screen.getByLabelText("Search organizations"), { target: { value: "zzz" } });
    expect(screen.getByTestId("plan-row-count")).toHaveTextContent("0 of 4");
    // One in the toolbar, one in the empty table.
    expect(screen.getAllByRole("button", { name: "Clear filters" })).toHaveLength(2);

    fireEvent.click(screen.getAllByRole("button", { name: "Clear filters" })[0]);
    expect(screen.getByTestId("plan-row-count")).toHaveTextContent("4 of 4");
    expect(screen.getByLabelText("Filter by plan")).toHaveValue("all");
    expect(screen.getByLabelText("Filter by status")).toHaveValue("all");
    expect(screen.getByLabelText("Search organizations")).toHaveValue("");
    expect(screen.queryByRole("button", { name: "Clear filters" })).toBeNull();
  });

  it("summary tiles and filters narrow the table", async () => {
    renderPage();
    await screen.findByText("Acme");
    fireEvent.click(within(screen.getByTestId("plan-summary")).getByRole("button", { name: /no plan/i }));
    expect(screen.getByTestId("plan-row-count")).toHaveTextContent("1 of 4");
    expect(screen.queryByText("Acme")).toBeNull();
    fireEvent.change(screen.getByLabelText("Filter by plan"), { target: { value: "all" } });
    fireEvent.change(screen.getByLabelText("Search organizations"), { target: { value: "beta" } });
    expect(screen.getByTestId("plan-row-count")).toHaveTextContent("1 of 4");
    expect(screen.getByText("Beta Trial")).toBeInTheDocument();
  });

  it("changing a plan needs a new plan and a reason, then sends it and refreshes", async () => {
    renderPage();
    fireEvent.click(await screen.findByRole("button", { name: /change plan for acme/i }));
    const dialog = await screen.findByRole("dialog", { name: /change plan for acme/i });
    const confirm = within(dialog).getByRole("button", { name: /choose a plan/i });
    expect(confirm).toBeDisabled();
    expect(within(dialog).getByRole("radio", { name: /essentials/i })).toBeDisabled();   // current plan
    fireEvent.click(within(dialog).getByRole("radio", { name: /professional/i }));
    expect(within(dialog).getByText(/moves to the new plan immediately and stays active/i)).toBeInTheDocument();
    const go = within(dialog).getByRole("button", { name: "Change to Professional" });
    expect(go).toBeDisabled();                                                             // no reason yet
    fireEvent.change(within(dialog).getByLabelText(/reason/i), { target: { value: "Upgrade agreed on call" } });
    expect(go).toBeEnabled();
    fireEvent.click(go);
    await waitFor(() => expect(m.assign).toHaveBeenCalledWith(1, { planId: 2, reason: "Upgrade agreed on call", activation: "pending" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(await screen.findByText(/Acme moved to Professional/)).toBeInTheDocument();
    expect(m.list).toHaveBeenCalledTimes(2);
  });

  it("explains that a suspended org stays suspended and a trial keeps its end date", async () => {
    renderPage();
    fireEvent.click(await screen.findByRole("button", { name: /change plan for gone quiet/i }));
    let dialog = await screen.findByRole("dialog");
    fireEvent.click(within(dialog).getByRole("radio", { name: /professional/i }));
    expect(within(dialog).getByText(/stays suspended/i)).toBeInTheDocument();
    fireEvent.click(within(dialog).getByRole("button", { name: "Cancel" }));

    fireEvent.click(screen.getByRole("button", { name: /change plan for beta trial/i }));
    dialog = await screen.findByRole("dialog");
    fireEvent.click(within(dialog).getByRole("radio", { name: /professional/i }));
    expect(within(dialog).getByText(/stays on its free trial until/i)).toBeInTheDocument();
  });

  it("assigning a plan to an org without one offers how it should start", async () => {
    renderPage();
    fireEvent.click(await screen.findByRole("button", { name: /assign a plan to newco/i }));
    const dialog = await screen.findByRole("dialog");
    fireEvent.click(within(dialog).getByRole("radio", { name: /essentials/i }));
    fireEvent.click(within(dialog).getByText("Active now (free)"));
    expect(within(dialog).getByText(/at no charge \(complimentary\)/i)).toBeInTheDocument();
    fireEvent.change(within(dialog).getByLabelText(/reason/i), { target: { value: "Partner account" } });
    fireEvent.click(within(dialog).getByRole("button", { name: "Assign to Essentials" }));
    await waitFor(() => expect(m.assign).toHaveBeenCalledWith(4, { planId: 1, reason: "Partner account", activation: "complimentary" }));
  });

  it("chooses no start itself, and asks with the amount before the first invoice (item 378)", async () => {
    renderPage();
    fireEvent.click(await screen.findByRole("button", { name: /assign a plan to newco/i }));
    const dialog = await screen.findByRole("dialog");
    fireEvent.click(within(dialog).getByRole("radio", { name: /essentials/i }));
    fireEvent.change(within(dialog).getByLabelText(/reason/i), { target: { value: "Signed on 2 Dec" } });
    const go = within(dialog).getByRole("button", { name: "Assign to Essentials" });
    expect(go).toBeDisabled();
    await waitFor(() => expect(m.first).toHaveBeenCalledWith({ organizationId: 4, planId: 1, subscriptionId: undefined }));
    fireEvent.click(within(dialog).getByText("Active now (billed)"));
    await waitFor(() => expect(go).toBeEnabled());
    fireEvent.click(go);
    await screen.findByText("Invoice Newco $49.00?");
    expect(m.assign).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "Raise the invoice" }));
    await waitFor(() => expect(m.assign).toHaveBeenCalledWith(4, { planId: 1, reason: "Signed on 2 Dec", activation: "active" }));
  });

  it("a test organization can't be started with an invoice (item 378)", async () => {
    m.first.mockResolvedValue({ allowed: false, message: "This organization is classified as Sandbox, not Commercial Standalone.", amount: "49.00", currency: "USD", interval: "monthly" });
    renderPage();
    fireEvent.click(await screen.findByRole("button", { name: /assign a plan to newco/i }));
    const dialog = await screen.findByRole("dialog");
    fireEvent.click(within(dialog).getByRole("radio", { name: /essentials/i }));
    expect(await within(dialog).findByText(/classified as Sandbox/)).toBeInTheDocument();
    expect(within(dialog).getByRole("radio", { name: /Active now \(billed\)/ })).toBeDisabled();
  });

  it("shows an error with Retry when the list fails", async () => {
    m.list.mockRejectedValueOnce({ detail: "boom" });
    renderPage();
    expect(await screen.findByRole("alert")).toHaveTextContent("boom");
    fireEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(await screen.findByText("Acme")).toBeInTheDocument();
  });
});
