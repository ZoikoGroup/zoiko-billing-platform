import { renderHook, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const { getAttentionCounts, getBillingKillSwitch } = vi.hoisted(() => ({
  getAttentionCounts: vi.fn(),
  getBillingKillSwitch: vi.fn(),
}));
vi.mock("../service/commandCenterService", () => ({ getAttentionCounts }));
vi.mock("../service/commercialService", () => ({ getBillingKillSwitch }));
vi.mock("../context/CommandCenterContext", () => ({
  useCommandCenter: () => ({ triageSummary: { incidents: { counts: { total_open: 13 } } } }),
}));
vi.mock("../context/AuthContext", () => ({ useAuth: () => ({ user: { id: 7 } }) }));
vi.mock("./usePolling", () => ({ default: () => {} }));

import useCockpitStatus from "./useCockpitStatus";

const KEY = "zb.triage.lastSeenAt.7";

beforeEach(() => {
  window.localStorage.clear();
  getBillingKillSwitch.mockResolvedValue({ enabled: true });
  getAttentionCounts.mockResolvedValue({ total_open: 13, new_since: 0 });
});
afterEach(() => vi.clearAllMocks());

describe("useCockpitStatus triage badge", () => {
  it("shows every open incident before Triage was ever opened", () => {
    const { result } = renderHook(() => useCockpitStatus(true, "/super-admin/dashboard"));
    expect(result.current.openIncidents).toBe(13);
    expect(getAttentionCounts).not.toHaveBeenCalled();
  });

  it("clears on the Triage page and remembers the visit", () => {
    const { result } = renderHook(() => useCockpitStatus(true, "/super-admin/triage"));
    expect(result.current.openIncidents).toBe(0);
    expect(window.localStorage.getItem(KEY)).toBeTruthy();
  });

  it("after a visit, counts only incidents new since then", async () => {
    window.localStorage.setItem(KEY, "2026-12-14T10:00:00.000Z");
    getAttentionCounts.mockResolvedValue({ total_open: 15, new_since: 2 });
    const { result } = renderHook(() => useCockpitStatus(true, "/super-admin/dashboard"));
    await waitFor(() => expect(result.current.openIncidents).toBe(2));
    expect(getAttentionCounts).toHaveBeenCalledWith("2026-12-14T10:00:00.000Z");
    expect(result.current.totalOpenIncidents).toBe(13);
  });

  it("stays clear after leaving Triage when nothing new arrived", async () => {
    const { result, rerender } = renderHook(({ path }) => useCockpitStatus(true, path), {
      initialProps: { path: "/super-admin/triage" },
    });
    rerender({ path: "/super-admin/dashboard" });
    await waitFor(() => expect(getAttentionCounts).toHaveBeenCalled());
    expect(result.current.openIncidents).toBe(0);
  });
});
