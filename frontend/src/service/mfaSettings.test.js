import { describe, it, expect, vi, beforeEach } from "vitest";

const { get } = vi.hoisted(() => ({ get: vi.fn() }));
vi.mock("./api", () => ({ api: { get: (...a) => get(...a) } }));

import { loadMfaSettings, resetMfaSettings } from "./mfaSettings";

beforeEach(() => { resetMfaSettings(); get.mockReset(); });

describe("loadMfaSettings", () => {
  it("reads both switches from the MFA status and shares one request", async () => {
    get.mockResolvedValue({ tenant_mfa_enabled: false, staff_mfa_required: true });
    const [a, b] = await Promise.all([loadMfaSettings(), loadMfaSettings()]);
    expect(a).toMatchObject({ tenantEnabled: false, staffRequired: true, loaded: true });
    expect(b).toBe(a);
    expect(get).toHaveBeenCalledTimes(1);
    expect(get).toHaveBeenCalledWith("/api/auth/mfa/status");
  });
  it("a missing field or a failed request counts as ON, so nothing is hidden by mistake", async () => {
    get.mockResolvedValue({ enrolled: true });
    expect(await loadMfaSettings()).toMatchObject({ tenantEnabled: true, staffRequired: true });
    resetMfaSettings();
    get.mockRejectedValue(new Error("401"));
    expect(await loadMfaSettings()).toMatchObject({ tenantEnabled: true, staffRequired: true, loaded: false });
  });
});
