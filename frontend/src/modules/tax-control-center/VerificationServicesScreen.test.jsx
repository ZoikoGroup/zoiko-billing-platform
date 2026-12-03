import { describe, it, expect, vi } from "vitest";
import { render, screen } from "@testing-library/react";

const { getVerificationStatus } = vi.hoisted(() => ({ getVerificationStatus: vi.fn() }));
vi.mock("./taxComplianceService", () => ({ getVerificationStatus: (...a) => getVerificationStatus(...a) }));

import VerificationServicesScreen from "./VerificationServicesScreen";

describe("Verification services tab", () => {
  it("shows on/off state and counts only", async () => {
    getVerificationStatus.mockResolvedValue({ window_days: 30, services: [
      { service: "hmrc_vat", enabled: false, transport_configured: false, attempts: 0, by_outcome: {} },
      { service: "abn_lookup", enabled: true, transport_configured: true, attempts: 3, by_outcome: { VERIFIED: 2, UNAVAILABLE: 1 } },
    ] });
    render(<VerificationServicesScreen />);
    expect(await screen.findByText("HMRC VAT number check")).toBeTruthy();
    expect(screen.getByText(/Switched off/)).toBeTruthy();
    expect(screen.getByText(/VERIFIED: 2, UNAVAILABLE: 1/)).toBeTruthy();
  });
});
