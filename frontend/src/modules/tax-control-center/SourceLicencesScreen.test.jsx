import { describe, it, expect, vi } from "vitest";
import { render, screen } from "@testing-library/react";

const { getSourceLicences } = vi.hoisted(() => ({ getSourceLicences: vi.fn() }));
vi.mock("./taxComplianceService", () => ({ getSourceLicences: (...a) => getSourceLicences(...a) }));

import SourceLicencesScreen from "./SourceLicencesScreen";

describe("Source licences tab", () => {
  it("shows licence metadata, counts and frozen markets", async () => {
    getSourceLicences.mockResolvedValue({ counts: { REVOKED: 1 }, items: [
      { id: 1, handoff_ref: "S11", licensor: "HMRC", terms_url: "https://example.test/l", attribution_text: "Contains public sector information", expires_at: null, effective_status: "REVOKED", status_reason: "withdrawn" },
    ], impact: { frozen_markets: [{ jurisdiction_code: "GB", tax_type: "VAT" }], frozen_packs: [] } });
    render(<SourceLicencesScreen />);
    expect(await screen.findByText(/S11: HMRC/)).toBeTruthy();
    expect(screen.getByRole("alert").textContent).toMatch(/GB VAT/);
  });
});
