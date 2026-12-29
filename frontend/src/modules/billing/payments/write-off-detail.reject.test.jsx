// Item 122: the write-off page offered Approve but no Reject. Reject is the inbox's own action, with a reason.
import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";

const m = vi.hoisted(() => ({ role: "finance_approver", get: vi.fn(), approve: vi.fn(), reject: vi.fn() }));
vi.mock("../../../context/AuthContext", () => ({ useAuth: () => ({ role: m.role, user: { id: 1, role: m.role } }) }));
vi.mock("../../../api/client", async (orig) => ({ ...(await orig()), getStoredUser: () => ({ id: 1, role: m.role }) }));
vi.mock("../../../service/approvalsService", () => ({ rejectItem: (...a) => m.reject(...a) }));
vi.mock("../../../service/billingService", async (orig) => ({ ...(await orig()), writeOffApi: { get: m.get, approve: m.approve, getCustomerSummary: vi.fn().mockResolvedValue(null), getTimeline: vi.fn().mockResolvedValue({ entries: [] }), listCommunications: vi.fn().mockResolvedValue([]) } }));
import Page from "./write-off-detail";

const open = async (status = "pending_approval") => {
  m.get.mockResolvedValue({ id: 7, write_off_number: "WO-7", status, amount: "360.00", currency: "GBP", customer_id: 1, invoice_id: 2, reason: "Stopped trading" });
  render(<MemoryRouter initialEntries={["/w/7"]}><Routes><Route path="/w/:id" element={<Page />} /></Routes></MemoryRouter>);
  await screen.findAllByText(/WO-7/);
};
afterEach(() => { cleanup(); vi.clearAllMocks(); m.role = "finance_approver"; });

describe("deciding a write-off on its own page", () => {
  it("rejects with a reason of at least 10 characters", async () => {
    m.reject.mockResolvedValue({});
    await open();
    expect(screen.queryByRole("button", { name: /Cancel Write-off/ })).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Reject" }));
    const dialog = within(await screen.findByRole("dialog"));
    const go = dialog.getByRole("button", { name: "Reject write-off" });
    fireEvent.change(dialog.getByRole("textbox"), { target: { value: "too short" } });
    expect(go).toBeDisabled();
    fireEvent.change(dialog.getByRole("textbox"), { target: { value: "They still trade" } });
    fireEvent.click(go);
    await waitFor(() => expect(m.reject).toHaveBeenCalledWith("write_off", 7, "They still trade"));
    expect(m.approve).not.toHaveBeenCalled();
  });
  it("leaves executing to the billing team", async () => {
    await open("approved");
    expect(screen.queryByRole("button", { name: /Execute|Cancel/ })).not.toBeInTheDocument();
    cleanup(); m.role = "billing_admin";
    await open("approved");
    expect(screen.getByRole("button", { name: /Execute Write-off/ })).toBeInTheDocument();
  });
});
