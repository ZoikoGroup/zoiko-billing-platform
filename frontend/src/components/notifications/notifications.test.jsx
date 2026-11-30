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
    m.markAllRead.mockResolvedValue({ updated: 1 });
    const onChange = vi.fn();
    render(<MemoryRouter><InAppNotificationFeed onChange={onChange} /></MemoryRouter>);
    expect(await screen.findByText("Invoice INV-2026-00016 issued")).toBeInTheDocument();
    expect(screen.getByText("1 new")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /mark all read/i }));
    await waitFor(() => expect(m.markAllRead).toHaveBeenCalled());
    expect(onChange).toHaveBeenCalled();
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
