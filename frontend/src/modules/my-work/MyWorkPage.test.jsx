import { beforeEach, describe, expect, it, vi } from "vitest";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router-dom";

vi.mock("../../service/myWorkService", () => ({ getMyWork: vi.fn(), approveTogether: vi.fn() }));
vi.mock("../../service/approvalsService", () => ({ APPROVALS_CHANGED: "approvals-changed", approveItem: vi.fn(), rejectItem: vi.fn() }));
const who = { role: "finance_approver", id: 99 };
vi.mock("../../api/client", () => ({ getStoredUser: () => ({ ...who }) }));

import MyWorkPage from "./MyWorkPage";
import { limitText } from "../approvals/advice";
import { approveItem, rejectItem } from "../../service/approvalsService";
import { approveTogether, getMyWork } from "../../service/myWorkService";

const ago = (days) => new Date(Date.now() - days * 86400000).toISOString();
const ROUTINE = { routine: true, flags: [] };
const FLAGGED = { routine: false, flags: [{ key: "short_reason", text: "The reason is very short." }] };
const note = (n, over = {}) => ({
  key: `credit_note:${n}`, type: "credit_note", id: String(n), tab: "credit", title: `Credit note CN-${n}`, summary: "Two seats returned in May",
  customer: { id: 1, name: "Acme Ltd" }, created_by: "Olive Admin", created_by_id: 5, created_at: ago(3), amount: "50.00", currency: "GBP",
  link: `/billing/credit-notes/${n}`, diff: [], can_decide: true, version: `v${n}`, limit: { set: true, applies: true, amount: "20.00", currency: "GBP" }, advice: ROUTINE, ...over,
});
const work = (items, over = {}) => ({
  figures: { waiting: items.length, oldest: items[0]?.created_at || null },
  waiting: items.length ? [{ key: "credit_notes", title: "Credit notes", items, oldest: items[0].created_at, at_stake: [{ amount: "150.00", currency: "GBP" }] }] : [],
  others: [{ key: "reg:1", title: "Tax registration GB", summary: "Being checked", waits_for: "Zoiko", created_at: ago(1), link: null }],
  decided: [{ key: "refund:7", title: "Refund RF-7", amount: "12.00", currency: "GBP", status: "approved", decided_at: ago(1), link: "/billing/refunds/7" }], ...over,
});
const show = () => render(
  <MemoryRouter initialEntries={["/billing/my-work"]}><Routes><Route path="/billing/my-work" element={<MyWorkPage />} /><Route path="/billing/my-actions" element={<div>MY ACTIONS</div>} /></Routes></MemoryRouter>);

beforeEach(() => { vi.clearAllMocks(); who.role = "finance_approver"; });

describe("My work (item 294)", () => {
  it("groups what waits, with the oldest wait and the money, then what others have, then what was decided", async () => {
    getMyWork.mockResolvedValue(work([note(1), note(2)]));
    show();
    expect(screen.getByTestId("work-skeleton")).toBeInTheDocument();
    const group = await screen.findByTestId("work-credit_notes");
    expect(group).toHaveTextContent("Credit notes (2)");
    expect(group).toHaveTextContent("oldest has waited 3 days · £150.00");
    expect(screen.getByTestId("work-count")).toHaveTextContent("2 requests need your decision. The oldest has waited 3 days.");
    expect(screen.getByTestId("work-others")).toHaveTextContent("Next: Zoiko");
    expect(within(screen.getByTestId("work-others")).queryByRole("button")).toBeNull();                   // read-only
    expect(within(screen.getByTestId("work-decided")).getByRole("link", { name: "Refund RF-7" })).toHaveAttribute("href", "/billing/refunds/7");
  });

  it("one line when nothing waits, and what is with others stays", async () => {
    getMyWork.mockResolvedValue(work([]));
    show();
    expect(await screen.findByTestId("work-nothing")).toHaveTextContent("Nothing needs you. We'll show new requests here.");
    expect(screen.getByTestId("work-others")).toHaveTextContent("Tax registration GB");
  });

  it("an error offers Retry", async () => {
    getMyWork.mockRejectedValueOnce(new Error("boom")).mockResolvedValueOnce(work([]));
    show();
    expect(await screen.findByRole("alert")).toHaveTextContent("boom");
    await userEvent.click(screen.getByRole("button", { name: /Retry/ }));
    expect(await screen.findByTestId("work-nothing")).toBeInTheDocument();
  });

  it("any other role goes to My actions, and nothing is read", () => {
    who.role = "org_admin";
    show();
    expect(screen.getByText("MY ACTIONS")).toBeInTheDocument();
    expect(getMyWork).not.toHaveBeenCalled();
  });

  it("What can I do here? opens five lines (item 304)", async () => {
    getMyWork.mockResolvedValue(work([]));
    show();
    await userEvent.click(screen.getByRole("button", { name: "What can I do here?" }));
    expect(within(await screen.findByTestId("what-can-i-do")).getAllByRole("listitem")).toHaveLength(5);
  });
});

describe("the request card (items 298 and 305)", () => {
  it("shows customer, amount, reason, who asked, the limit and the advice", async () => {
    getMyWork.mockResolvedValue(work([note(1), note(2, { advice: FLAGGED })]));
    show();
    const card = await screen.findByTestId("approval-credit_note:1");
    for (const text of ["Acme Ltd", "£50.00", "Two seats returned in May", "Asked by Olive Admin", "Approval limit: £20.00. This is £50.00, so it needs you.", "Looks routine"]) expect(card).toHaveTextContent(text);
    const flagged = screen.getByTestId("approval-credit_note:2");
    expect(flagged).toHaveTextContent("Check this: The reason is very short.");
    expect(flagged).not.toHaveTextContent("Looks routine");
  });

  it("approving asks for a reason, which is never filled in; the list is read again", async () => {
    getMyWork.mockResolvedValueOnce(work([note(1)])).mockResolvedValue(work([]));
    approveItem.mockResolvedValue({});
    show();
    await userEvent.click(await screen.findByRole("button", { name: "Approve Credit note CN-1" }));
    const dialog = screen.getByRole("dialog");
    const go = within(dialog).getByRole("button", { name: "Approve" }), reason = within(dialog).getByLabelText(/Reason/);
    expect(reason).toHaveValue("");
    expect(go).toBeDisabled();
    expect(approveItem).not.toHaveBeenCalled();
    await userEvent.type(reason, "Checked against the order");
    await userEvent.click(go);
    expect(approveItem).toHaveBeenCalledTimes(1);
    expect(approveItem.mock.calls[0].slice(0, 2)).toEqual(["credit_note", "1"]);
    expect(approveItem.mock.calls[0][2]).toMatchObject({ reason: "Checked against the order" });
    expect(await screen.findByTestId("work-nothing")).toBeInTheDocument();
  });

  it("rejecting needs a reason too", async () => {
    getMyWork.mockResolvedValue(work([note(1)]));
    show();
    await userEvent.click(await screen.findByRole("button", { name: "Reject Credit note CN-1" }));
    expect(within(screen.getByRole("dialog")).getByRole("button", { name: "Reject" })).toBeDisabled();
    expect(rejectItem).not.toHaveBeenCalled();
  });

  it("the limit line never invents a ceiling", () => {
    expect(limitText(note(1, { limit: { set: false } }))).toBe("No approval limit is set, so every amount needs you. This is £50.00.");
    expect(limitText(note(1, { limit: { set: true, applies: false, amount: "20.00", currency: "GBP" } }))).toContain("not switched on yet");
    expect(limitText(note(1, { can_decide: false, waits_for: { text: "Priya Shah" } }))).toBe("Approval limit: £20.00. This is £50.00, so it needs a Finance Approver. Waiting for Priya Shah.");
    expect(limitText(note(1, { amount: null }))).toBeNull();
  });
});

describe("approve routine requests together (item 299)", () => {
  it("only unflagged ones can be ticked; one reason goes with all, and a refusal is named", async () => {
    getMyWork.mockResolvedValue(work([note(1), note(2), note(3, { advice: FLAGGED })]));
    approveTogether.mockResolvedValue({ results: [{ key: "credit_note:1", title: "Credit note CN-1", state: "approved" }, { key: "credit_note:2", title: "Credit note CN-2", state: "refused", message: "It changed" }] });
    show();
    const boxes = within(await screen.findByTestId("work-credit_notes")).getAllByRole("checkbox");
    expect(boxes.map((b) => b.disabled)).toEqual([false, false, true]);
    await userEvent.click(boxes[0]);
    expect(screen.getByRole("button", { name: "Approve together" })).toBeDisabled();                      // two or more
    await userEvent.click(boxes[1]);
    await userEvent.click(screen.getByRole("button", { name: "Approve together" }));
    const dialog = screen.getByRole("dialog");
    expect(within(dialog).getByRole("button", { name: "Approve 2" })).toBeDisabled();
    await userEvent.type(within(dialog).getByLabelText(/Reason/), "Checked against the orders");
    await userEvent.click(within(dialog).getByRole("button", { name: "Approve 2" }));
    expect(approveTogether.mock.calls[0][0].map((i) => i.key)).toEqual(["credit_note:1", "credit_note:2"]);
    expect(approveTogether.mock.calls[0][1]).toBe("Checked against the orders");
    await waitFor(() => expect(screen.getByText(/1 not approved: Credit note CN-2 \(It changed\)/)).toBeInTheDocument());
  });
});
