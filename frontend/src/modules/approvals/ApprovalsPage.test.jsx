import { describe, it, expect, vi, beforeEach, afterEach, afterAll } from "vitest";
import { render, screen, waitFor, within, fireEvent } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, matchPath, useLocation } from "react-router-dom";
import { readFileSync } from "node:fs";
import { resolve } from "node:path";

vi.mock("../../service/approvalsService", () => ({
  listApprovals: vi.fn(), listApprovalHistory: vi.fn(), approveItem: vi.fn(), rejectItem: vi.fn(),
}));
const getFile = vi.hoisted(() => vi.fn());
vi.mock("../../service/api", async (orig) => { const real = await orig(); return { ...real, api: { ...real.api, get: getFile } }; });
const who = { role: "finance_approver", id: 99 };
vi.mock("../../context/AuthContext", () => ({ useAuth: () => ({ role: who.role, user: { id: who.id, role: who.role } }) }));
vi.mock("../../api/client", () => ({ getStoredUser: () => ({ role: who.role, id: who.id }) }));

import ApprovalsPage, { helpFor, introFor } from "./ApprovalsPage";
import { ageText, firstSentence } from "./approvalsUi";
import { listApprovals, listApprovalHistory, approveItem, rejectItem } from "../../service/approvalsService";

const item = (over = {}) => ({
  key: "credit_note:1", type: "credit_note", id: "1", tab: "credit", title: "Credit note CN-1", summary: "Acme: Goodwill",
  created_by: "maker@x.com", created_by_id: 5, created_at: "2026-12-01T10:00:00Z", amount: "50.00", currency: "USD",
  link: "/billing/credit-notes/1", diff: [], consequence: "This issues the credit note and posts the credit.",
  can_decide: true, ...over,
});
let loc = "";
const Probe = () => { loc = useLocation().search; return null; };
const renderPage = (url = "/billing/approvals") => render(<MemoryRouter initialEntries={[url]}><ApprovalsPage /><Probe /></MemoryRouter>);
const openDrawer = async (title = "Credit note CN-1") => { await userEvent.click(await screen.findByRole("button", { name: `Review ${title}` })); return screen.getByTestId("review-drawer"); };

beforeEach(() => { vi.clearAllMocks(); window.localStorage.clear(); who.role = "finance_approver"; who.id = 99; });

describe("header, badge and states", () => {
  it("has the h1, the subtitle and a badge with the count waiting for you", async () => {
    listApprovals.mockResolvedValue({ items: [item(), item({ key: "refund:2", id: "2", type: "refund", title: "Refund R-2", can_decide: false })], counts: {} });
    renderPage();
    expect(screen.getByRole("heading", { level: 1, name: "Approvals" })).toBeInTheDocument();
    expect(screen.getByText(/Every request that needs a decision, and what was decided\./)).toBeInTheDocument();
    expect(await screen.findByTestId("waiting-badge")).toHaveTextContent("1 waiting for you");
  });

  it("shows skeleton rows while loading", () => {
    listApprovals.mockReturnValue(new Promise(() => {}));
    renderPage();
    expect(screen.getByTestId("approvals-skeleton")).toBeInTheDocument();
  });

  it("an error shows an inline message with Retry", async () => {
    listApprovals.mockRejectedValueOnce(new Error("boom")).mockResolvedValueOnce({ items: [], counts: {} });
    renderPage();
    expect(await screen.findByRole("alert")).toHaveTextContent(/boom/);
    await userEvent.click(screen.getByRole("button", { name: /Retry/ }));
    expect(await screen.findByText("You're all caught up")).toBeInTheDocument();
  });

  it("Waiting for me empty: all caught up", async () => {
    listApprovals.mockResolvedValue({ items: [], counts: {} });
    renderPage();
    expect(await screen.findByText("You're all caught up")).toBeInTheDocument();
    expect(screen.getByText(/Credit notes, refunds, write-offs/)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /waits on others/i })).toHaveAttribute("href", "/billing/my-work#others");
    expect(screen.queryByTestId("tab-mine")).toBeNull();                 // they have asked for nothing (item 297)
    expect(screen.queryByRole("search")).toBeNull();
  });

  it("filtered and empty: no requests match, with Clear filters", async () => {
    listApprovals.mockResolvedValue({ items: [item()], counts: {} });
    renderPage("/billing/approvals?q=zzzz");
    expect(await screen.findByText("No requests match these filters")).toBeInTheDocument();
    const clear = screen.getAllByRole("button", { name: "Clear 1 filter" });
    await userEvent.click(clear[clear.length - 1]);
    expect(await screen.findByText("Credit note CN-1")).toBeInTheDocument();
    expect(loc).toBe("");
    expect(listApprovals).toHaveBeenCalledTimes(2);                                   // read again
    expect(screen.queryByRole("button", { name: /^Clear/ })).toBeNull();
  });
});

it("a product that may not be standard-rated carries a warning in the review and in the approval (item 112)", async () => {
  const warning = "This may not be standard-rated. Check with the Tax Lead before approving.";
  listApprovals.mockResolvedValue({ items: [item({ warning })], counts: {} });
  renderPage();
  await userEvent.click(await screen.findByRole("button", { name: /Review/ }));
  const drawer = await screen.findByRole("dialog");
  expect(within(drawer).getByText(warning)).toBeInTheDocument();
  await userEvent.click(within(drawer).getByRole("button", { name: "Approve Credit note CN-1" }));
  expect(within(screen.getByRole("dialog", { name: /Approve: Credit note CN-1/ })).getByText(warning)).toBeInTheDocument();
});

describe("tabs and filters", () => {
  const three = () => ({ items: [item(), item({ key: "refund:2", type: "refund", id: "2", tab: "credit", title: "Refund R-2", created_by_id: 99, created_by: "me@x.com", can_decide: false }),
    item({ key: "debit_note:3", type: "debit_note", id: "3", tab: "debit", title: "Debit D-3", summary: "Globex: late fee", created_at: "2026-12-10T10:00:00Z" })], counts: {} });

  it("Waiting for me, Requested by me (asked of the server) and All with counts, plus a Decided tab", async () => {
    listApprovals.mockImplementation(({ mine } = {}) => Promise.resolve(mine
      ? { items: three().items.filter((i) => i.created_by_id === 99), counts: {} } : three()));
    renderPage();
    await screen.findByText("Credit note CN-1");
    expect(screen.getByTestId("tab-waiting")).toHaveTextContent("Waiting for me2");
    expect(screen.getByTestId("tab-mine")).toHaveTextContent("Requested by me1");
    expect(screen.getByTestId("tab-all")).toHaveTextContent("All waiting3");
    expect(screen.getByRole("tab", { name: "Decided" })).toBeInTheDocument();
    expect(screen.queryByText("Refund R-2")).toBeNull();
    await userEvent.click(screen.getByTestId("tab-mine"));
    expect(await screen.findByText("Refund R-2")).toBeInTheDocument();
    expect(listApprovals).toHaveBeenCalledWith({ mine: true });
    expect(screen.queryByText("Credit note CN-1")).toBeNull();
    expect(loc).toBe("?tab=mine");
    await userEvent.click(screen.getByTestId("tab-all"));
    expect(await screen.findByText("Credit note CN-1")).toBeInTheDocument();
    expect(screen.getByText("Refund R-2")).toBeInTheDocument();
  });

  it("shows the customer in its own column", async () => {
    const before = window.matchMedia;
    window.matchMedia = (q) => ({ matches: !q.includes("max-width"), addEventListener() {}, removeEventListener() {} });   // desktop: the table
    try {
    listApprovals.mockResolvedValue({ items: [item({ summary: "Goodwill", customer: { id: 3, name: "Acme Ltd" } })], counts: {} });
    renderPage("/billing/approvals?tab=all");
    const table = await screen.findByTestId("approvals-table");
    expect(within(table).getByRole("columnheader", { name: "Customer" })).toBeInTheDocument();
    expect(within(screen.getByTestId("approval-credit_note:1")).getByText("Acme Ltd")).toBeInTheDocument();
    } finally { window.matchMedia = before; }
  });

  it("Decided lists approved and rejected items with who decided, when and why; 'Only my requests' asks the server", async () => {
    const before = window.matchMedia;
    window.matchMedia = (q) => ({ matches: !q.includes("max-width"), addEventListener() {}, removeEventListener() {} });   // desktop: the table
    try {
    listApprovals.mockResolvedValue({ items: [item()], counts: {} });
    listApprovalHistory.mockImplementation(({ mine } = {}) => Promise.resolve({ statuses: ["approved", "rejected", "expired"], items: [
      { key: "refund:7", type: "refund", id: 7, tab: "credit", title: "Refund RF-7", summary: "Not owed", customer: { id: 3, name: "Acme Ltd" },
        created_by: "maker@x.com", created_by_id: 5, status: "rejected", decided_by: "Fay Approver", decided_at: "2026-12-20T10:00:00Z",
        decision_reason: "Duplicate request", amount: "40.00", currency: "USD", link: "/billing/refunds/7" },
      ...(mine ? [] : [{ key: "credit_note:8", type: "credit_note", id: 8, tab: "credit", title: "Credit note CN-8", summary: "", customer: null,
        created_by: "other@x.com", created_by_id: 6, status: "approved", decided_by: "Fay Approver", decided_at: "2026-12-19T10:00:00Z",
        decision_reason: null, amount: null, currency: null, link: "/billing/credit-notes/8" }]),
    ] }));
    renderPage("/billing/approvals?tab=decided");
    const table = await screen.findByTestId("decided-table");
    const rejected = within(table).getByTestId("decided-refund:7");
    expect(within(rejected).getByText("Rejected")).toBeInTheDocument();
    expect(within(rejected).getByText("Fay Approver")).toBeInTheDocument();
    expect(within(rejected).getByTestId("decision-reason")).toHaveTextContent("Duplicate request");
    expect(within(rejected).getByText("Acme Ltd")).toBeInTheDocument();
    expect(within(table).getByTestId("decided-credit_note:8")).toHaveTextContent("Approved");
    expect(screen.queryByRole("button", { name: /Review Refund RF-7/ })).toBeNull();             // read-only
    expect(listApprovalHistory).toHaveBeenLastCalledWith({ mine: false });
    await userEvent.click(screen.getByLabelText("Only my requests"));
    await waitFor(() => expect(listApprovalHistory).toHaveBeenLastCalledWith({ mine: true }));
    await waitFor(() => expect(screen.queryByTestId("decided-credit_note:8")).toBeNull());
    } finally { window.matchMedia = before; }
  });

  it("opens on All when nothing is for this person to decide but something waits", async () => {
    who.role = "org_admin";
    listApprovals.mockResolvedValue({ items: [item({ can_decide: false })], counts: {} });
    renderPage();
    expect(await screen.findByText("Credit note CN-1")).toBeInTheDocument();
    expect(screen.getByTestId("tab-all")).toHaveAttribute("aria-selected", "true");
  });

  it("type, search and dates filter the list and live in the URL", async () => {
    const more = Array.from({ length: 9 }, (_, i) => item({ key: `write_off:${i}`, type: "write_off", id: `${i}`, title: `Write-off W-${i}`, summary: "Initech: old" }));
    listApprovals.mockResolvedValue({ ...three(), items: [...three().items, ...more] });
    renderPage("/billing/approvals?tab=all");
    await screen.findByText("Credit note CN-1");
    await userEvent.selectOptions(screen.getByLabelText("Type"), "debit");
    expect(loc).toContain("type=debit");
    expect(screen.queryByText("Credit note CN-1")).toBeNull();
    expect(screen.getByText("Debit D-3")).toBeInTheDocument();
    await userEvent.selectOptions(screen.getByLabelText("Type"), "");
    fireEvent.change(screen.getByLabelText("Search"), { target: { value: "globex" } });
    expect(loc).toContain("q=globex");
    expect(screen.getByText("Debit D-3")).toBeInTheDocument();
    expect(screen.queryByText("Credit note CN-1")).toBeNull();
    fireEvent.change(screen.getByLabelText("Search"), { target: { value: "" } });
    fireEvent.change(screen.getByLabelText("From"), { target: { value: "2026-12-05" } });
    expect(loc).toContain("from=2026-12-05");
    expect(screen.queryByText("Credit note CN-1")).toBeNull();
    fireEvent.change(screen.getByLabelText("To"), { target: { value: "2026-12-07" } });
    expect(screen.queryByText("Debit D-3")).toBeNull();
  });

  it("reads the filters from a shared link", async () => {
    listApprovals.mockResolvedValue(three());
    renderPage("/billing/approvals?tab=all&type=debit&q=late");
    expect(await screen.findByText("Debit D-3")).toBeInTheDocument();
    expect(screen.queryByText("Credit note CN-1")).toBeNull();
    expect(screen.getByLabelText("Type")).toHaveValue("debit");
    expect(screen.getByLabelText("Search")).toHaveValue("late");
  });
});

describe("table and cards", () => {
  afterEach(() => { delete window.matchMedia; });
  const mm = (width) => { window.matchMedia = (q) => ({ matches: q.includes("max-width") ? width <= parseFloat(q.match(/([\d.]+)px/)[1]) : width >= parseFloat(q.match(/([\d.]+)px/)[1]), addEventListener() {}, removeEventListener() {} }); };

  it("desktop: a table with Request, Amount, Requested by, Age, Status and Review", async () => {
    mm(1440);
    listApprovals.mockResolvedValue({ items: [item()], counts: {} });
    renderPage("/billing/approvals?tab=all");
    const table = await screen.findByTestId("approvals-table");
    for (const h of ["Request", "Amount", "Requested by", "Age", "Status"]) expect(within(table).getByRole("columnheader", { name: h })).toBeInTheDocument();
    expect(within(table).getByText("$50.00")).toBeInTheDocument();
    expect(within(table).getByText("Waiting")).toBeInTheDocument();
    expect(screen.queryByTestId("approvals-cards")).toBeNull();
  });

  it.each([390, 768, 1024, 1099])("at %ipx: cards, so Review is never behind a sideways scroll (item 81)", async (width) => {
    mm(width);
    listApprovals.mockResolvedValue({ items: [item()], counts: {} });
    renderPage("/billing/approvals?tab=all");
    const cards = await screen.findByTestId("approvals-cards");
    expect(within(cards).getByRole("button", { name: /Review/ })).toBeInTheDocument();
    expect(screen.queryByTestId("approvals-table")).toBeNull();
  });

  it("age is relative and the full date is on hover", async () => {
    expect(ageText("2026-12-01T10:00:00Z", new Date("2026-12-01T12:00:00Z").getTime())).toBe("2h ago");
    expect(ageText("2026-12-01T10:00:00Z", new Date("2026-12-04T10:00:00Z").getTime())).toBe("3d ago");
    expect(ageText("2026-12-01T10:00:00", new Date("2026-12-01T12:00:00Z").getTime())).toBe("2h ago");   // no zone sent: read as UTC
    listApprovals.mockResolvedValue({ items: [item()], counts: {} });
    renderPage();
    const row = await screen.findByTestId("approval-credit_note:1");
    expect(within(row).getByTitle(/2026|Dec/)).toBeInTheDocument();
  });
});

describe("review drawer", () => {
  it("opens from a row with the summary, requester, reason and timeline; Esc closes it and focus returns to the row", async () => {
    listApprovals.mockResolvedValue({ items: [item({ diff: [{ field: "rate", old: 1, new: 2 }] })], counts: {} });
    renderPage();
    const reviewBtn = await screen.findByRole("button", { name: "Review Credit note CN-1" });
    await userEvent.click(reviewBtn);
    const drawer = screen.getByTestId("review-drawer");
    expect(within(drawer).getByRole("heading", { name: "Credit note CN-1" })).toBeInTheDocument();
    expect(drawer).toHaveTextContent("maker@x.com");
    expect(drawer).toHaveTextContent("Acme: Goodwill");
    expect(within(drawer).getByRole("region", { name: "Timeline" })).toHaveTextContent("Waiting for a decision");
    expect(within(drawer).getByRole("table", { name: "What changes" })).toBeInTheDocument();
    expect(within(drawer).getByRole("button", { name: "Close review panel" })).toHaveFocus();
    await userEvent.keyboard("{Escape}");
    expect(screen.queryByTestId("review-drawer")).toBeNull();
    expect(screen.getByRole("button", { name: "Review Credit note CN-1" })).toHaveFocus();
  });

  it("keeps Tab inside the drawer", async () => {
    listApprovals.mockResolvedValue({ items: [item()], counts: {} });
    renderPage();
    const drawer = await openDrawer();
    const last = within(drawer).getByRole("button", { name: "Approve Credit note CN-1" });
    last.focus();
    await userEvent.tab();
    expect(drawer.contains(document.activeElement)).toBe(true);
    await userEvent.tab({ shift: true });
    await userEvent.tab({ shift: true });
    expect(drawer.contains(document.activeElement)).toBe(true);
  });

  it("asks for confirmation before approving, then calls the existing approve API", async () => {
    listApprovals.mockResolvedValue({ items: [item()], counts: {} });
    approveItem.mockResolvedValue({});
    renderPage();
    const drawer = await openDrawer();
    await userEvent.click(within(drawer).getByRole("button", { name: "Approve Credit note CN-1" }));
    const dialog = screen.getByRole("dialog", { name: /Approve: Credit note CN-1/ });
    expect(within(dialog).getByText(/issues the credit note/)).toBeInTheDocument();
    expect(approveItem).not.toHaveBeenCalled();
    expect(within(dialog).getByRole("button", { name: "Approve" })).toBeDisabled();
    expect(within(dialog).getByTestId("decision-hint")).toHaveTextContent("Type a reason first (at least 10 characters).");
    await userEvent.type(within(screen.getByRole("dialog", { name: /Approve:/ })).getByLabelText(/Reason/), "Amounts checked");
    await userEvent.click(within(dialog).getByRole("button", { name: "Approve" }));
    await waitFor(() => expect(approveItem).toHaveBeenCalledWith("credit_note", "1", { version: undefined, reason: "Amounts checked" }));
    await waitFor(() => expect(screen.queryByTestId("review-drawer")).toBeNull());
    expect(await screen.findByText(/Credit note CN-1 approved/)).toBeInTheDocument();
  });

  it("shows the invoice, net, VAT and total, the reason, and where the tax comes from; the banner links to the note (items 98 and 99)", async () => {
    const doc = { invoice_id: 2, invoice_number: "INV/2026/00002", net: "100.00", tax: "20.00", total: "120.00", currency: "GBP", tax_name: "VAT", tax_basis: "from_invoice" };
    listApprovals.mockResolvedValue({ items: [item({ document: doc, summary: "Work not delivered", reason_min: 10 }),
      item({ key: "credit_note:2", id: "2", title: "Credit note CN-2", document: { ...doc, tax_basis: "typed" } })], counts: {} });
    approveItem.mockResolvedValue({});
    renderPage();
    const row = await screen.findByTestId("approval-credit_note:1");
    expect(row).toHaveTextContent("against INV/2026/00002 · £100.00 + VAT £20.00 = £120.00");
    expect(row).toHaveTextContent("Reason: Work not delivered");
    expect(row).toHaveTextContent("Tax taken from the original invoice");
    expect(screen.getByTestId("approval-credit_note:2")).toHaveTextContent("Tax typed by the person who asked");
    const drawer = await openDrawer();
    await userEvent.click(within(drawer).getByRole("button", { name: "Approve Credit note CN-1" }));
    const dialog = screen.getByRole("dialog", { name: /Approve: Credit note CN-1/ });
    expect(within(dialog).getByRole("button", { name: "Approve" })).toBeDisabled();
    await userEvent.type(within(dialog).getByLabelText(/Reason/), "Amounts checked");
    await userEvent.click(within(dialog).getByRole("button", { name: "Approve" }));
    await waitFor(() => expect(approveItem).toHaveBeenCalledWith("credit_note", "1", { version: undefined, reason: "Amounts checked" }));
    expect(await screen.findByRole("link", { name: "Open credit note CN-1" })).toHaveAttribute("href", "/billing/credit-notes/1");
  });

  it("a notice opens its own request, and says so when it is no longer waiting (item 127)", async () => {
    listApprovals.mockResolvedValue({ items: [item()], counts: {} });
    const { unmount } = renderPage("/billing/approvals?open=credit_note:1");
    expect(within(await screen.findByTestId("review-drawer")).getByRole("heading", { name: "Credit note CN-1" })).toBeInTheDocument();
    unmount();
    renderPage("/billing/approvals?open=refund:1");
    expect(await screen.findByText(/That request is no longer waiting/)).toBeInTheDocument();
    expect(screen.queryByTestId("review-drawer")).toBeNull();
  });

  it("the filters show with more than 10 requests, not with 10 (item 297)", async () => {
    const many = (n) => ({ items: Array.from({ length: n }, (_, i) => item({ key: `credit_note:${i}`, id: `${i}`, title: `Credit note CN-${i}` })), counts: {} });
    listApprovals.mockResolvedValue(many(10));
    const { unmount } = renderPage();
    await screen.findByText("Credit note CN-1");
    expect(screen.queryByRole("search")).toBeNull();
    unmount();
    listApprovals.mockResolvedValue(many(11));
    renderPage();
    await screen.findByText("Credit note CN-1");
    expect(screen.getByRole("search")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /^Clear/ })).toBeNull();
  });

  it("keeps the chosen tab in view and the extra filters closed on a phone (item 123)", async () => {
    listApprovals.mockResolvedValue({ items: Array.from({ length: 11 }, (_, i) => item({ key: `credit_note:${i}`, id: `${i}` })), counts: {} });
    renderPage("/billing/approvals?tab=all");
    const more = await screen.findByRole("button", { name: "More filters" });
    expect(more).toHaveAttribute("aria-expanded", "false");
    expect(screen.getByLabelText("Type").closest(".max-sm\\:hidden")).not.toBeNull();
    await userEvent.click(more);
    expect(screen.getByLabelText("Type").closest(".max-sm\\:hidden")).toBeNull();
    expect(screen.getByRole("tab", { name: /^All/ })).toHaveAttribute("aria-selected", "true");
  });

  it("will not reject without a reason", async () => {
    listApprovals.mockResolvedValue({ items: [item()], counts: {} });
    rejectItem.mockResolvedValue({});
    renderPage();
    const drawer = await openDrawer();
    await userEvent.click(within(drawer).getByRole("button", { name: "Reject Credit note CN-1" }));
    const dialog = screen.getByRole("dialog", { name: /Reject: Credit note CN-1/ });
    const go = within(dialog).getByRole("button", { name: "Reject" });
    expect(go).toBeDisabled();
    await userEvent.type(within(dialog).getByLabelText(/Reason/), "Wrong amount");
    await userEvent.click(go);
    await waitFor(() => expect(rejectItem).toHaveBeenCalledWith("credit_note", "1", "Wrong amount", undefined));
  });

  it("Esc closes only the confirmation dialog while it is open, not the drawer behind it", async () => {
    listApprovals.mockResolvedValue({ items: [item()], counts: {} });
    renderPage();
    const drawer = await openDrawer();
    await userEvent.click(within(drawer).getByRole("button", { name: "Reject Credit note CN-1" }));
    await userEvent.keyboard("{Escape}");
    expect(screen.queryByRole("dialog", { name: /Reject: Credit note CN-1/ })).toBeNull();
    expect(screen.getByTestId("review-drawer")).toBeInTheDocument();
  });

  it("disables the buttons on your own request and says why", async () => {
    listApprovals.mockResolvedValue({ items: [item({ can_decide: false, cannot_decide_reason: "You requested this yourself." })], counts: {} });
    renderPage("/billing/approvals?tab=all");
    const drawer = await openDrawer();
    expect(within(drawer).getByRole("button", { name: "Approve Credit note CN-1" })).toBeDisabled();
    expect(within(drawer).getByText("You requested this yourself.")).toBeInTheDocument();
  });

  it("shows the server's message when a decision fails", async () => {
    listApprovals.mockResolvedValue({ items: [item()], counts: {} });
    approveItem.mockRejectedValue(new Error("Cannot approve your own entry"));
    renderPage();
    const drawer = await openDrawer();
    await userEvent.click(within(drawer).getByRole("button", { name: "Approve Credit note CN-1" }));
    await userEvent.type(within(screen.getByRole("dialog", { name: /Approve:/ })).getByLabelText(/Reason/), "Amounts checked");
    await userEvent.click(within(screen.getByRole("dialog", { name: /Approve:/ })).getByRole("button", { name: "Approve" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Cannot approve your own entry");
  });

  it("sends the version it showed and reloads the list on a conflict", async () => {
    listApprovals.mockResolvedValue({ items: [item({ version: "v1" })], counts: {} });
    approveItem.mockRejectedValue(Object.assign(new Error("This request changed after you opened it."), { status: 409 }));
    renderPage();
    const drawer = await openDrawer();
    await userEvent.click(within(drawer).getByRole("button", { name: "Approve Credit note CN-1" }));
    await userEvent.type(within(screen.getByRole("dialog", { name: /Approve:/ })).getByLabelText(/Reason/), "Amounts checked");
    await userEvent.click(within(screen.getByRole("dialog", { name: /Approve:/ })).getByRole("button", { name: "Approve" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("changed after you opened it");
    expect(approveItem).toHaveBeenCalledWith("credit_note", "1", { version: "v1", reason: "Amounts checked" });
    await waitFor(() => expect(listApprovals).toHaveBeenCalledTimes(2));
  });

  it("sole admin: asks to confirm approving their own entry, then sends the confirmation", async () => {
    who.role = "org_admin";
    listApprovals.mockResolvedValue({
      items: [item({ needs_confirmation: true, confirmation_question: "You are the only admin. Approve your own entry?" })], counts: {},
      approver_situation: { mode: "sole_admin", has_finance_approver: false, link: "/organization-admin/users", message: "You're the only admin: you approve your own credit notes." },
    });
    approveItem.mockResolvedValue({});
    renderPage();
    const drawer = await openDrawer();
    await userEvent.click(within(drawer).getByRole("button", { name: "Approve Credit note CN-1" }));
    const dialog = screen.getByRole("dialog", { name: /Approve:/ });
    expect(within(dialog).getByTestId("self-approval-question")).toHaveTextContent("You are the only admin. Approve your own entry?");
    expect(approveItem).not.toHaveBeenCalled();
    await userEvent.type(within(screen.getByRole("dialog", { name: /Approve:/ })).getByLabelText(/Reason/), "Amounts checked");
    await userEvent.click(within(dialog).getByRole("button", { name: "Yes, approve my own entry" }));
    await waitFor(() => expect(approveItem).toHaveBeenCalledWith("credit_note", "1", { version: undefined, reason: "Amounts checked", confirm_self_approval: true }));
  });
});

describe("approval setup card (wording from approval_situation)", () => {
  const sole = { mode: "sole_admin", has_finance_approver: false, link: "/organization-admin/users",
    message: "You're the only admin: you approve your own credit notes, refunds and write-offs after confirming. Tax activations are approved by Zoiko. Add a Finance Approver for a second check." };
  beforeEach(() => { who.role = "org_admin"; });
  afterAll(() => { who.role = "finance_approver"; });

  it("shows one short line, the Add a Finance Approver button, and the full text under Learn more", async () => {
    listApprovals.mockResolvedValue({ items: [], counts: {}, approver_situation: sole });
    renderPage();
    const card = await screen.findByTestId("approval-setup");
    expect(within(card).getByRole("heading", { name: "How approvals work here" })).toBeInTheDocument();
    expect(within(card).getByTestId("approval-setup-line")).toHaveTextContent(/^You're the only admin: you approve your own credit notes, refunds and write-offs after confirming\.$/);
    expect(within(card).getByRole("link", { name: "Add a Finance Approver" })).toHaveAttribute("href", "/organization-admin/users");
    expect(screen.queryByTestId("fallback-banner")).toBeNull();
    await userEvent.click(within(card).getByRole("button", { name: "Learn more" }));
    expect(screen.getByTestId("fallback-banner")).toHaveTextContent(/Tax activations are approved by Zoiko\. Add a Finance Approver for a second check\./);
  });

  it("no Add button when the organization has a Finance Approver; the line is the existing intro", async () => {
    listApprovals.mockResolvedValue({ items: [], counts: {}, approver_situation: { mode: "finance_approver", has_finance_approver: true, link: "/x", message: null } });
    renderPage();
    const card = await screen.findByTestId("approval-setup");
    expect(within(card).getByTestId("approval-setup-line")).toHaveTextContent("A Finance Approver decides credit notes, refunds, write-offs, debit notes and tax adjustments.");
    expect(within(card).queryByRole("link", { name: "Add a Finance Approver" })).toBeNull();
  });

  it("the Finance Approver's own line is the existing one", async () => {
    who.role = "finance_approver";
    listApprovals.mockResolvedValue({ items: [], counts: {}, approver_situation: { ...sole, mode: "org_admins" } });
    renderPage();
    expect(await screen.findByTestId("approval-setup-line")).toHaveTextContent("Requests from your team come here for your decision. You can't decide something you requested yourself.");
    expect(screen.queryByRole("link", { name: "Add a Finance Approver" })).toBeNull();
  });

  it("collapses, and remembers the collapsed state on this device", async () => {
    listApprovals.mockResolvedValue({ items: [], counts: {}, approver_situation: sole });
    const { unmount } = renderPage();
    await screen.findByTestId("approval-setup-line");
    await userEvent.click(screen.getByRole("button", { name: "Hide help" }));
    expect(screen.queryByTestId("approval-setup-line")).toBeNull();
    expect(window.localStorage.getItem("zoiko_approvals_setup_collapsed")).toBeNull();
    expect(window.localStorage.getItem("zoiko_approvals_setup_collapsed:99")).toBe("1");       // for this person only
    unmount();
    renderPage();
    await screen.findByTestId("waiting-badge");
    expect(screen.queryByTestId("approval-setup")).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "Show help" }));
    expect(await screen.findByTestId("approval-setup-line")).toBeInTheDocument();
  });

  it("still works when storage is unavailable", async () => {
    const spy = vi.spyOn(Storage.prototype, "getItem").mockImplementation(() => { throw new Error("denied"); });
    listApprovals.mockResolvedValue({ items: [], counts: {}, approver_situation: sole });
    renderPage();
    expect(await screen.findByTestId("approval-setup-line")).toBeInTheDocument();
    spy.mockRestore();
  });

  it("firstSentence and the three intro texts", () => {
    expect(firstSentence("One. Two.")).toBe("One.");
    expect(firstSentence("No full stop")).toBe("No full stop");
    expect(introFor("finance_approver")).toBe("A Finance Approver decides credit notes, refunds, write-offs, debit notes and tax adjustments.");
    expect(introFor("org_admins")).toBe("Requests waiting for a decision.");
  });
});

describe("item 57: what is waiting for Zoiko", () => {
  const STRAIGHT = "Sent straight to Zoiko: you had no Finance Approver when this was requested.";
  const zoiko = { count: 2, link: "/billing/tax/governance/activations", items: [
    { key: "activation:1", type: "activation", id: 1, title: "Tax activation request", summary: "GB VAT, Digital services to businesses", created_by: "Nora Lind", created_at: "2026-12-28T10:00:00Z", note: STRAIGHT, link: "/billing/tax/governance/activations" },
    { key: "regime_change:4", type: "regime_change", id: 4, title: "Tax regime change", summary: "From manual to governed", created_by: "Nora Lind", created_at: "2026-12-28T11:00:00Z", note: null, link: "/billing/tax/governance/regime" }] };

  it("shows the real count, each request, and which one went straight to Zoiko", async () => {
    listApprovals.mockResolvedValue({ items: [], counts: {}, waiting_for_zoiko: zoiko });
    renderPage();
    expect(await screen.findByTestId("waiting-badge")).toHaveTextContent("Nothing waiting for you·2 with Zoiko·View status");   // Zoiko's queue is never added to yours
    expect(screen.queryByTestId("other-tax-approvals")).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "View status" }));
    const row = screen.getByTestId("other-tax-approvals");
    expect(row).toHaveTextContent("Tax setup requests (activations, regime changes) are decided by Zoiko.");
    expect(within(row).getByRole("link", { name: "Open tax activations" })).toHaveAttribute("href", "/billing/tax/governance/activations");
    expect(within(row).getAllByRole("listitem")).toHaveLength(2);
    expect(screen.getByTestId("zoiko-activation:1")).toHaveTextContent(STRAIGHT);
    expect(within(screen.getByTestId("zoiko-regime_change:4")).queryByTestId("routing-note")).toBeNull();
  });

  it("says zero when nothing waits", async () => {
    listApprovals.mockResolvedValue({ items: [], counts: {}, waiting_for_zoiko: { count: 0, items: [], link: "/a" } });
    renderPage();
    expect(await screen.findByTestId("waiting-badge")).toHaveTextContent("0 with Zoiko");
    expect(screen.getByRole("link", { name: "View status" })).toHaveAttribute("href", "/a");
    expect(screen.queryByTestId("other-tax-approvals")).toBeNull();
  });

  it("no row when the API gives none", async () => {
    listApprovals.mockResolvedValue({ items: [], counts: {} });
    renderPage();
    await screen.findByText("You're all caught up");
    expect(screen.queryByTestId("other-tax-approvals")).toBeNull();
  });
});

describe("item 234: provider, test run, correction and location requests are decided here", () => {
  const show = async (over) => {
    listApprovals.mockResolvedValue({ items: [item({ id: 7, tab: "tax", amount: null, currency: null, link: "/billing/tax/governance/providers", ...over })], counts: {} });
    approveItem.mockResolvedValue({}); rejectItem.mockResolvedValue({});
    renderPage();
    return openDrawer(over.title);
  };
  const WHY = "Checked against the contract";

  it("a change of mode asks for the authenticator code, and for no override reason", async () => {
    const drawer = await show({ key: "provider_mode_change:7", type: "provider_mode_change", title: "Change how a tax provider is used", version: "v1", needs_mfa: true });
    await userEvent.click(within(drawer).getByRole("button", { name: /^Approve/ }));
    const dialog = screen.getByRole("dialog", { name: /^Approve/ });
    expect(within(dialog).queryByLabelText(/override reason/i)).toBeNull();
    await userEvent.type(within(dialog).getByLabelText(/^Reason/), WHY);
    expect(within(dialog).getByRole("button", { name: "Approve" })).toBeDisabled();
    await userEvent.type(within(dialog).getByLabelText("Authenticator code"), "123456");
    await userEvent.click(within(dialog).getByRole("button", { name: "Approve" }));
    await waitFor(() => expect(approveItem).toHaveBeenCalledWith("provider_mode_change", 7, { version: "v1", reason: WHY, code: "123456" }));
  });

  it("a close over discrepancies still needs both the override reason and the code", async () => {
    const drawer = await show({ key: "period_close:7", type: "period_close", tab: "period", title: "Close period 2026-11", needs_mfa: true });
    await userEvent.click(within(drawer).getByRole("button", { name: /^Approve/ }));
    const dialog = screen.getByRole("dialog", { name: /^Approve/ });
    await userEvent.type(within(dialog).getByLabelText(/^Reason/), WHY);
    await userEvent.type(within(dialog).getByLabelText("Authenticator code"), "123456");
    expect(within(dialog).getByRole("button", { name: "Approve" })).toBeDisabled();
    await userEvent.type(within(dialog).getByLabelText(/override reason/i), "The bank confirmed the difference");
    expect(within(dialog).getByRole("button", { name: "Approve" })).toBeEnabled();
  });

  it("a rejection needs a reason and no code", async () => {
    const drawer = await show({ key: "provider_mode_change:7", type: "provider_mode_change", title: "Change how a tax provider is used", version: "v1", needs_mfa: true });
    await userEvent.click(within(drawer).getByRole("button", { name: /^Reject/ }));
    const dialog = screen.getByRole("dialog", { name: /^Reject/ });
    expect(within(dialog).queryByLabelText("Authenticator code")).toBeNull();
    await userEvent.type(within(dialog).getByLabelText(/^Reason/), WHY);
    await userEvent.click(within(dialog).getByRole("button", { name: "Reject" }));
    await waitFor(() => expect(rejectItem).toHaveBeenCalledWith("provider_mode_change", 7, WHY, "v1"));
  });

  it("the evidence of a tax location is read from the same panel; without it the panel says so", async () => {
    getFile.mockResolvedValue(new Blob(["x"], { type: "application/pdf" }));
    URL.createObjectURL = vi.fn(() => "blob:doc"); URL.revokeObjectURL = vi.fn();
    const url = "/api/v1/tax/manual-resolutions/7/evidence";
    const drawer = await show({ key: "manual_resolution:7", type: "manual_resolution", title: "Tax location set by hand", evidence_url: url });
    await userEvent.click(within(drawer).getByRole("button", { name: "Download the evidence document" }));
    await waitFor(() => expect(getFile).toHaveBeenCalledWith(url, { responseType: "blob" }));
    getFile.mockRejectedValue(new Error("Not available"));
    await userEvent.click(within(drawer).getByRole("button", { name: "Download the evidence document" }));
    expect(await within(drawer).findByText("Not available")).toBeInTheDocument();
  });
});

describe("item 277: one tidy page for every role", () => {
  const RAVI = { mode: "finance_approver", has_finance_approver: true, link: "/organization-admin/users", message: null, approvers: ["Ravi Kumar"] };
  const LAST = { title: "Credit note AU1C/2026/00001", status: "approved", decided_by: "Ravi Kumar", decided_at: "2026-12-30T09:47:00Z", link: "/billing/credit-notes/1" };
  const empty = (over = {}) => ({ items: [], counts: { mine: 0, decided: 3 }, approver_situation: RAVI, last_decided: LAST, waiting_for_zoiko: { count: 0, items: [], link: "/billing/tax/governance/activations" }, ...over });
  afterEach(() => { who.role = "finance_approver"; });

  it("an Org Admin who never decides: no Waiting tab, the approver by name, one summary line", async () => {
    who.role = "org_admin";
    listApprovals.mockResolvedValue(empty());
    renderPage();
    expect(await screen.findByTestId("approval-setup-line")).toHaveTextContent("You send requests; Ravi Kumar (Finance Approver) decides them; tax setup goes to Zoiko.");
    expect(screen.queryByTestId("tab-waiting")).toBeNull();
    expect(screen.getByTestId("tab-all")).toHaveAttribute("aria-selected", "true");
    expect(screen.getByTestId("tab-decided")).toHaveTextContent("Decided3");
    expect(screen.getAllByText(/with Zoiko/)).toHaveLength(1);
  });

  it("says who else has the requests an Org Admin can't decide", async () => {
    who.role = "org_admin";
    listApprovals.mockResolvedValue(empty({ items: [item({ can_decide: false })] }));
    renderPage();
    expect(await screen.findByTestId("waiting-badge")).toHaveTextContent("Nothing waiting for you·1 waiting for Ravi Kumar");
  });

  it("without a Finance Approver an Org Admin decides, so the Waiting tab is there", async () => {
    who.role = "org_admin";
    listApprovals.mockResolvedValue(empty({ approver_situation: { mode: "org_admins", has_finance_approver: false, approvers: [], message: "x." } }));
    renderPage();
    await screen.findByTestId("waiting-badge");
    expect(screen.getByTestId("tab-waiting")).toBeInTheDocument();
  });

  it("the Finance Approver is told these are theirs, and who decides their own requests", async () => {
    listApprovals.mockResolvedValue(empty({ items: [item()], approver_situation: { ...RAVI, approvers: ["Ravi Kumar", "Mia Chen"] } }));
    renderPage();
    expect(await screen.findByTestId("approval-setup-line")).toHaveTextContent("These are waiting for your decision.");
    expect(helpFor({ isFa: true, situation: { approvers: ["Ravi Kumar", "Mia Chen"] }, waiting: 1, myName: "Ravi Kumar" })).toContain("Mia Chen (Finance Approver) decides that");
  });

  it("an empty list has no filters, and says what was decided last", async () => {
    listApprovals.mockResolvedValue(empty());
    listApprovalHistory.mockResolvedValue({ items: [] });
    renderPage();
    expect(await screen.findByTestId("last-decided")).toHaveTextContent(/Last decided: Credit note AU1C\/2026\/00001, approved by Ravi Kumar, .*30.*2026/);
    expect(screen.queryByRole("search")).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "See decided" }));
    expect(screen.getByTestId("tab-decided")).toHaveAttribute("aria-selected", "true");
  });

  it("remembers the last tab on this device", async () => {
    listApprovals.mockResolvedValue(empty({ items: [item()] }));
    const { unmount } = renderPage();
    await userEvent.click(await screen.findByTestId("tab-all"));
    unmount();
    renderPage();
    await screen.findByText("Credit note CN-1");
    expect(screen.getByTestId("tab-all")).toHaveAttribute("aria-selected", "true");
  });

  it("From after To is said at the field and doesn't empty the list; Clear counts the filters", async () => {
    listApprovals.mockResolvedValue(empty({ items: [item()] }));
    renderPage("/billing/approvals?from=2026-12-10&to=2026-12-01");
    expect(await screen.findByText("Choose 10 Dec 2026 or later.")).toBeInTheDocument();
    expect(screen.getByText("Credit note CN-1")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Clear 2 filters" }));
    expect(loc).toBe("");
    expect(screen.queryByRole("search")).toBeNull();                      // one request: nothing to filter
  });

  // Every control does something: a link goes to a page the app has, a button changes the page, the address or calls the server.
  const ROUTES = [...readFileSync(resolve(process.cwd(), "src/App.jsx"), "utf8").matchAll(/path[:=]\s*"([^"]+)"/g)].map((r) => r[1]).filter((p) => p !== "*");
  const routed = (href) => ROUTES.some((p) => matchPath({ path: p, end: true }, href.split(/[?#]/)[0]));
  const ZOIKO = { count: 1, link: "/billing/tax/governance/activations", items: [{ key: "activation:1", title: "Tax activation request", link: "/billing/tax/governance/activations" }] };
  const SOLE = { mode: "sole_admin", has_finance_approver: false, link: "/organization-admin/users", approvers: [], message: "One. Two." };
  it.each([
    ["finance_approver", "list with filters", empty({ items: [item()], waiting_for_zoiko: ZOIKO }), "?q=acme&type=credit"],
    ["finance_approver", "nothing matches", empty({ items: [item()] }), "?q=zzz"],
    ["finance_approver", "empty", empty(), ""],
    ["org_admin", "list", empty({ items: [item({ can_decide: false })], waiting_for_zoiko: ZOIKO }), ""],
    ["org_admin", "empty", empty(), ""],
    ["org_admin", "no Finance Approver", empty({ approver_situation: SOLE }), ""],
    ["org_admin", "decided", empty(), "?tab=decided"],
  ])("every button and link works: %s, %s", async (role, _name, data, search) => {
    who.role = role;
    const picker = vi.fn();
    HTMLInputElement.prototype.showPicker = picker;
    listApprovals.mockResolvedValue(data);
    listApprovalHistory.mockResolvedValue({ items: [{ key: "refund:7", type: "refund", id: 7, tab: "credit", title: "Refund RF-7", status: "rejected", decided_by: "Ravi Kumar", decided_at: "2026-12-20T10:00:00Z", link: "/billing/refunds" }] });
    const open = async () => {
      window.localStorage.clear();
      const r = renderPage(`/billing/approvals${search}`);
      await screen.findByTestId("waiting-badge");
      if (search.includes("decided")) await screen.findByText("Refund RF-7");
      return r;
    };
    const controls = () => screen.getAllByRole("button").concat(screen.queryAllByRole("tab"), screen.queryAllByRole("checkbox")).filter((b) => b.getAttribute("aria-selected") !== "true");
    let page = await open();
    const links = screen.getAllByRole("link").map((l) => l.getAttribute("href"));
    expect(links.filter((h) => !h || h === "#" || !routed(h))).toEqual([]);
    const n = controls().length;
    expect(n).toBeGreaterThan(1);
    for (let i = 0; i < n; i += 1) {
      page.unmount();
      page = await open();
      const button = controls()[i];
      const seen = () => [document.body.innerHTML, loc, listApprovals.mock.calls.length, listApprovalHistory.mock.calls.length, picker.mock.calls.length, button.checked].join("|");
      const before = seen();
      expect(button).toBeEnabled();
      fireEvent.click(button);
      await waitFor(() => expect(seen(), `"${button.textContent || button.getAttribute("aria-label")}" does nothing`).not.toBe(before));
    }
    delete HTMLInputElement.prototype.showPicker;
  });
});
