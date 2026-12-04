import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { render, screen, cleanup, act, fireEvent, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";

// Live bell store: one Server-Sent Events stream feeds the badge, the
// dropdown and toasts; read state stays in sync; drops fall back to REST.

const m = vi.hoisted(() => ({ list: vi.fn(), markRead: vi.fn(), markAllRead: vi.fn(), refresh: vi.fn() }));
vi.mock("./notificationsService", () => ({
  notificationsApi: { list: (...a) => m.list(...a), markRead: (...a) => m.markRead(...a), markAllRead: (...a) => m.markAllRead(...a) },
}));
vi.mock("./sessionStorage", () => ({ getAccessToken: () => "tok" }));
vi.mock("./api", () => ({ tryRefreshToken: (...a) => m.refresh(...a) }));

import { useLiveNotifications, __resetLiveNotificationsForTests } from "./notificationsLive";
import NotificationBell from "../components/notifications/NotificationBell";

const enc = new TextEncoder();
const frame = (event, data) => enc.encode(`event: ${event}\ndata: ${JSON.stringify(data)}\n\n`);

// A controllable SSE response body.
function sseResponse() {
  let ctrl;
  const body = new ReadableStream({ start(c) { ctrl = c; } });
  return { res: { ok: true, status: 200, body }, push: (event, data) => ctrl.enqueue(frame(event, data)), close: () => ctrl.close() };
}

const item = (id, over = {}) => ({ id, kind: "invoice_issued", title: `Invoice ${id} issued`, body: null, link: `/billing/invoices/${id}`, read: false, created_at: new Date().toISOString(), ...over });

function Probe() {
  const s = useLiveNotifications(true);
  return <div data-testid="probe">{`${s.status}|${s.unreadCount}|${s.items.map((i) => i.id).join(",")}`}</div>;
}

let streams;
beforeEach(() => {
  vi.clearAllMocks();
  streams = [];
  global.fetch = vi.fn((url) => {
    const s = sseResponse();
    s.url = url;
    streams.push(s);
    return Promise.resolve(s.res);
  });
  m.list.mockResolvedValue({ items: [], unread_count: 0 });
  m.markRead.mockResolvedValue({ updated: 1 });
  m.markAllRead.mockResolvedValue({ updated: 1 });
});
afterEach(() => { cleanup(); __resetLiveNotificationsForTests(); });

describe("live notifications store", () => {
  it("opens one authenticated stream, applies the snapshot and pushed updates", async () => {
    render(<><Probe /><Probe /></>);
    await waitFor(() => expect(streams.length).toBe(1));
    const [args] = global.fetch.mock.calls;
    expect(args[0]).toContain("/api/notifications/stream");
    expect(args[1].headers.Authorization).toBe("Bearer tok");

    await act(async () => { streams[0].push("snapshot", { unread_count: 1, latest_id: 4, items: [item(4)] }); });
    await waitFor(() => expect(screen.getAllByTestId("probe")[0]).toHaveTextContent("live|1|4"));

    await act(async () => { streams[0].push("update", { unread_count: 2, latest_id: 5, items: [item(5)] }); });
    await waitFor(() => expect(screen.getAllByTestId("probe")[0]).toHaveTextContent("live|2|5,4"));
  });

  it("reconnects with after_id when the server ends the stream on purpose", async () => {
    render(<Probe />);
    await waitFor(() => expect(streams.length).toBe(1));
    await act(async () => {
      streams[0].push("snapshot", { unread_count: 0, latest_id: 9, items: [] });
      streams[0].push("reconnect", { after_id: 9 });
      streams[0].close();
    });
    await waitFor(() => expect(streams.length).toBe(2));
    expect(streams[1].url).toContain("after_id=9");
  });

  it("falls back to REST while the stream is failing", async () => {
    global.fetch = vi.fn(() => Promise.resolve({ ok: false, status: 502, body: null }));
    m.list.mockResolvedValue({ items: [item(3)], unread_count: 1 });
    render(<Probe />);
    await waitFor(() => expect(screen.getByTestId("probe")).toHaveTextContent("reconnecting|1|3"));
  });

  it("refreshes the token once on 401 and retries", async () => {
    const s = sseResponse();
    global.fetch = vi.fn()
      .mockResolvedValueOnce({ ok: false, status: 401, body: null })
      .mockResolvedValueOnce(s.res);
    m.refresh.mockResolvedValue({ ok: true });
    render(<Probe />);
    await waitFor(() => expect(global.fetch).toHaveBeenCalledTimes(2));
    expect(m.refresh).toHaveBeenCalledTimes(1);
    await act(async () => { s.push("snapshot", { unread_count: 0, latest_id: 0, items: [] }); });
    await waitFor(() => expect(screen.getByTestId("probe")).toHaveTextContent("live|0|"));
  });
});

describe("NotificationBell", () => {
  it("toasts a newly arrived notification (not the initial ones) and marks read on open", async () => {
    render(<MemoryRouter><NotificationBell feedHref="/organization-admin/notifications" /></MemoryRouter>);
    await waitFor(() => expect(streams.length).toBe(1));
    await act(async () => { streams[0].push("snapshot", { unread_count: 1, latest_id: 1, items: [item(1)] }); });
    await waitFor(() => expect(screen.getByRole("button", { name: "Notifications (1 unread)" })).toBeInTheDocument());
    expect(screen.queryByTestId("toast-1")).not.toBeInTheDocument();

    await act(async () => {
      streams[0].push("update", { unread_count: 2, latest_id: 2, items: [item(2, { title: "Payment PAY-2 received", kind: "payment_received" })] });
    });
    const toast = await screen.findByTestId("toast-2");
    expect(toast).toHaveTextContent("Payment PAY-2 received");

    fireEvent.click(screen.getByRole("button", { name: "Notifications (2 unread)" }));
    fireEvent.click(screen.getByTestId("bell-item-1"));
    expect(m.markRead).toHaveBeenCalledWith(1);
    await waitFor(() => expect(screen.getByRole("button", { name: "Notifications (1 unread)" })).toBeInTheDocument());
  });

  it("marks all read optimistically", async () => {
    render(<MemoryRouter><NotificationBell feedHref="/x" /></MemoryRouter>);
    await waitFor(() => expect(streams.length).toBe(1));
    await act(async () => { streams[0].push("snapshot", { unread_count: 2, latest_id: 2, items: [item(2), item(1)] }); });
    fireEvent.click(await screen.findByRole("button", { name: "Notifications (2 unread)" }));
    fireEvent.click(screen.getByRole("button", { name: /mark all read/i }));
    expect(m.markAllRead).toHaveBeenCalled();
    expect(screen.getByRole("button", { name: "Notifications" })).toBeInTheDocument();
  });
});
