import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { axe } from "../../test/a11y";

/* Part B and C screens (release evidence, pilot readiness): axe-core scan of what jsdom can see. Colour contrast,
 * target size and focus visibility are not measurable here (see WCAG_AUDIT.md); this is not a conformance claim. */

vi.setConfig({ testTimeout: 30000 });
const WCAG = {
  runOnly: { type: "tag", values: ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"] },
  rules: { "color-contrast": { enabled: false } },
};

vi.mock("../../api/client", () => ({ getStoredUser: () => ({ platform_role: "auditor" }) }));
vi.mock("./releaseEvidenceService", () => ({ getGateEvidence: vi.fn(), getReleaseEvidence: vi.fn() }));
vi.mock("./pilotService", () => ({ getReadiness: vi.fn(), getPilotTenants: vi.fn(), getPilotReconciliations: vi.fn(), getFilingPreview: vi.fn() }));

import ReleaseEvidencePage from "./ReleaseEvidencePage";
import PilotReadinessPage from "./PilotReadinessPage";
import { getGateEvidence } from "./releaseEvidenceService";
import { getPilotReconciliations, getPilotTenants, getReadiness } from "./pilotService";

beforeEach(() => {
  getGateEvidence.mockResolvedValue({ items: [{ scope_id: 1, title: "UK VAT", jurisdiction_code: "GB", state: "INVENTORY",
    gates: [{ gate: "G1", name: "Legal", owner_role: "Legal", evidence_status: "MISSING", result: "NOT_RUN" }] }] });
  getReadiness.mockResolvedValue({ notice: "Information only.", items: [{ scope_id: 1, title: "UK VAT", state: "INVENTORY", met: 0, total: 1,
    preconditions: [{ key: "approved_pack", label: "Approved rule-pack version", status: "NOT_MET", owner_role: "Tax Lead", detail: null }] }] });
  getPilotTenants.mockResolvedValue({ items: [{ id: 1, scope_id: 1, organization_id: 2, status: "ACTIVE" }] });
  getPilotReconciliations.mockResolvedValue({ items: [{ scope_id: 1, day: "2026-12-08", status: "CLEAN", exceptions: [] }] });
});

describe("Part B and C screens: automated accessibility", () => {
  it("release evidence has no axe violations", async () => {
    const { container } = render(<MemoryRouter><ReleaseEvidencePage /></MemoryRouter>);
    await screen.findByText("MISSING");
    expect(await axe(container, WCAG)).toHaveNoViolations();
  });
  it("pilot readiness has no axe violations", async () => {
    const { container } = render(<MemoryRouter><PilotReadinessPage /></MemoryRouter>);
    await screen.findByText("Approved rule-pack version");
    expect(await axe(container, WCAG)).toHaveNoViolations();
  });
});
