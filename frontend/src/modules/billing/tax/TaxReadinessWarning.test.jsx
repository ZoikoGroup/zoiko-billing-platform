import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { render, screen, cleanup } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";

// QTE-2026-00004 / INV-2026-00016 showed Tax 0.00 with no hint why: the org
// had no default tax rate and the product none of its own. The forms now
// say so instead of a silent 0.

const m = vi.hoisted(() => ({ readiness: vi.fn() }));
vi.mock("../../../service/billingService", () => ({ taxApi: { getReadiness: (...a) => m.readiness(...a) } }));

import TaxReadinessWarning from "./TaxReadinessWarning";

const renderIt = (props) => render(<MemoryRouter><TaxReadinessWarning currency="INR" {...props} /></MemoryRouter>);

beforeEach(() => vi.clearAllMocks());
afterEach(() => cleanup());

describe("TaxReadinessWarning", () => {
  it("warns when no default tax rate exists and lines carry no tax", async () => {
    m.readiness.mockResolvedValue({ configured: false, default_rate: null });
    renderIt({ lines: [{ description: "Support", tax_percentage: 0 }] });
    expect(await screen.findByRole("alert")).toHaveTextContent("No tax applied — choose a tax rate or set a Default Tax Rate");
    expect(screen.getByRole("link", { name: /set a default tax rate/i })).toHaveAttribute("href", "/billing/tax");
  });

  it("warns about the untaxed line even when another line is taxed", async () => {
    m.readiness.mockResolvedValue({ configured: false });
    renderIt({ lines: [{ description: "A", tax_percentage: 18 }, { description: "B", tax_percentage: 0 }] });
    expect(await screen.findByRole("alert")).toHaveTextContent("1 of 2 lines have no tax rate");
  });

  it("stays quiet when every line is taxed", async () => {
    m.readiness.mockResolvedValue({ configured: false });
    const onReadiness = vi.fn();
    const { container } = renderIt({ lines: [{ description: "Support", tax_percentage: 18 }], onReadiness });
    await vi.waitFor(() => expect(onReadiness).toHaveBeenCalled());
    expect(container).toBeEmptyDOMElement();
  });

  it("passes the default rate up so the form can prefill it", async () => {
    m.readiness.mockResolvedValue({ configured: true, default_rate: 18, default_tax_name: "GST 18%" });
    const onReadiness = vi.fn();
    renderIt({ lines: [], onReadiness });
    await vi.waitFor(() => expect(onReadiness).toHaveBeenCalledWith(expect.objectContaining({ default_rate: 18 })));
  });
});
