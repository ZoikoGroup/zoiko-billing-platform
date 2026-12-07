import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { render, screen, fireEvent, waitFor, cleanup } from "@testing-library/react";

// Contract Settings: grouped sections, only settings the server applies
// (contract_service.py), retainers shown read-only (edited in Billing
// settings), invalid values block Save, and the save payload holds exactly
// the persisted contract fields.

const m = vi.hoisted(() => ({ get: vi.fn(), update: vi.fn() }));
vi.mock("../../../service/billingService", () => ({
  settingsApi: { get: (...a) => m.get(...a), update: (...a) => m.update(...a) },
}));

import ContractSettingsPage, { validateContractSettings, buildContractSettingsPayload, renderContractNumber, describeDays } from "./settings";

const SAVED = {
  default_contract_prefix: "AGR-", contract_number_format: "{PREFIX}{NUMBER}", auto_generate_contract_number: true,
  default_notice_period_days: 30, default_contract_term_days: 365, auto_renew_default: false, default_renewal_term_days: 365,
  default_terms_and_conditions: null, require_customer_signature: false, require_org_signature: true, enable_retainers: false,
};
beforeEach(() => { vi.clearAllMocks(); m.get.mockResolvedValue(SAVED); m.update.mockResolvedValue({}); });
afterEach(() => cleanup());
const save = () => screen.getByRole("button", { name: /save changes/i });

describe("Contract Settings layout", () => {
  it("shows grouped sections, a 5-digit number preview and no unsaved-only settings", async () => {
    render(<ContractSettingsPage />);
    await screen.findByLabelText("Contract numbering prefix");
    expect(screen.getAllByRole("heading", { level: 2 }).map((h) => h.textContent))
      .toEqual(["Contract numbers", "New contract defaults", "Signatures", "Related settings"]);
    expect(screen.getByText("AGR-00001")).toBeInTheDocument();
    expect(screen.queryByText(/logo/i)).toBeNull();
    expect(screen.queryByLabelText("Enable auto-renewal")).toBeNull();
    expect(screen.queryByLabelText("Enable retainers")).toBeNull();
    // Retainers: read-only with a link to where it is edited.
    expect(screen.getByRole("link", { name: /change in billing settings/i })).toHaveAttribute("href", "/billing/settings");
    expect(save()).toBeDisabled();
  });

  it("turning automatic numbering off disables prefix and format", async () => {
    render(<ContractSettingsPage />);
    fireEvent.click(await screen.findByRole("switch", { name: "Auto-generate contract numbers" }));
    expect(screen.getByLabelText("Contract numbering prefix")).toBeDisabled();
    expect(screen.getByLabelText("Contract numbering format")).toBeDisabled();
    expect(screen.getByText(/prefix and format below aren't used/)).toBeInTheDocument();
  });

  it("an invalid day count blocks Save with an inline error", async () => {
    render(<ContractSettingsPage />);
    fireEvent.change(await screen.findByLabelText("Default notice period days"), { target: { value: "0" } });
    expect(screen.getByRole("alert")).toHaveTextContent(/from 1 to 365/);
    expect(save()).toBeDisabled();
    fireEvent.change(screen.getByLabelText("Default notice period days"), { target: { value: "" } });
    expect(save()).toBeDisabled();
  });

  it("a custom pattern without {NUMBER} blocks Save", async () => {
    render(<ContractSettingsPage />);
    fireEvent.change(await screen.findByLabelText("Contract numbering format"), { target: { value: "custom" } });
    fireEvent.change(screen.getByLabelText("Custom numbering pattern"), { target: { value: "{PREFIX}" } });
    expect(screen.getByRole("alert")).toHaveTextContent(/must include \{NUMBER\}/);
    expect(save()).toBeDisabled();
  });

  it("saves only the persisted contract fields, with day counts as numbers", async () => {
    render(<ContractSettingsPage />);
    fireEvent.change(await screen.findByLabelText("Default contract term days"), { target: { value: "730" } });
    expect(screen.getByText("≈ 2 years")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("switch", { name: "Default auto-renewal" }));
    fireEvent.click(screen.getByRole("switch", { name: "Require customer signature" }));
    fireEvent.change(screen.getByLabelText("Default terms and conditions"), { target: { value: "Net 30." } });
    fireEvent.click(save());
    await waitFor(() => expect(m.update).toHaveBeenCalledTimes(1));
    expect(m.update.mock.calls[0][0]).toEqual({
      auto_generate_contract_number: true, default_contract_prefix: "AGR-", contract_number_format: "{PREFIX}{NUMBER}",
      default_contract_term_days: 730, default_notice_period_days: 30, auto_renew_default: true, default_renewal_term_days: 365,
      default_terms_and_conditions: "Net 30.", require_customer_signature: true, require_org_signature: true,
    });
    await waitFor(() => expect(save()).toBeDisabled());   // saved: nothing left to save
  });

  it("asks before Refresh discards unsaved edits", async () => {
    render(<ContractSettingsPage />);
    fireEvent.change(await screen.findByLabelText("Contract numbering prefix"), { target: { value: "C-" } });
    fireEvent.click(screen.getByRole("button", { name: /refresh/i }));
    expect(screen.getByText("Discard unsaved changes?")).toBeInTheDocument();
    expect(m.get).toHaveBeenCalledTimes(1);
  });

  it("a failed load shows an error with Retry, not editable defaults", async () => {
    m.get.mockRejectedValueOnce(new Error("boom"));
    render(<ContractSettingsPage />);
    expect(await screen.findByText("Couldn't load contract settings")).toBeInTheDocument();
    expect(screen.queryByLabelText("Contract numbering prefix")).toBeNull();
  });
});

describe("helpers", () => {
  it("validate, build and preview", () => {
    const ok = { default_contract_prefix: "CTR-", contract_number_format: "{NUMBER}", default_contract_term_days: "365", default_notice_period_days: "30", default_renewal_term_days: "90", default_terms_and_conditions: "  " };
    expect(validateContractSettings(ok)).toEqual({});
    expect(validateContractSettings({ ...ok, default_contract_prefix: "X".repeat(21), default_contract_term_days: "1.5" })).toMatchObject({ prefix: expect.any(String), term: expect.any(String) });
    expect(buildContractSettingsPayload({ ...ok, auto_generate_contract_number: true }).default_terms_and_conditions).toBe("");
    expect(renderContractNumber("{NUMBER}", "X-")).toBe("00001");
    expect(describeDays("90")).toBe("about 3 months");
    expect(describeDays("14")).toBe("");
  });
});
