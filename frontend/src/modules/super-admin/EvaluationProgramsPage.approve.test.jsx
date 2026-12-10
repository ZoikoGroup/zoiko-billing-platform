import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

const cc = vi.hoisted(() => ({
  listEvaluationPrograms: vi.fn(),
  createEvaluationProgram: vi.fn(),
  setEvaluationProgramStatus: vi.fn(),
  approveEvaluationProgram: vi.fn(),
}));
vi.mock("../../service/commandCenterService", () => cc);
vi.mock("../../service/commercialService", () => ({
  listCommercialPlans: vi.fn(() => Promise.resolve({ plans: [] })),
}));

import EvaluationProgramsPage from "./EvaluationProgramsPage";

// A tiny in-memory server for one program.
let program;

beforeEach(() => {
  vi.clearAllMocks();
  program = {
    id: 3, plan_id: 1, plan_code: "essentials", granted_plan_code: "professional", is_active: false,
    duration_days: 37, payment_requirement: "card_required_upfront", conversion_policy: "auto_charge_on_expiry",
    expiry_action: "downgrade", approved_by: null, caps: [],
  };
  cc.listEvaluationPrograms.mockImplementation(() => Promise.resolve([{ ...program }]));
  cc.approveEvaluationProgram.mockImplementation(() => {
    program.approved_by = 1;
    program.approved_by_name = "Ava Admin";
    program.approved_by_email = "ava@example.com";
    return Promise.resolve({ ...program });
  });
  cc.setEvaluationProgramStatus.mockImplementation((id, isActive) => {
    program.is_active = isActive;
    return Promise.resolve({ ...program });
  });
});

const rowFor = () => screen.getByText("essentials").closest("tr");

describe("EvaluationProgramsPage approval and activation", () => {
  it("approves an unapproved program, then activates it", async () => {
    render(<EvaluationProgramsPage embedded />);
    await screen.findByText("essentials");
    expect(within(rowFor()).getByText(/not approved/i)).toBeInTheDocument();
    expect(within(rowFor()).queryByRole("button", { name: /^activate$/i })).not.toBeInTheDocument();

    fireEvent.click(within(rowFor()).getByRole("button", { name: /^approve$/i }));
    await waitFor(() => expect(cc.approveEvaluationProgram).toHaveBeenCalledWith(3));
    expect(await screen.findByText(/approved — it can now be activated/i)).toBeInTheDocument();
    // The approver is shown by name, not as "user #1".
    expect(within(rowFor()).getByText("Ava Admin")).toBeInTheDocument();
    expect(within(rowFor()).queryByText(/user #1/i)).toBeNull();

    fireEvent.click(within(rowFor()).getByRole("button", { name: /^activate$/i }));
    await waitFor(() => expect(cc.setEvaluationProgramStatus).toHaveBeenCalledWith(3, true));
    expect(await within(rowFor()).findByRole("button", { name: /^deactivate$/i })).toBeInTheDocument();
    expect(within(rowFor()).getByText("Active")).toBeInTheDocument();
  });

  it("shows a failed action without hiding the programs table", async () => {
    cc.approveEvaluationProgram.mockRejectedValueOnce(new Error("missing capability"));
    render(<EvaluationProgramsPage embedded />);
    await screen.findByText("essentials");

    fireEvent.click(within(rowFor()).getByRole("button", { name: /^approve$/i }));
    expect(await screen.findByRole("alert")).toHaveTextContent(/missing capability/i);
    expect(screen.getByText("essentials")).toBeInTheDocument();
  });

  it("details modal reads in plain English and can approve from the status callout", async () => {
    program = {
      ...program, plan_name: "Essentials", granted_plan_code: null, granted_plan_id: null, duration_days: 30,
      conversion_policy: "manual", expiry_action: "suspend", created_by: 2,
      created_by_name: "Sam Creator", created_by_email: "sam@example.com", created_at: "2026-11-01T10:00:00Z",
    };
    render(<EvaluationProgramsPage embedded />);
    fireEvent.click(within(await screen.findByText("essentials").then((el) => el.closest("tr"))).getByRole("button", { name: /details/i }));
    const dialog = await screen.findByRole("dialog");

    expect(within(dialog).getByText("Essentials trial program")).toBeInTheDocument();
    expect(within(dialog).getByText("#3")).toBeInTheDocument();
    expect(within(dialog).getByTestId("program-summary")).toHaveTextContent(
      "New Essentials customers get a 30-day free trial with Professional features. A card is required at sign-up. " +
        "When the trial ends, the customer must pay to continue; if they don't, the account becomes read-only for a short recovery window and is then suspended."
    );
    expect(within(dialog).getByText(/not offered to customers/i)).toBeInTheDocument();
    expect(within(dialog).getByText("Sam Creator")).toBeInTheDocument();
    expect(within(dialog).getByText("sam@example.com")).toBeInTheDocument();
    expect(within(dialog).queryByText(/user #2/i)).toBeNull();
    expect(within(dialog).getByText("Feature limits during trial")).toBeInTheDocument();
    expect(within(dialog).getByText("No extra limits — trial users get the full Professional features.")).toBeInTheDocument();
    expect(within(dialog).queryByText(/caps \(0\)/i)).toBeNull();
    expect(within(dialog).getByText(/how long the free trial lasts/i)).toBeInTheDocument();

    fireEvent.click(within(dialog).getByRole("button", { name: /^approve$/i }));
    await waitFor(() => expect(cc.approveEvaluationProgram).toHaveBeenCalledWith(3));
    // The modal follows the reloaded program: now approved, offering Activate.
    expect(await within(dialog).findByText(/approved but switched off/i)).toBeInTheDocument();
    expect(within(dialog).getByRole("button", { name: /^activate$/i })).toBeInTheDocument();
    expect(within(dialog).getByText("Ava Admin")).toBeInTheDocument();
  });

  it("an active program says it is being offered", async () => {
    program = { ...program, is_active: true, approved_by: 1, approved_by_name: "Ava Admin", plan_name: "Essentials" };
    render(<EvaluationProgramsPage embedded />);
    fireEvent.click(within(await screen.findByText("essentials").then((el) => el.closest("tr"))).getByRole("button", { name: /details/i }));
    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).getByText(/active — offered to customers/i)).toBeInTheDocument();
    expect(within(dialog).getByRole("button", { name: /^deactivate$/i })).toBeInTheDocument();
  });
});
