import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { render, screen, cleanup, fireEvent, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";

const m = vi.hoisted(() => ({ list: vi.fn(), markRead: vi.fn(), markAllRead: vi.fn(), status: vi.fn() }));
vi.mock("../../service/notificationsService", () => ({
  notificationsApi: {
    list: (...a) => m.list(...a), markRead: (...a) => m.markRead(...a),
    markAllRead: (...a) => m.markAllRead(...a), emailDeliveryStatus: (...a) => m.status(...a),
  },
}));

const live = vi.hoisted(() => ({ markRead: vi.fn(() => Promise.resolve()), markAllRead: vi.fn(() => Promise.resolve()) }));
vi.mock("../../service/notificationsLive", () => ({
  useLiveNotifications: () => ({ unreadCount: 0, items: [], latestId: null, ready: false, status: "live",
    markRead: live.markRead, markAllRead: live.markAllRead }),
}));

import InAppNotificationFeed from "./InAppNotificationFeed";
import EmailDeliveryStatusCard from "./EmailDeliveryStatusCard";

beforeEach(() => vi.clearAllMocks());
afterEach(() => cleanup());

describe("InAppNotificationFeed", () => {
  it("lists bell notifications with the unread count and marks all read", async () => {
    m.list.mockResolvedValue({
      unread_count: 1,
      items: [{ id: 7, kind: "invoice_issued", title: "Invoice INV-2026-00016 issued", body: "INR 2,400.00 billed to TCS.", link: "/billing/invoices/16", read: false, created_at: new Date().toISOString() }],
    });
    const onChange = vi.fn();
    render(<MemoryRouter><InAppNotificationFeed onChange={onChange} /></MemoryRouter>);
    expect(await screen.findByText("Invoice INV-2026-00016 issued")).toBeInTheDocument();
    expect(screen.getByText("1 new")).toBeInTheDocument();
    expect(screen.getByText("Today")).toBeInTheDocument();
    // The server's answer once everything is read.
    m.list.mockResolvedValue({ unread_count: 0, items: [{ id: 7, kind: "invoice_issued", title: "Invoice INV-2026-00016 issued", read: true, created_at: new Date().toISOString() }] });
    fireEvent.click(screen.getByRole("button", { name: /mark all read/i }));
    await waitFor(() => expect(live.markAllRead).toHaveBeenCalled());
    expect(onChange).toHaveBeenCalled();
    expect(screen.queryByText("1 new")).not.toBeInTheDocument();
  });

  it("marks a single notification read and filters to unread on the server", async () => {
    m.list.mockResolvedValue({
      unread_count: 1, has_more: false,
      items: [{ id: 8, kind: "payment_received", title: "Payment PAY-8 received", read: false, created_at: new Date().toISOString() }],
    });
    render(<MemoryRouter><InAppNotificationFeed /></MemoryRouter>);
    fireEvent.click(await screen.findByRole("button", { name: 'Mark "Payment PAY-8 received" read' }));
    await waitFor(() => expect(live.markRead).toHaveBeenCalledWith(8));
    fireEvent.click(screen.getByRole("tab", { name: "Unread" }));
    await waitFor(() => expect(m.list).toHaveBeenLastCalledWith(expect.objectContaining({ unread_only: true })));
  });

  it("pages older notifications with Load more", async () => {
    const at = new Date().toISOString();
    m.list
      .mockResolvedValueOnce({ unread_count: 0, has_more: true, next_before_id: 30,
        items: [{ id: 30, kind: "invoice_paid", title: "Newest", read: true, created_at: at }] })
      .mockResolvedValueOnce({ unread_count: 0, has_more: false, next_before_id: null,
        items: [{ id: 12, kind: "invoice_paid", title: "Older", read: true, created_at: at }] });
    render(<MemoryRouter><InAppNotificationFeed /></MemoryRouter>);
    fireEvent.click(await screen.findByRole("button", { name: /load more/i }));
    expect(await screen.findByText("Older")).toBeInTheDocument();
    expect(m.list).toHaveBeenLastCalledWith(expect.objectContaining({ before_id: 30 }));
    expect(screen.queryByRole("button", { name: /load more/i })).not.toBeInTheDocument();
  });

  it("explains the empty state", async () => {
    m.list.mockResolvedValue({ unread_count: 0, items: [] });
    render(<MemoryRouter><InAppNotificationFeed /></MemoryRouter>);
    expect(await screen.findByText(/no notifications yet/i)).toBeInTheDocument();
  });
});

describe("EmailDeliveryStatusCard", () => {
  it("flags blank SMTP and the last failure", async () => {
    m.status.mockResolvedValue({
      smtp_configured: false,
      last_attempt: { status: "FAILED", at: "2026-11-30T10:00:00", reason: "Connection refused" },
    });
    render(<EmailDeliveryStatusCard />);
    expect(await screen.findByText("Not configured")).toBeInTheDocument();
    expect(screen.getByText(/Connection refused/)).toBeInTheDocument();
    expect(screen.getByRole("note")).toHaveTextContent(/can't be emailed until SMTP is configured/i);
  });

  it("shows a healthy state", async () => {
    m.status.mockResolvedValue({ smtp_configured: true, last_attempt: { status: "SENT", at: "2026-11-30T10:00:00" } });
    render(<EmailDeliveryStatusCard />);
    expect(await screen.findByText("Configured")).toBeInTheDocument();
    expect(screen.getByText(/Delivered/)).toBeInTheDocument();
  });
});
