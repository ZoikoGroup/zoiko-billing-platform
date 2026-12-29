import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, waitFor, fireEvent, cleanup , within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";

// The credit note page (redesigned 29 Dec 2026, item 139): one main button per state, everything else in the menu, every
// money step confirmed first. The server decides who may do what; these tests check the page asks it the right thing.

const mockGet = vi.fn();
const mockListApplications = vi.fn();
const mockGetTimeline = vi.fn();
const mockListCommunications = vi.fn();
const mockGetCustomerBalance = vi.fn();
const mockApprove = vi.fn();
const mockIssue = vi.fn();
const mockVoid = vi.fn();
const mockApplyToInvoice = vi.fn();
const mockSendEmail = vi.fn();
const mockGetConfig = vi.fn();
const mockDownloadCreditNotePdf = vi.fn();
const mockPrintCreditNotePdf = vi.fn();
const mockInvoice = vi.fn();
const mockInvoices = vi.fn();
const inbox = vi.hoisted(() => ({ list: vi.fn(), approve: vi.fn(), reject: vi.fn() }));
vi.mock("../../../service/approvalsService", () => ({ listApprovals: (...a) => inbox.list(...a), approveItem: (...a) => inbox.approve(...a), rejectItem: (...a) => inbox.reject(...a) }));

vi.mock("../../../service/billingService", () => ({
  creditNoteApi: {
    get: (...args) => mockGet(...args),
    listApplications: (...args) => mockListApplications(...args),
    getTimeline: (...args) => mockGetTimeline(...args),
    listCommunications: (...args) => mockListCommunications(...args),
    getCustomerBalance: (...args) => mockGetCustomerBalance(...args),
    approve: (...args) => mockApprove(...args),
    issue: (...args) => mockIssue(...args),
    void: (...args) => mockVoid(...args),
    applyToInvoice: (...args) => mockApplyToInvoice(...args),
    sendEmail: (...args) => mockSendEmail(...args),
  },
  invoiceApi: { get: (...args) => mockInvoice(...args), list: (...args) => mockInvoices(...args) },
  governedTaxApi: {
    downloadCreditNotePdf: (...args) => mockDownloadCreditNotePdf(...args),
    printCreditNotePdf: (...args) => mockPrintCreditNotePdf(...args),
  },
  settingsApi: {
    getConfig: (...args) => mockGetConfig(...args),
  },
}));

vi.mock("react-router-dom", async (importOriginal) => {
  const actual = await importOriginal();
  return { ...actual, useParams: () => ({ id: "77" }) };
});

import CreditNoteDetailPage from "./credit-note-detail";
import { AuthProvider } from "../../../context/AuthContext";

function baseCreditNote(overrides = {}) {
  return {
    id: 77,
    credit_note_number: "CN-0077",
    status: "draft",
    currency: "USD",
    customer_id: 5,
    customer_name: "Acme Co",
    customer_email: "acme@example.com",
    subtotal: 100,
    discount_amount: 0,
    tax_amount: 10,
    total_amount: 110,
    remaining_amount: 110,
    reason: "Service issue",
    credit_note_type: "service_credit",
    issue_date: "2026-01-01",
    invoice_id: null,
    ...overrides,
  };
}

function renderPage() {
  return render(
    <MemoryRouter>
      <AuthProvider>
        <CreditNoteDetailPage />
      </AuthProvider>
    </MemoryRouter>
  );
}

async function loadPage(overrides = {}) {
  const cn = baseCreditNote(overrides);
  mockGet.mockResolvedValue(cn);
  mockListApplications.mockResolvedValue([]);
  mockGetTimeline.mockResolvedValue({ entries: [] });
  mockListCommunications.mockResolvedValue([]);
  mockGetCustomerBalance.mockResolvedValue(null);
  mockGetConfig.mockResolvedValue({ relationship_terminology: "customer" });
  renderPage();
  await screen.findByRole("heading", { name: "CN-0077" });
  return cn;
}

// Approve is gated to finance_approver/super_admin (maker-checker); AuthProvider
// only trusts the stored user once an access token is also present.
function signInAs(role) {
  localStorage.setItem("zoiko_billing_access", "test-token");
  localStorage.setItem("zoiko_billing_user", JSON.stringify({ role }));
}

beforeEach(() => {
  cleanup();
  vi.clearAllMocks();
  localStorage.clear();
  inbox.list.mockResolvedValue({ items: [] });
  mockIssue.mockResolvedValue({ email_delivered: true, email_sent_to: "acme@example.com" });
  mockInvoices.mockResolvedValue({ items: [{ id: 5, invoice_number: "INV-5", currency: "USD", balance_due: 500 }] });
});
const menu = (name) => { fireEvent.click(screen.getByRole("button", { name: "More actions" })); return screen.getByRole("menuitem", { name }); };
const primary = () => screen.queryByTestId("primary-action");

const ITEM = { key: "credit_note:77", type: "credit_note", id: 77, title: "Credit note CN-0077", version: "v1", can_decide: true, consequence: "It can then be issued." };
const REASON = "Checked against the order";

describe("deciding on the note's own page", () => {
  it("uses the inbox's own request: Approve needs 10 characters and sends the version that was read", async () => {
    signInAs("finance_approver");
    inbox.list.mockResolvedValue({ items: [ITEM] });
    inbox.approve.mockResolvedValue({});
    await loadPage({ status: "draft" });
    await waitFor(() => expect(inbox.list).toHaveBeenCalled());
    fireEvent.click(await screen.findByRole("button", { name: "Approve" }));
    const dialog = within(screen.getByRole("dialog"));
    fireEvent.change(dialog.getByLabelText(/Reason/), { target: { value: "too short" } });       // 9 characters
    expect(dialog.getByRole("button", { name: "Approve" })).toBeDisabled();
    expect(dialog.getByTestId("decision-hint")).toHaveTextContent("1 more character needed.");
    fireEvent.change(dialog.getByLabelText(/Reason/), { target: { value: REASON } });
    fireEvent.click(dialog.getByRole("button", { name: "Approve" }));
    await waitFor(() => expect(inbox.approve).toHaveBeenCalledWith("credit_note", 77, { version: "v1", reason: REASON }));
    expect(await screen.findByTestId("credit-success")).toHaveTextContent("CN-0077 is approved. The billing team can now issue it to the customer.");
  });

  it("Reject asks for a reason in the same dialog", async () => {
    signInAs("finance_approver");
    inbox.list.mockResolvedValue({ items: [ITEM] });
    inbox.reject.mockResolvedValue({});
    await loadPage({ status: "draft" });
    await waitFor(() => expect(inbox.list).toHaveBeenCalled());
    fireEvent.click(await screen.findByRole("button", { name: "Reject" }));
    const dialog = within(screen.getByRole("dialog"));
    expect(dialog.getByRole("button", { name: "Reject" })).toBeDisabled();
    fireEvent.change(dialog.getByLabelText(/Reason/), { target: { value: REASON } });
    fireEvent.click(dialog.getByRole("button", { name: "Reject" }));
    await waitFor(() => expect(inbox.reject).toHaveBeenCalledWith("credit_note", 77, REASON, "v1"));
  });

  it("keeps the dialog open and says why when somebody else decided it first", async () => {
    signInAs("finance_approver");
    inbox.list.mockResolvedValue({ items: [ITEM] });
    inbox.approve.mockRejectedValue(Object.assign(new Error("Someone has already decided this, or it was withdrawn."), { status: 409 }));
    await loadPage({ status: "draft" });
    await waitFor(() => expect(inbox.list).toHaveBeenCalled());
    fireEvent.click(await screen.findByRole("button", { name: "Approve" }));
    fireEvent.change(screen.getByLabelText(/Reason/), { target: { value: REASON } });
    fireEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Approve" }));
    expect(await within(screen.getByRole("dialog")).findByRole("alert")).toHaveTextContent("already decided this");
  });

  it("an Org Admin sees the button with the server's reason it cannot be pressed; a billing admin sees who decides", async () => {
    signInAs("org_admin");
    inbox.list.mockResolvedValue({ items: [{ ...ITEM, can_decide: false, cannot_decide_reason: "Only a Finance Approver can approve or reject." }] });
    await loadPage({ status: "draft" });
    expect(await screen.findByTestId("disabled-reason")).toHaveTextContent("Only a Finance Approver can approve or reject.");
    expect(screen.getByRole("button", { name: "Approve" })).toBeDisabled();
    expect(screen.queryByRole("button", { name: "Reject" })).not.toBeInTheDocument();
    cleanup();
    signInAs("billing_admin");
    await loadPage({ status: "draft" });
    expect(primary()).toBeNull();
    expect(screen.getByTestId("next-step")).toHaveTextContent("It waits for a Finance Approver.");
    expect(screen.getByText("Awaiting approval", { selector: "span.rounded-full, span.inline-flex" })).toBeInTheDocument();
  });
});

describe("one main button per state", () => {
  it.each([
    ["draft", "finance_approver", "Approve"], ["draft", "billing_admin", null], ["approved", "billing_admin", "Issue"], ["approved", "finance_approver", null],
    ["issued", "billing_admin", "Apply to invoice"], ["issued", "finance_approver", null], ["fully_applied", "billing_admin", null], ["voided", "billing_admin", null],
  ])("%s for %s: %s", async (status, role, label) => {
    signInAs(role);
    await loadPage({ status, remaining_amount: status === "fully_applied" ? 0 : 110 });
    if (label) expect(primary()).toHaveTextContent(label); else expect(primary()).toBeNull();
  });

  it("the menu keeps the rest and says why an entry is off", async () => {
    signInAs("billing_admin");
    await loadPage({ status: "approved" });
    expect(menu(/Email to customer/)).toBeDisabled();
    expect(screen.getByRole("menuitem", { name: /Email to customer/ })).toHaveTextContent("Issue it first.");
    expect(screen.getAllByRole("menuitem").map((i) => i.textContent.replace("Issue it first.", ""))).toEqual(["Download PDF", "Print", "Email to customer", "Void"]);
  });
});

describe("issuing", () => {
  const GOVERNED = { status: "approved", governed_tax: true, invoice_id: 2, invoice_number: "INV/2026/00002", currency: "GBP", seller_country: "GB", tax_name: "VAT",
    created_by_name: "Maya Maker", approved_by_name: "Ravi Kumar", created_at: "2026-12-28T10:00:00Z", issue_date: "2026-12-28", customer_note: "Sorry about that" };

  it("issues and applies in one step, once, and then says the balance, the email and where to look", async () => {
    let answer;
    mockIssue.mockReturnValue(new Promise((r) => { answer = r; }));
    mockInvoice.mockResolvedValue({ balance_due: "0.00" });
    await loadPage(GOVERNED);
    expect(screen.getByTestId("next-step")).toHaveTextContent("Approved by Ravi Kumar. Next: issue it and apply it to INV/2026/00002.");
    fireEvent.click(screen.getByRole("button", { name: "Issue and apply" }));
    expect(mockIssue).not.toHaveBeenCalled();
    fireEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Issue and apply" }));
    await waitFor(() => expect(primary()).toHaveTextContent("Working…"));
    expect(primary()).toBeDisabled();
    answer({ email_delivered: true, email_sent_to: "acme@example.com" });
    const ok = await screen.findByTestId("credit-success");
    expect(ok).toHaveTextContent("CN-0077 issued and applied. INV/2026/00002 balance is now £0.00. Email sent to acme@example.com.");
    expect(within(ok).getByRole("link", { name: "Open INV/2026/00002" })).toHaveAttribute("href", "/billing/invoices/2");
    expect(within(ok).getByRole("button", { name: "Download the PDF" })).toBeInTheDocument();
    expect(within(ok).getByRole("link", { name: "See the email log" })).toHaveAttribute("href", "#emails");
    expect(mockIssue).toHaveBeenCalledTimes(1);
    expect(mockIssue).toHaveBeenCalledWith(77, { apply: true });
  });

  it("shows the same summary as the inbox: invoice, net + VAT = total, where the tax comes from, reason, note, requester", async () => {
    await loadPage(GOVERNED);
    const facts = within(screen.getByRole("region", { name: "Summary" }));
    for (const t of ["£100.00 + VAT £10.00 = £110.00", "Taken back from the invoice, exactly as it was charged", "Service issue", "Sorry about that", "Maya Maker"]) expect(facts.getByText(t)).toBeInTheDocument();
    expect(facts.getByRole("link", { name: "INV/2026/00002" })).toHaveAttribute("href", "/billing/invoices/2");
    expect(screen.getAllByText(/created 28 Dec 2026/)).toHaveLength(1);
  });

  it("a typed credit keeps its two steps, and says when the email did not go out", async () => {
    mockIssue.mockResolvedValue({ email_delivered: false, email_sent_to: null });
    await loadPage({ status: "approved", invoice_id: 2, invoice_number: "INV-2", approved_by_name: "Ravi Kumar" });
    fireEvent.click(screen.getByRole("button", { name: "Issue" }));
    fireEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Issue credit note" }));
    await waitFor(() => expect(mockIssue).toHaveBeenCalledWith(77));
    expect(await screen.findByTestId("credit-success")).toHaveTextContent("CN-0077 issued. The email was not sent.");
  });

  it("then says which invoice it was applied to", async () => {
    await loadPage({ ...GOVERNED, status: "fully_applied", remaining_amount: 0, applied_to: [{ invoice_id: 2, invoice_number: "INV/2026/00002", amount: 110 }] });
    expect(screen.getByText(/^Applied to/)).toHaveTextContent("Applied to INV/2026/00002");
    expect(screen.queryByText(/Not yet applied/)).not.toBeInTheDocument();
    expect(screen.queryByTestId("next-step")).not.toBeInTheDocument();
  });
});

describe("applying to an invoice", () => {
  const openApply = async (over = {}) => {
    await loadPage({ status: "issued", remaining_amount: 110, ...over });
    fireEvent.click(screen.getByRole("button", { name: "Apply to invoice" }));
    const dialog = within(await screen.findByRole("dialog"));
    await dialog.findByRole("option", { name: /INV-5/ });
    return dialog;
  };
  const choose = (dialog, amount) => {
    fireEvent.change(dialog.getByLabelText("Invoice"), { target: { value: "5" } });
    fireEvent.change(dialog.getByLabelText("Amount"), { target: { value: amount } });
    fireEvent.click(dialog.getByRole("button", { name: "Apply" }));
  };

  it.each([["KWD", "0.001"], ["JPY", "1"], ["GBP", "0.01"]])("the amount's step follows the currency's decimals (%s -> %s)", async (currency, step) => {
    mockInvoices.mockResolvedValue({ items: [{ id: 5, invoice_number: "INV-5", currency, balance_due: 500 }] });
    expect((await openApply({ currency })).getByLabelText("Amount").getAttribute("step")).toBe(step);
  });

  it.each([["JPY", "10.5", /whole number for JPY/], ["KWD", "10.1234", /at most 3 decimal places for KWD/], ["USD", "0", /must be greater than 0/i], ["USD", "999", /cannot exceed the remaining credit balance/i]])(
    "refuses a wrong amount before the server is asked (%s %s)", async (currency, value, message) => {
      mockInvoices.mockResolvedValue({ items: [{ id: 5, invoice_number: "INV-5", currency, balance_due: 500 }] });
      const dialog = await openApply({ currency });
      choose(dialog, value);
      expect(await dialog.findByRole("alert")).toHaveTextContent(message);
      expect(mockApplyToInvoice).not.toHaveBeenCalled();
    });

  it("offers the customer's open invoices in the same currency, applies once and says the new balance", async () => {
    mockApplyToInvoice.mockResolvedValue({});
    mockInvoices.mockResolvedValue({ items: [{ id: 5, invoice_number: "INV-5", currency: "USD", balance_due: 500 }, { id: 6, invoice_number: "INV-6", currency: "EUR", balance_due: 9 }] });
    const dialog = await openApply();
    expect(mockInvoices).toHaveBeenCalledWith(expect.objectContaining({ customer_id: 5, currency: "USD" }));
    expect(dialog.queryByRole("option", { name: /INV-6/ })).not.toBeInTheDocument();
    expect(dialog.getByTestId("disabled-reason")).toHaveTextContent("Choose an invoice.");
    choose(dialog, "50");
    await waitFor(() => expect(mockApplyToInvoice).toHaveBeenCalledWith(77, { invoice_id: 5, amount: 50 }));
    expect(await screen.findByTestId("credit-success")).toHaveTextContent("$50.00 applied to INV-5. INV-5 balance is now $450.00.");
    expect(mockApplyToInvoice).toHaveBeenCalledTimes(1);
  });
});

describe("the menu's actions", () => {
  it("Void asks first, then voids once", async () => {
    await loadPage({ status: "issued" });
    fireEvent.click(menu("Void"));
    await screen.findByText(/Are you sure you want to void/i);
    expect(mockVoid).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "Void credit note" }));
    await waitFor(() => expect(mockVoid).toHaveBeenCalledWith(77, undefined));
    expect(mockVoid).toHaveBeenCalledTimes(1);
  });

  it("Download and Print ask the server for its PDF (full tax numbers), never one built in the browser", async () => {
    await loadPage({ status: "issued" });
    fireEvent.click(menu("Download PDF"));
    await waitFor(() => expect(mockDownloadCreditNotePdf).toHaveBeenCalledWith(77, "CN-0077.pdf"));
    fireEvent.click(menu("Print"));
    await waitFor(() => expect(mockPrintCreditNotePdf).toHaveBeenCalledWith(77, "CN-0077.pdf"));
  });
});

describe("CreditNoteDetailPage — Australian adjustment note reason", () => {
  it("shows the server's warning when the reason is missing, and nothing otherwise", async () => {
    const text = "Give a short reason for the adjustment (at least two words). You can still issue it.";
    await loadPage({ status: "approved", reason: null, adjustment_note_warning: text });
    expect(screen.getByTestId("adjustment-note-warning")).toHaveTextContent(text);
    cleanup();
    await loadPage({ adjustment_note_warning: null });
    expect(screen.queryByTestId("adjustment-note-warning")).toBeNull();
  });
});
