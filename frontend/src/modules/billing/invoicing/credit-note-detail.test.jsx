import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, waitFor, fireEvent, cleanup , within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";

// credit-note-detail.jsx money-affecting actions (approve / issue / void /
// apply-to-invoice) fire straight off a single button click via handleAction —
// there is no window.confirm(), MFA, step-up, or typed audit-reason gate
// anywhere in the component (verified by reading every action handler below).
// These tests assert the real API surface and, where relevant, document that
// single-click-fires-immediately behavior rather than fabricating a
// confirmation step that doesn't exist.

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
});

describe("CreditNoteDetailPage — happy path", () => {
  it("approving a draft credit note fires creditNoteApi.approve exactly once with its id after the user confirms the consequence (UX-002)", async () => {
    signInAs("finance_approver");
    await loadPage({ status: "draft" });

    const approveBtn = await screen.findByRole("button", { name: "Approve" });
    fireEvent.click(approveBtn);
    expect(mockApprove).not.toHaveBeenCalled();
    expect(screen.getByText(/can then be issued/i)).toBeInTheDocument();
    const dialog = within(screen.getByRole("dialog"));
    fireEvent.change(dialog.getByLabelText(/Reason/), { target: { value: "too short" } });       // 9 characters
    expect(dialog.getByRole("button", { name: "Approve" })).toBeDisabled();
    fireEvent.change(dialog.getByLabelText(/Reason/), { target: { value: "Amounts checked" } });
    fireEvent.click(dialog.getByRole("button", { name: "Approve" }));

    await waitFor(() => expect(mockApprove).toHaveBeenCalledTimes(1));
    expect(mockApprove).toHaveBeenCalledWith(77, "Amounts checked");
  });

  it("a credit note waiting for approval says so instead of showing Draft", async () => {
    await loadPage({ status: "draft" });
    expect((await screen.findAllByText("Waiting for approval")).length).toBeGreaterThan(0);
    expect(screen.queryByText("Draft")).not.toBeInTheDocument();
  });

  it("an org admin sees why they cannot approve instead of an Approve button that 403s", async () => {
    signInAs("org_admin");
    await loadPage({ status: "draft" });

    expect(screen.getByText(/Approval requires a Finance Approver/i)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Approve" })).not.toBeInTheDocument();
    expect(mockApprove).not.toHaveBeenCalled();
  });

  it("issuing an approved credit note fires creditNoteApi.issue exactly once with its id", async () => {
    await loadPage({ status: "approved" });

    const issueBtn = await screen.findByRole("button", { name: "Issue" });
    fireEvent.click(issueBtn);
    expect(mockIssue).not.toHaveBeenCalled();
    expect(screen.getByText(/cannot be edited/i)).toBeInTheDocument();
    fireEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Issue credit note" }));

    await waitFor(() => expect(mockIssue).toHaveBeenCalledTimes(1));
    expect(mockIssue).toHaveBeenCalledWith(77);
  });
});

describe("CreditNoteDetailPage — a credit reversed from its invoice (items 94 to 96, 99)", () => {
  const GOVERNED = { status: "approved", governed_tax: true, invoice_id: 2, invoice_number: "INV/2026/00002", currency: "GBP",
    approved_by_name: "Ravi Kumar", created_at: "2026-12-28T10:00:00Z", issue_date: "2026-12-28" };

  it("issues and applies in one step, and says plainly what is next", async () => {
    await loadPage(GOVERNED);
    expect(screen.getByTestId("next-step")).toHaveTextContent("Approved by Ravi Kumar. Next: issue it and apply it to INV/2026/00002.");
    fireEvent.click(screen.getByRole("button", { name: "Issue and apply to INV/2026/00002" }));
    fireEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Issue and apply" }));
    await waitFor(() => expect(mockIssue).toHaveBeenCalledWith(77, { apply: true }));
  });

  it("says created until it is issued, shows the status once and what is not applied yet", async () => {
    await loadPage(GOVERNED);
    expect(screen.getAllByText(/created 28 Dec 2026|created Dec 28, 2026/).length).toBeGreaterThan(0);
    expect(screen.queryByText(/issued (28 Dec|Dec 28)/)).not.toBeInTheDocument();
    expect(screen.getAllByText("Approved")).toHaveLength(1);
    expect(screen.getByText(/^Not yet applied: .*110\.00/)).toBeInTheDocument();
  });

  it("then says which invoice it was applied to", async () => {
    mockGet.mockResolvedValue(baseCreditNote({ ...GOVERNED, status: "fully_applied", remaining_amount: 0 }));
    mockListApplications.mockResolvedValue([{ id: 1, invoice_id: 2, invoice_number: "INV/2026/00002", amount: 110 }]);
    mockGetTimeline.mockResolvedValue({ entries: [] });
    mockListCommunications.mockResolvedValue([]);
    mockGetCustomerBalance.mockResolvedValue(null);
    mockGetConfig.mockResolvedValue({ relationship_terminology: "customer" });
    renderPage();
    expect(await screen.findByText(/^Applied to INV\/2026\/00002: .*110\.00/)).toBeInTheDocument();
    expect(screen.queryByText(/Not yet applied/)).not.toBeInTheDocument();
    expect(screen.queryByTestId("next-step")).not.toBeInTheDocument();
  });

  it("a typed credit keeps its two steps", async () => {
    await loadPage({ status: "approved", invoice_id: 2, invoice_number: "INV-2", approved_by_name: "Ravi Kumar" });
    expect(screen.getByTestId("next-step")).toHaveTextContent("Approved by Ravi Kumar. Next: issue it to the customer.");
    expect(screen.getByRole("button", { name: "Issue" })).toBeInTheDocument();
  });
});

describe("CreditNoteDetailPage — apply-to-invoice validation", () => {
  it.each([["KWD", "0.001"], ["JPY", "1"], ["GBP", "0.01"]])(
    "the apply-amount input step follows the currency decimals (%s -> %s)", async (currency, step) => {
      await loadPage({ status: "issued", remaining_amount: 110, currency });
      fireEvent.click(screen.getByRole("button", { name: "Apply to Invoice" }));
      const [, amountInput] = await waitFor(() => screen.getAllByRole("spinbutton"));
      expect(amountInput.getAttribute("step")).toBe(step);
    });

  it.each([["JPY", "10.5", /whole number for JPY/], ["KWD", "10.1234", /at most 3 decimal places for KWD/]])(
    "B3: too many decimals for the credit note's currency is refused before the API call (%s %s)", async (currency, value, message) => {
      await loadPage({ status: "issued", remaining_amount: 1000, currency });
      fireEvent.click(screen.getByRole("button", { name: "Apply to Invoice" }));
      const [invoiceInput, amountInput] = await waitFor(() => screen.getAllByRole("spinbutton"));
      fireEvent.change(invoiceInput, { target: { value: "5" } });
      fireEvent.change(amountInput, { target: { value: value } });
      fireEvent.click(screen.getByRole("button", { name: "Apply" }));
      await screen.findByText(message);
      expect(mockApplyToInvoice).not.toHaveBeenCalled();
    });

  it("blocks the API call and shows an error when amount is zero", async () => {
    await loadPage({ status: "issued", remaining_amount: 110 });

    fireEvent.click(screen.getByRole("button", { name: "Apply to Invoice" }));
    // The Invoice ID / Amount labels aren't wired via htmlFor, so address the
    // two number inputs (spinbuttons) by their fixed order in the modal.
    const [invoiceInput, amountInput] = await waitFor(() => screen.getAllByRole("spinbutton"));
    fireEvent.change(invoiceInput, { target: { value: "5" } });
    fireEvent.change(amountInput, { target: { value: "0" } });

    fireEvent.click(screen.getByRole("button", { name: "Apply" }));

    await screen.findByText(/Amount must be greater than 0/i);
    expect(mockApplyToInvoice).not.toHaveBeenCalled();
  });

  it("blocks the API call and shows an error when amount exceeds the remaining credit balance", async () => {
    await loadPage({ status: "issued", remaining_amount: 110 });

    fireEvent.click(screen.getByRole("button", { name: "Apply to Invoice" }));
    const [invoiceInput, amountInput] = await waitFor(() => screen.getAllByRole("spinbutton"));
    fireEvent.change(invoiceInput, { target: { value: "5" } });
    fireEvent.change(amountInput, { target: { value: "999" } });

    fireEvent.click(screen.getByRole("button", { name: "Apply" }));

    await screen.findByText(/cannot exceed the remaining credit balance/i);
    expect(mockApplyToInvoice).not.toHaveBeenCalled();
  });

  it("applies with valid amount and calls creditNoteApi.applyToInvoice exactly once with the expected args", async () => {
    await loadPage({ status: "issued", remaining_amount: 110 });

    fireEvent.click(screen.getByRole("button", { name: "Apply to Invoice" }));
    const [invoiceInput, amountInput] = await waitFor(() => screen.getAllByRole("spinbutton"));
    fireEvent.change(invoiceInput, { target: { value: "5" } });
    fireEvent.change(amountInput, { target: { value: "50" } });

    fireEvent.click(screen.getByRole("button", { name: "Apply" }));

    await waitFor(() => expect(mockApplyToInvoice).toHaveBeenCalledTimes(1));
    expect(mockApplyToInvoice).toHaveBeenCalledWith(77, { invoice_id: 5, amount: 50 });
  });
});

describe("CreditNoteDetailPage — void has no confirmation gate", () => {
  it("clicking 'Void Credit Note' in the modal fires creditNoteApi.void immediately — no typed confirmation, MFA, or step-up is required", async () => {
    await loadPage({ status: "issued" });

    // Opens a plain Modal; the reason textarea is explicitly optional
    // ("Reason (optional)") and there is no second confirmation step.
    fireEvent.click(screen.getByRole("button", { name: "Void" }));
    await screen.findByText(/Are you sure you want to void/i);

    fireEvent.click(screen.getByRole("button", { name: "Void Credit Note" }));

    await waitFor(() => expect(mockVoid).toHaveBeenCalledTimes(1));
    expect(mockVoid).toHaveBeenCalledWith(77, undefined);
  });
});

describe("CreditNoteDetailPage — the PDF is the server's (full tax numbers)", () => {
  it("Download asks the server for the credit note PDF instead of building one in the browser", async () => {
    mockDownloadCreditNotePdf.mockResolvedValue(undefined);
    await loadPage({ status: "issued" });

    fireEvent.click((await screen.findAllByRole("button", { name: "Download" }))[0]);

    await waitFor(() => expect(mockDownloadCreditNotePdf).toHaveBeenCalledTimes(1));
    expect(mockDownloadCreditNotePdf).toHaveBeenCalledWith(77, "CN-0077.pdf");
    fireEvent.click(screen.getByRole("button", { name: "Print" }));                  // item 104: the same server PDF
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
