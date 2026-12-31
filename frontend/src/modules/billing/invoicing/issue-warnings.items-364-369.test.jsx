import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";

import { api } from "../../../service/api";
import { getIssueWarnings } from "../../tax-governance/smartHelpService";
import { invoiceName } from "../../../utils/companyLabel";
import { readyWords } from "../../tax-governance/ReadyToInvoice";
import InvoicePDFPreview from "./invoice-pdf-preview";
import IssueWarnings from "./issue-warnings";

const WARNINGS = [
  { key: "name", text: 'Company name looks like a placeholder ("NA").', link: "/billing/tax/governance/entities", button: "Correct the name" },
  { key: "reply", text: "This company has no billing email.", link: "/billing/settings", button: "Add the billing email" },
];

describe("Before an invoice is issued (items 365 to 367)", () => {
  it("shows each warning with the place to correct it, and nothing without warnings", () => {
    const { container, rerender } = render(<MemoryRouter><IssueWarnings items={WARNINGS} /></MemoryRouter>);
    expect(screen.getAllByRole("listitem")).toHaveLength(2);
    expect(screen.getByRole("link", { name: "Add the billing email" })).toHaveAttribute("href", "/billing/settings");
    rerender(<MemoryRouter><IssueWarnings items={[]} /></MemoryRouter>);
    expect(container).toBeEmptyDOMElement();
  });

  it("the wizard asks the address the server has", async () => {
    const get = vi.spyOn(api, "get").mockResolvedValue({ items: WARNINGS });
    expect(await getIssueWarnings(2, [1, 0])).toEqual(WARNINGS);
    expect(get).toHaveBeenCalledWith("/billing/invoices/issue-warnings?seller_entity_id=2&product_id=1&product_id=0");
    get.mockRestore();
  });

  it.each([["NA", ""], ["n/a", ""], ["Test", ""], ["Your company", ""], ["AB", ""], [null, ""], ["IBM", "IBM"], ["Test Kitchen", "Test Kitchen"]])(
    "a name typed only to get past a form is missing: %s", (typed, said) => expect(invoiceName(typed)).toBe(said));

  it("the preview prints the organization's name instead of NA", () => {
    render(<InvoicePDFPreview form={{}} orgSettings={{ organization_name: "AMAZONS", company_name: "AMAZONS" }}
      seller={{ id: 2, display_name: "NA", legal_name: "NA", country_code: "IN", is_default: false }} />);
    expect(screen.getAllByText("AMAZONS").length).toBeGreaterThan(0);
    expect(screen.queryByText("NA")).toBeNull();
  });

  it("Ready to invoice says it in its chip", () => {
    const row = { key: "details", required: true, done: false, label: "Company details", detail: 'Company name looks like a placeholder ("NA").' };
    expect(readyWords({ ready: false, rows: [row] }).text).toBe("1 thing left: the company name looks like a placeholder");
  });
});
