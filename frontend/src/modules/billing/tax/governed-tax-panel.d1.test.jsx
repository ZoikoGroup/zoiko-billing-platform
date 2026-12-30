import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { render, screen, fireEvent, waitFor, cleanup } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";

// UK Part D, D1 and D2 on the draft page: the tax date can be seen and changed; a missing one needs a person to
// choose it; an out-of-date result is worked out when the draft is opened.

const m = vi.hoisted(() => ({ summary: vi.fn(), ensure: vi.fn(), update: vi.fn(), requestQuote: vi.fn() }));
vi.mock("../../../service/billingService", () => ({
  governedTaxApi: {
    invoiceSummary: (...a) => m.summary(...a),
    ensureQuote: (...a) => m.ensure(...a),
    requestQuote: (...a) => m.requestQuote(...a),
  },
  invoiceApi: { update: (...a) => m.update(...a) },
}));
vi.mock("./india-statutory", () => ({ default: () => null, GstSplit: () => null, componentsOfSummary: () => [] }));

const first = vi.hoisted(() => ({ get: vi.fn(), confirm: vi.fn() }));
vi.mock("../../tax-governance/smartHelpService", () => ({ getFirstInvoice: (...a) => first.get(...a), confirmFirstPdf: (...a) => first.confirm(...a) }));

import { createRoot } from "react-dom/client";
import GovernedTaxPanel, { FirstPdfCheck, TaxDateEditor } from "./governed-tax-panel";

const base = { invoice_id: 7, governed: true, status: "DRAFT", currency: "GBP", blocking_reasons: [], warnings: [], lines: [] };
const renderPanel = (props = {}) => render(<MemoryRouter><GovernedTaxPanel invoiceId={7} currency="GBP" issueDate="2026-12-23" {...props} /></MemoryRouter>);

beforeEach(() => {
  vi.clearAllMocks();
  m.update.mockResolvedValue({});
  m.ensure.mockResolvedValue({ action: "created" });
  first.get.mockResolvedValue({ items: [] });
  first.confirm.mockResolvedValue({});
});
afterEach(() => cleanup());

describe("India: place of supply to review", () => {
  it("is shown openly, and other notes stay among the context notes", async () => {
    m.summary.mockResolvedValue({ ...base, tax_date: "2026-12-30", currency: "INR", freshness: { status: "FRESH" }, warnings: [
      { code: "PLACE_OF_SUPPLY_REVIEW", message: "Check the place of supply: Karnataka, not Chandigarh." }, { code: "OTHER", message: "Another note" }] });
    renderPanel({ currency: "INR" });
    expect(await screen.findByRole("note")).toHaveTextContent("Review before issuingCheck the place of supply: Karnataka, not Chandigarh.");
    expect(screen.getByText("Context notes (1)")).toBeInTheDocument();
  });
});

describe("Tax date on a governed draft", () => {
  it("missing: says so, and only a click fills in the invoice date, then works the VAT out", async () => {
    m.summary.mockResolvedValue({ ...base, tax_date: null, freshness: { status: "REFUSED" } });
    renderPanel();
    expect(await screen.findByText("This invoice needs a tax date")).toBeInTheDocument();
    expect(m.update).not.toHaveBeenCalled();                              // never filled in automatically
    expect(m.ensure).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: /use the invoice date/i }));
    await waitFor(() => expect(m.update).toHaveBeenCalledWith(7, { tax_date: "2026-12-23" }));
    await waitFor(() => expect(m.ensure).toHaveBeenCalledWith(7));
  });

  it("present: shown in an editable field and saving it works the VAT out again", async () => {
    m.summary.mockResolvedValue({ ...base, tax_date: "2026-12-01", freshness: { status: "FRESH" } });
    renderPanel();
    const input = await screen.findByLabelText("Tax date (tax point)");
    expect(input).toHaveValue("1 Dec 2026");
    expect(screen.queryByText("This invoice needs a tax date")).not.toBeInTheDocument();
    fireEvent.change(input, { target: { value: "2026-12-02" } });
    fireEvent.click(screen.getByRole("button", { name: "Save tax date" }));
    await waitFor(() => expect(m.update).toHaveBeenCalledWith(7, { tax_date: "2026-12-02" }));
    await waitFor(() => expect(m.ensure).toHaveBeenCalledWith(7));
  });

  // The cause of the test above failing now and then: findBy… can return before React has run the effects of the first
  // render. Here the date is typed at exactly that moment, every time.
  it("a date typed the moment the field appears is kept", async () => {
    const box = document.body.appendChild(document.createElement("div"));
    const root = createRoot(box);
    const wasAct = globalThis.IS_REACT_ACT_ENVIRONMENT;
    globalThis.IS_REACT_ACT_ENVIRONMENT = false;
    try {
      const appeared = new Promise((resolve) => {
        const seen = new MutationObserver(() => {
          const input = box.querySelector("[data-date-input]");
          if (!input) return;
          seen.disconnect();
          fireEvent.change(input, { target: { value: "2026-12-02" } });
          resolve();
        });
        seen.observe(box, { childList: true, subtree: true });
      });
      root.render(<TaxDateEditor invoiceId={7} taxDate="2026-12-01" issueDate="2026-12-23" />);
      await appeared;
      await waitFor(() => expect(screen.getByRole("button", { name: "Save tax date" })).toBeEnabled());
      fireEvent.click(screen.getByRole("button", { name: "Save tax date" }));
      await waitFor(() => expect(m.update).toHaveBeenCalledWith(7, { tax_date: "2026-12-02" }));
    } finally {
      root.unmount(); box.remove();
      globalThis.IS_REACT_ACT_ENVIRONMENT = wasAct;
    }
  });

  it("a new saved date from the server replaces the one shown", () => {
    const { rerender } = render(<TaxDateEditor invoiceId={7} taxDate="2026-12-01" />);
    fireEvent.change(screen.getByLabelText("Tax date (tax point)"), { target: { value: "2026-12-02" } });
    rerender(<TaxDateEditor invoiceId={7} taxDate="2026-12-05" />);
    expect(screen.getByLabelText("Tax date (tax point)")).toHaveValue("5 Dec 2026");
  });

  it("an out-of-date result is worked out when the draft is opened, once", async () => {
    m.summary.mockResolvedValue({ ...base, tax_date: "2026-12-01", freshness: { status: "STALE" } });
    renderPanel();
    await waitFor(() => expect(m.ensure).toHaveBeenCalledTimes(1));
  });

  it("a current or refused result is not requested again on open", async () => {
    m.summary.mockResolvedValue({ ...base, tax_date: "2026-12-01", freshness: { status: "REFUSED" } });
    renderPanel();
    await screen.findByLabelText("Tax date (tax point)");
    expect(m.ensure).not.toHaveBeenCalled();
  });

  it("an issued invoice shows the tax date read-only", async () => {
    m.summary.mockResolvedValue({ ...base, status: "SENT", tax_date: "2026-12-01", freshness: { status: "COMMITTED" } });
    renderPanel();
    expect(await screen.findByText("Tax date")).toBeInTheDocument();
    expect(screen.queryByLabelText("Tax date (tax point)")).not.toBeInTheDocument();
  });
});

describe("Held invoice: plain next step (D-UKD-10)", () => {
  it("each blocking reason shows what to do next when the server gives one", async () => {
    m.summary.mockResolvedValue({ ...base, tax_date: "2026-12-01", freshness: { status: "REFUSED" }, blocking_reasons: [
      { code: "PRODUCT_CLASSIFICATION_MISSING", reason: "Product 3 has no approved tax classification.", owner: "TENANT",
        next_step: "A product on this invoice has no approved tax code. Give it one in Tax governance > Set up a country > Products, and ask your Finance Approver to approve it." },
      { code: "OTHER", reason: "Something else.", owner: "TENANT" }] });
    renderPanel();
    const steps = await screen.findAllByTestId("blocking-next-step");
    expect(steps).toHaveLength(1);
    expect(steps[0]).toHaveTextContent("Set up a country > Products");
  });
});

describe("items 251 and 257", () => {
  it("shows component, rate and source, also for a line without a component", async () => {
    m.summary.mockResolvedValue({ ...base, status: "SENT", currency: "AUD", tax_date: "2026-12-01", freshness: { status: "COMMITTED" },
      rule_pack: { code: "AU-GST-DOMESTIC-SERVICES", version: "3" }, lines: [
        { line_number: 1, tax_code: "DIG-STD", taxable_amount: "100.00", components: [{ component_code: "GST", label: "GST", rate_percent: "10.0000", tax_amount: "10.00" }] },
        { line_number: 2, tax_code: "DIG-STD", taxable_amount: "0.00", components: [] }] });
    renderPanel({ currency: "AUD" });
    const cell = (await screen.findAllByText("AU-GST-DOMESTIC-SERVICES v3 · tax code DIG-STD"));
    expect(cell).toHaveLength(2);
    expect(cell[0].closest("tr")).toHaveTextContent(/GST10%/);
    expect(cell[1].closest("tr")).toHaveTextContent(/None—/);
  });
  it("asks once whether the first PDF was checked, and a person says so", async () => {
    first.get.mockResolvedValue({ items: [{ invoice_id: 7, steps: [{ key: "pdf", done: false }] }] });
    render(<FirstPdfCheck invoiceId={7} />);
    fireEvent.click(await screen.findByRole("button", { name: "I checked the PDF" }));
    await waitFor(() => expect(first.confirm).toHaveBeenCalledWith(7));
    expect(await screen.findByText(/The PDF check is recorded/)).toBeInTheDocument();
  });
});
