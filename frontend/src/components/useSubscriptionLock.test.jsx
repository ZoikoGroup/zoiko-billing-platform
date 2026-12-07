import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { render, screen, waitFor, cleanup } from "@testing-library/react";

const m = vi.hoisted(() => ({ get: vi.fn() }));
vi.mock("../service/platformSelfServiceApi", () => ({ getZoikoSubscriptionCached: (...a) => m.get(...a) }));

import useSubscriptionLock, { isLockedPayload } from "./useSubscriptionLock";

function Probe({ role }) {
  const { checking, locked } = useSubscriptionLock(role);
  return <p data-testid="probe">{checking ? "checking" : locked ? "locked" : "open"}</p>;
}

beforeEach(() => vi.clearAllMocks());
afterEach(() => cleanup());

describe("isLockedPayload — only a suspended workspace is closed", () => {
  it.each([
    [{ subscription: { status: "suspended" } }, true],
    // Recovery window: read / export access, banner + pay CTA, not a lockout.
    [{ subscription: { status: "trial_recovery" } }, false],
    [{ account: { id: 1, trial_eligible: false }, subscription: null }, false],
    [{ subscription: { status: "trialing" } }, false],
    [{ subscription: { status: "active" } }, false],
    [{ subscription: { status: "pending" } }, false],
    [{ account: { id: 1, trial_eligible: true }, subscription: null }, false],
    [null, false],
  ])("%j -> %s", (payload, expected) => {
    expect(isLockedPayload(payload)).toBe(expected);
  });
});

describe("useSubscriptionLock", () => {
  it("locks an org admin whose account is suspended", async () => {
    m.get.mockResolvedValue({ subscription: { status: "suspended" } });
    render(<Probe role="org_admin" />);
    expect(screen.getByTestId("probe")).toHaveTextContent("checking");
    await waitFor(() => expect(screen.getByTestId("probe")).toHaveTextContent("locked"));
  });

  it("never locks a super admin and never asks", async () => {
    render(<Probe role="super_admin" />);
    await waitFor(() => expect(screen.getByTestId("probe")).toHaveTextContent("open"));
    expect(m.get).not.toHaveBeenCalled();
  });

  it("a failed read never locks anyone out", async () => {
    m.get.mockRejectedValue(new Error("network"));
    render(<Probe role="billing_admin" />);
    await waitFor(() => expect(screen.getByTestId("probe")).toHaveTextContent("open"));
  });
});
