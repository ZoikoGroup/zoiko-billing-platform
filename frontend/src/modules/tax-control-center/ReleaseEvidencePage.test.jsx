import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";

const current = { user: null };
vi.mock("../../api/client", () => ({ getStoredUser: () => current.user }));
vi.mock("./releaseEvidenceService", () => ({ getGateEvidence: vi.fn(), getReleaseEvidence: vi.fn() }));

import { getGateEvidence } from "./releaseEvidenceService";
import ReleaseEvidencePage from "./ReleaseEvidencePage";

const wrap = () => render(<MemoryRouter><ReleaseEvidencePage /></MemoryRouter>);

beforeEach(() => {
  vi.clearAllMocks();
  getGateEvidence.mockResolvedValue({ items: [{ scope_id: 1, title: "UK VAT", jurisdiction_code: "GB", state: "INVENTORY",
    gates: [{ gate: "G1", name: "Legal", owner_role: "Legal", evidence_status: "ATTACHED", result: "PASS" },
      { gate: "G2", name: "Finance", owner_role: "Finance", evidence_status: "MISSING", result: "NOT_RUN" }] }] });
});

describe("Release evidence", () => {
  it("lists gates with evidence status and owner role", async () => {
    current.user = { platform_role: "auditor" };
    wrap();
    expect(await screen.findByText("ATTACHED")).toBeInTheDocument();
    expect(screen.getByText("MISSING")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /download evidence bundle/i })).toBeInTheDocument();
  });
  it("is closed to the tax publisher and never calls the API", () => {
    current.user = { platform_role: "tax_publisher" };
    wrap();
    expect(screen.getByRole("alert")).toHaveTextContent("No access to Release evidence");
    expect(getGateEvidence).not.toHaveBeenCalled();
  });
});
