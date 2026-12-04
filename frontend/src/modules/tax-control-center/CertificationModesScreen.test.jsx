import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";

const current = { user: null };
vi.mock("../../api/client", () => ({ getStoredUser: () => current.user }));
vi.mock("./taxComplianceService", () => ({
  getEnforcementModes: vi.fn(),
  setEnforcementMode: vi.fn(),
  listUnmatchedCertificationScopes: vi.fn(),
  backfillCertificationIdentity: vi.fn(),
}));

import * as svc from "./taxComplianceService";
import { CertificationModesPage } from "./CertificationModesScreen";
import { canChangeCertificationModes } from "./access";

const FLAGS = ["PAYMENTS", "TAX_NATIVE", "TAX_PROVIDER", "TENANT_MANAGED", "E_INVOICE", "REPORTING"];
const payload = (over = {}) => ({
  modes: ["off", "audit", "enforce"], scopes_without_seller: 0,
  items: FLAGS.map((flag) => ({ flag, mode: flag === "E_INVOICE" ? "enforce" : "audit", source: "db", default: "audit" })), ...over,
});
const wrap = () => render(<MemoryRouter><CertificationModesPage /></MemoryRouter>);

beforeEach(() => {
  vi.clearAllMocks();
  svc.listUnmatchedCertificationScopes.mockResolvedValue({ items: [], count: 0, without_seller: 0, without_registration: 0 });
  current.user = { id: 1, platform_role: "platform_administrator" };
});

describe("Certification modes page (D-R2-c)", () => {
  it("only platform_administrator may open it", () => {
    for (const role of ["tax_reviewer", "tax_publisher", "auditor", "release_signatory", "tenant_tax_approver", "support_operator", null]) {
      expect(canChangeCertificationModes(role)).toBe(false);
    }
    expect(canChangeCertificationModes("platform_administrator")).toBe(true);
    current.user = { id: 2, platform_role: "release_signatory" };
    wrap();
    expect(screen.getByRole("alert")).toHaveTextContent(/No access to Certification modes/);
    expect(svc.getEnforcementModes).not.toHaveBeenCalled();
    expect(svc.listUnmatchedCertificationScopes).not.toHaveBeenCalled();
  });

  it("lists the six flags with their current mode", async () => {
    svc.getEnforcementModes.mockResolvedValue(payload());
    wrap();
    expect(await screen.findAllByRole("button", { name: "Change mode" })).toHaveLength(6);
    for (const flag of FLAGS) {
      expect(screen.getByText(new RegExp(`^${flag.replace("_", "[ _]")}:`, "i"))).toBeInTheDocument();
    }
  });

  it("changing a mode needs a reason, sends it and reloads", async () => {
    svc.getEnforcementModes.mockResolvedValue(payload());
    svc.setEnforcementMode.mockResolvedValue({ flag: "PAYMENTS", mode: "enforce" });
    wrap();
    const user = userEvent.setup();
    await screen.findAllByRole("button", { name: "Change mode" });
    await user.selectOptions(screen.getAllByLabelText("New mode")[0], "enforce");
    const button = screen.getAllByRole("button", { name: "Change mode" })[0];
    expect(button).toBeDisabled();                                       // no reason yet
    await user.type(screen.getAllByLabelText(/Reason/)[0], "audit review is clean");
    await user.click(button);
    await waitFor(() => expect(svc.setEnforcementMode).toHaveBeenCalledWith("PAYMENTS", { mode: "enforce", reason: "audit review is clean" }));
    await waitFor(() => expect(svc.getEnforcementModes).toHaveBeenCalledTimes(2));
  });

  it("shows the 409 unmatched-scopes refusal clearly", async () => {
    svc.getEnforcementModes.mockResolvedValue(payload({ scopes_without_seller: 2 }));
    svc.setEnforcementMode.mockRejectedValue(new Error("2 certification scope(s) have no seller legal entity set and can never match a request."));
    wrap();
    const user = userEvent.setup();
    expect(await screen.findByRole("note")).toHaveTextContent(/2 certification scope/);
    await user.selectOptions(screen.getAllByLabelText("New mode")[0], "enforce");
    await user.type(screen.getAllByLabelText(/Reason/)[0], "audit review is clean");
    await user.click(screen.getAllByRole("button", { name: "Change mode" })[0]);
    expect(await screen.findByRole("alert")).toHaveTextContent(/no seller legal entity/);
  });
});
