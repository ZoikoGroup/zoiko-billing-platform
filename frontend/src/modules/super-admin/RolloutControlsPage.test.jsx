import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";

vi.mock("../../service/commercialService", () => ({
  getRolloutConsole: vi.fn(), setRolloutFlag: vi.fn(), rolloutBackToAudit: vi.fn(), confirmRolloutChange: vi.fn(),
  rejectRolloutChange: vi.fn(), withdrawRolloutChange: vi.fn(),
}));
import RolloutControlsPage from "./RolloutControlsPage";
import { getRolloutConsole, setRolloutFlag, rolloutBackToAudit, confirmRolloutChange } from "../../service/commercialService";

const flag = (over = {}) => ({
  key: "debit_note.approval", label: "Debit note waits for the Finance Approver", kind: "approval", modes: ["off", "audit", "enforce"],
  default: "off", mode: "audit", source: "global", would_count: 4, count_note: "x", tenants: [], pending: [], ...over,
});
const data = (over = {}) => ({
  flags: [flag()], certification: [{ key: "REPORTING", label: "Certification: REPORTING", mode: "audit", source: "default" }],
  organizations: [{ id: 7, name: "Pilot Ltd", code: "PIL" }], can_manage: true, me: 1, ...over,
});
const renderPage = () => render(<MemoryRouter><RolloutControlsPage /></MemoryRouter>);
beforeEach(() => vi.clearAllMocks());

describe("Rollout controls", () => {
  it("shows each flag with its mode, source and count, and the certification flags as a link", async () => {
    getRolloutConsole.mockResolvedValue(data());
    renderPage();
    const card = await screen.findByTestId("flag-debit_note.approval");
    expect(card).toHaveTextContent("Audit (count only)");
    expect(card).toHaveTextContent("set here");
    expect(card).toHaveTextContent("Would count: 4");
    expect(screen.getByRole("link", { name: "Open Certification modes" })).toBeInTheDocument();
  });

  it("is read-only for a release signatory or auditor", async () => {
    getRolloutConsole.mockResolvedValue(data({ can_manage: false }));
    renderPage();
    await screen.findByTestId("flag-debit_note.approval");
    expect(screen.getByRole("note")).toHaveTextContent(/Only a platform administrator changes them/);
    expect(screen.queryByRole("button", { name: /Change mode|second confirmation|Back to/ })).not.toBeInTheDocument();
  });

  it("asks for a second confirmation when the new mode is enforce, and sends the tenant and reason", async () => {
    getRolloutConsole.mockResolvedValue(data());
    setRolloutFlag.mockResolvedValue({ state: "pending_confirmation", change: { id: 3 } });
    renderPage();
    const card = await screen.findByTestId("flag-debit_note.approval");
    await userEvent.selectOptions(within(card).getByLabelText("Applies to"), "7");
    await userEvent.selectOptions(within(card).getByLabelText("New mode"), "enforce");
    await userEvent.type(within(card).getByLabelText("Reason (audited)"), "Pilot tenant is ready");
    await userEvent.click(within(card).getByRole("button", { name: "Ask for a second confirmation" }));
    await waitFor(() => expect(setRolloutFlag).toHaveBeenCalledWith("debit_note.approval", expect.objectContaining({ organization_id: 7, mode: "enforce", reason: "Pilot tenant is ready" })));
    expect(await screen.findByRole("status")).toHaveTextContent(/second platform administrator must confirm/);
  });

  it("lets a different administrator confirm, but not the one who asked", async () => {
    const pending = { id: 3, requested_by: 1, to: "enforce", reason: "Go", organization_id: null };
    getRolloutConsole.mockResolvedValue(data({ flags: [flag({ pending: [pending] })] }));
    confirmRolloutChange.mockResolvedValue({ state: "applied" });
    const { unmount } = renderPage();
    const mine = await screen.findByTestId("pending-3");
    expect(mine).toHaveTextContent("You asked for this");
    expect(within(mine).queryByRole("button", { name: "Confirm" })).not.toBeInTheDocument();
    unmount();
    getRolloutConsole.mockResolvedValue(data({ me: 2, flags: [flag({ pending: [pending] })] }));
    renderPage();
    await userEvent.click(within(await screen.findByTestId("pending-3")).getByRole("button", { name: "Confirm" }));
    await waitFor(() => expect(confirmRolloutChange).toHaveBeenCalledWith(3, expect.any(Object)));
  });

  it("goes back to audit with one person, using the reason", async () => {
    getRolloutConsole.mockResolvedValue(data({ flags: [flag({ mode: "enforce" })] }));
    rolloutBackToAudit.mockResolvedValue({ state: "applied" });
    renderPage();
    const card = await screen.findByTestId("flag-debit_note.approval");
    const emergency = within(card).getByRole("button", { name: /Back to audit now/ });
    expect(emergency).toBeDisabled();
    await userEvent.type(within(card).getByLabelText("Reason (audited)"), "Held wrongly");
    await userEvent.click(emergency);
    await waitFor(() => expect(rolloutBackToAudit).toHaveBeenCalledWith("debit_note.approval", expect.objectContaining({ reason: "Held wrongly" })));
  });
});
