import { renderHook, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

const auth = { user: { id: 5 }, role: "billing_admin" };
const get = vi.fn();
vi.mock("../context/AuthContext", () => ({ useAuth: () => auth }));
vi.mock("../service/api", () => ({ api: { get: (...a) => get(...a) } }));

import useCapabilities, { clearCapabilitiesCache, defaultCapabilities } from "./useCapabilities";

beforeEach(() => { clearCapabilitiesCache(); get.mockReset(); auth.role = "billing_admin"; auth.user = { id: 5 }; });

describe("capability list", () => {
  it("role defaults match the server's rules today", () => {
    expect(defaultCapabilities("billing_admin")["invoice.issue"]).toBe(true);
    expect(defaultCapabilities("finance_approver")["invoice.issue"]).toBe(false);
    expect(defaultCapabilities("finance_approver")["accounting_export.use"]).toBe(true);
    expect(defaultCapabilities("auditor")["audit_log.read"]).toBe(false);
    expect(defaultCapabilities(undefined)["invoice.issue"]).toBe(true);        // no session: hide nothing, the server decides
  });

  it("uses the server list when it arrives (enforce takes Stripe from Billing Admin)", async () => {
    get.mockResolvedValue({ role: "billing_admin", capabilities: { "stripe_connect.manage": false, "invoice.issue": true } });
    const { result } = renderHook(() => useCapabilities());
    expect(result.current.can("stripe_connect.manage")).toBe(true);            // role default until the answer arrives
    await waitFor(() => expect(result.current.ready).toBe(true));
    expect(result.current.can("stripe_connect.manage")).toBe(false);
    expect(result.current.can("invoice.issue")).toBe(true);
    expect(get).toHaveBeenCalledWith("/api/v1/me/capabilities");
  });

  it("keeps the role defaults when the list cannot be fetched", async () => {
    auth.role = "finance_approver";
    get.mockRejectedValue(new Error("offline"));
    const { result } = renderHook(() => useCapabilities());
    await Promise.resolve();
    expect(result.current.ready).toBe(false);
    expect(result.current.can("invoice.issue")).toBe(false);
    expect(result.current.can("finance_approval.decide")).toBe(true);
  });
});

describe("legacy tax visibility", () => {
  it("is shown until the server says every entity is governed", async () => {
    get.mockResolvedValue({ role: "billing_admin", capabilities: {}, uses_legacy_tax: false });
    const { result } = renderHook(() => useCapabilities());
    expect(result.current.usesLegacyTax).toBe(true);
    await waitFor(() => expect(result.current.ready).toBe(true));
    expect(result.current.usesLegacyTax).toBe(false);
  });
});
