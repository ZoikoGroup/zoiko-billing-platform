import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";

const svc = vi.hoisted(() => ({
  listAttentionItems: vi.fn(),
  acknowledgeAttentionItem: vi.fn(),
  assignAttentionItem: vi.fn(),
  transitionAttentionItem: vi.fn(),
  suppressAttentionItem: vi.fn(),
  getInvoiceFinalizationBreaker: vi.fn(),
  setInvoiceFinalizationBreaker: vi.fn(),
}));
vi.mock("../../service/commandCenterService", () => svc);
vi.mock("../../context/CommandCenterContext", () => ({
  useCommandCenter: () => ({ activeGrant: null, attentionCounts: { total_open: 2, sla_breaches: 1 }, refresh: vi.fn() }),
}));
vi.mock("../../context/AuthContext", () => ({ useAuth: () => ({ user: { id: 7 } }) }));

import GovernancePage, { sourceLabel } from "./GovernancePage";

const HOUR = 3600000;
const iso = (offsetMs) => new Date(Date.now() + offsetMs).toISOString();
const item = (overrides) => ({
  id: 1,
  source: "job_failure",
  source_key: "job:webhook_inbox_job",
  title: "Stripe webhook job failing",
  description: "column stripe_events.next_attempt_at does not exist",
  severity: "p1",
  status: "open",
  organization_id: null,
  owner_user_id: null,
  occurrence_count: 1,
  correlation_id: "c",
  opened_at: iso(-3 * HOUR),
  last_seen_at: iso(-HOUR),
  sla_ack_deadline: iso(-HOUR),
  sla_mitigate_deadline: iso(5 * HOUR),
  ...overrides,
});

const renderPage = () => render(<MemoryRouter><GovernancePage embedded /></MemoryRouter>);

beforeEach(() => {
  vi.clearAllMocks();
  svc.getInvoiceFinalizationBreaker.mockResolvedValue({ enabled: true, reason: null });
  svc.listAttentionItems.mockResolvedValue({
    items: [
      item({ id: 1 }),
      item({
        id: 2, source: "registration", source_key: "registration:no_subscription:40", title: "New organization registered without a subscription",
        severity: "p3", status: "assigned", owner_user_id: 99, organization_id: 40, occurrence_count: 3,
      }),
    ],
  });
});

describe("Data Governance page in plain language", () => {
  it("explains what the page is for and how alerts work", async () => {
    renderPage();
    expect(screen.getByText("What this page is for")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /how alerts work/i }));
    expect(screen.getByText("An alert's journey")).toBeInTheDocument();
    expect(screen.getByText("Customers are affected now. Respond immediately.")).toBeInTheDocument();
    await screen.findByText("Stripe webhook job failing");
  });

  it("shows urgency, status, source, owner and deadline in words instead of codes", async () => {
    renderPage();
    const first = (await screen.findByText("Stripe webhook job failing")).closest("li");
    expect(within(first).getByText("High")).toBeInTheDocument();
    expect(within(first).getByText("New")).toBeInTheDocument();
    expect(within(first).getByText("From: Background job")).toBeInTheDocument();
    expect(within(first).getByText("No owner yet")).toBeInTheDocument();
    expect(within(first).getByText("Respond deadline passed")).toBeInTheDocument();
    expect(within(first).getByText(/next_attempt_at does not exist/)).toBeInTheDocument();

    const second = screen.getByText("New organization registered without a subscription").closest("li");
    expect(within(second).getByText("Low")).toBeInTheDocument();
    expect(within(second).getByText("Owned")).toBeInTheDocument();
    expect(within(second).getByText("Owned by another admin")).toBeInTheDocument();
    expect(within(second).getByText("Happened 3 times")).toBeInTheDocument();
    expect(within(second).getByRole("link", { name: /view organization/i })).toHaveAttribute("href", "/super-admin/organizations/40");
    expect(screen.queryByText(/user #99/)).not.toBeInTheDocument();
  });

  it("lists the most urgent alert first and summarizes the queue", async () => {
    renderPage();
    await screen.findByText("Stripe webhook job failing");
    const titles = screen.getAllByRole("listitem").map((li) => li.textContent);
    expect(titles.findIndex((t) => t.includes("Stripe webhook"))).toBeLessThan(titles.findIndex((t) => t.includes("without a subscription")));
    expect(screen.getByText("Critical or high")).toBeInTheDocument();
    expect(screen.getByText("Past their deadline")).toBeInTheDocument();
  });

  it("describes the emergency stop and offers suggested resolutions", async () => {
    svc.listAttentionItems.mockResolvedValue({ items: [item({ id: 5, status: "mitigating" })] });
    renderPage();
    expect(await screen.findByText("Invoicing is running normally")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /pause invoicing/i })).toBeInTheDocument();

    fireEvent.click(await screen.findByRole("button", { name: /^resolve$/i }));
    const dialog = await screen.findByRole("dialog");
    fireEvent.click(within(dialog).getByRole("button", { name: "False alarm" }));
    expect(within(dialog).getByLabelText(/how was it resolved/i)).toHaveValue("False alarm");
    svc.transitionAttentionItem.mockResolvedValue({});
    fireEvent.click(within(dialog).getByRole("button", { name: /^resolve$/i }));
    await waitFor(() => expect(svc.transitionAttentionItem).toHaveBeenCalledWith(5, "resolved", "False alarm"));
  });

  it("names unknown sources readably", () => {
    expect(sourceLabel("stripe_dispute_lost")).toBe("Stripe dispute");
    expect(sourceLabel("some_new_source")).toBe("Some new source");
  });
});
