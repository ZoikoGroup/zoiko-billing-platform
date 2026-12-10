import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, waitFor, act } from "@testing-library/react";

// The Super Admin bell badge comes from the shell context, which fetches the
// unread platform-notification count on load and on every poll/refresh.

const notif = vi.hoisted(() => ({ getPlatformNotificationUnreadCount: vi.fn() }));
vi.mock("../service/superAdminNotificationsService", () => notif);
vi.mock("../service/commandCenterService", () => ({
  getAttentionCounts: vi.fn(() => Promise.resolve({ total_open: 0 })),
  getConfigurationInventory: vi.fn(() => Promise.resolve({})),
  getTriageSummary: vi.fn(() => Promise.resolve({})),
}));
vi.mock("../service/privilegedAccessService", () => ({
  getActivePrivilegedAccess: vi.fn(() => Promise.resolve(null)),
  getJobTelemetry: vi.fn(() => Promise.resolve(null)),
}));
vi.mock("../hooks/usePolling", () => ({ default: () => {} }));
const { useAuth } = vi.hoisted(() => ({ useAuth: vi.fn() }));
vi.mock("./AuthContext", () => ({ useAuth }));

import { CommandCenterProvider, useCommandCenter } from "./CommandCenterContext";

let ctx;
function Probe() {
  ctx = useCommandCenter();
  return <span data-testid="count">{String(ctx.notificationUnreadCount)}</span>;
}

const renderProvider = () => render(<CommandCenterProvider><Probe /></CommandCenterProvider>);

describe("CommandCenterContext notification unread count", () => {
  beforeEach(() => vi.clearAllMocks());

  it("loads the unread count for a super admin and refreshes it on demand", async () => {
    useAuth.mockReturnValue({ role: "super_admin", isAuthenticated: true, user: { id: 1, platform_role: "support_operator" } });
    notif.getPlatformNotificationUnreadCount.mockResolvedValue({ unread_count: 7 });
    renderProvider();
    await waitFor(() => expect(screen.getByTestId("count")).toHaveTextContent("7"));

    notif.getPlatformNotificationUnreadCount.mockResolvedValue({ unread_count: 9 });
    await act(() => ctx.refreshNotificationUnread());
    expect(screen.getByTestId("count")).toHaveTextContent("9");

    act(() => ctx.setNotificationUnreadCount(0));
    expect(screen.getByTestId("count")).toHaveTextContent("0");
  });

  it("leaves the count unknown when the request fails (no badge, no fake zero)", async () => {
    useAuth.mockReturnValue({ role: "super_admin", isAuthenticated: true, user: { id: 1, platform_role: "finance_readonly" } });
    notif.getPlatformNotificationUnreadCount.mockRejectedValue(Object.assign(new Error("Forbidden"), { status: 403 }));
    renderProvider();
    await waitFor(() => expect(notif.getPlatformNotificationUnreadCount).toHaveBeenCalled());
    expect(screen.getByTestId("count")).toHaveTextContent("null");
  });

  it("does not fetch for non-super-admin roles", () => {
    useAuth.mockReturnValue({ role: "org_admin", isAuthenticated: true, user: { id: 2 } });
    renderProvider();
    expect(notif.getPlatformNotificationUnreadCount).not.toHaveBeenCalled();
    expect(screen.getByTestId("count")).toHaveTextContent("null");
  });
});
