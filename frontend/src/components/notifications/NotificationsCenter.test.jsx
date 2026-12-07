import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { render, screen, cleanup, fireEvent, waitFor, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";

// Notifications page: summary tiles + "Needs attention" from ONE request,
// and the feed merges live arrivals without refetching.

const m = vi.hoisted(() => ({
  list: vi.fn(), attention: vi.fn(), status: vi.fn(), navigate: vi.fn(),
  live: { unreadCount: 0, items: [], latestId: 0, ready: true, status: "live", markRead: vi.fn(), markAllRead: vi.fn() },
}));
vi.mock("../../service/notificationsService", () => ({
  notificationsApi: {
    list: (...a) => m.list(...a), attention: (...a) => m.attention(...a), emailDeliveryStatus: (...a) => m.status(...a),
  },
}));
vi.mock("../../service/notificationsLive", () => ({ useLiveNotifications: () => m.live }));
vi.mock("react-router-dom", async (orig) => ({ ...(await orig()), useNavigate: () => m.navigate }));

import NotificationsCenter from "./NotificationsCenter";

const ATTENTION = {
  base_currency: "USD",
  overdue: { count: 7, totals: [{ currency: "USD", amount: 700 }],
    items: [{ id: 3, invoice_number: "INV-3", customer_name: "Acme", currency: "USD", balance_due: 100, due_date: "2026-11-01", days_overdue: 32 }] },
  expiring_contracts: { count: 1, within_days: 30,
    items: [{ id: 9, contract_number: "CON-9", customer_name: "Beta", end_date: "2026-12-08", days_left: 5 }] },
  aging_alerts: [{ key: "61_90", bucket: "61-90 days", count: 2, total_amount: 250 }],
  aging_overdue_total: 700,
};

const at = () => new Date().toISOString();

beforeEach(() => {
  vi.clearAllMocks();
  m.live = { ...m.live, unreadCount: 0, items: [], latestId: 0, ready: true };
  m.attention.mockResolvedValue(ATTENTION);
  m.status.mockResolvedValue({ smtp_configured: true, last_attempt: null });
  m.list.mockResolvedValue({ unread_count: 0, items: [], has_more: false, unread_by_category: { invoices: 0, payments: 0, subscriptions: 0, other: 0 } });
});
afterEach(() => cleanup());

const show = () => render(<MemoryRouter><NotificationsCenter header={<h1>Notifications</h1>} /></MemoryRouter>);

describe("NotificationsCenter", () => {
  it("shows counts and top rows from the attention summary and links to records", async () => {
    show();
    const panel = await screen.findByTestId("attention-panel");
    expect(await within(panel).findByText("INV-3")).toBeInTheDocument();
    expect(within(panel).getByText(/Acme · 32 days overdue/)).toBeInTheDocument();
    expect(within(panel).getByText("CON-9")).toBeInTheDocument();
    expect(within(panel).getByText("2 invoices 61-90 days past due")).toBeInTheDocument();
    expect(m.attention).toHaveBeenCalledTimes(1);
    fireEvent.click(within(panel).getByText("INV-3"));
    expect(m.navigate).toHaveBeenCalledWith("/billing/invoices/3");
    expect(screen.getByText("Overdue invoices", { selector: "span" }).closest("button")).toHaveTextContent("7");
  });

  it("says all clear when nothing needs attention", async () => {
    m.attention.mockResolvedValue({ base_currency: "USD", overdue: { count: 0, totals: [], items: [] },
      expiring_contracts: { count: 0, within_days: 30, items: [] }, aging_alerts: [], aging_overdue_total: 0 });
    show();
    expect(await screen.findByText("All clear")).toBeInTheDocument();
  });

  it("shows per-category unread badges and merges a live arrival without refetching", async () => {
    m.list.mockResolvedValue({ unread_count: 1, has_more: false,
      unread_by_category: { invoices: 1, payments: 0, subscriptions: 0, other: 0 },
      items: [{ id: 1, kind: "invoice_issued", title: "Invoice 1 issued", read: false, created_at: at() }] });
    m.live = { ...m.live, unreadCount: 1, latestId: 1 };
    const view = show();
    await screen.findByText("Invoice 1 issued");
    expect(screen.getByRole("tab", { name: /Invoices/ })).toHaveTextContent("1");

    m.live = { ...m.live, unreadCount: 2, latestId: 2,
      items: [{ id: 2, kind: "payment_received", title: "Payment PAY-2 received", read: false, created_at: at() }] };
    view.rerender(<MemoryRouter><NotificationsCenter header={<h1>Notifications</h1>} /></MemoryRouter>);
    expect(await screen.findByText("Payment PAY-2 received")).toBeInTheDocument();
    await waitFor(() => expect(screen.getByRole("tab", { name: /Payments/ })).toHaveTextContent("1"));
    expect(m.list).toHaveBeenCalledTimes(1);
  });
});
