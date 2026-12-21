import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { render, screen, fireEvent, waitFor, cleanup, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";

// Billing-activity panel: functional date-range filters, KPIs and charts from
// the server's data, honest empty states, errors with retry, and a genuine
// activity feed whose rows navigate to the real record.

const m = vi.hoisted(() => ({ insights: vi.fn(), navigate: vi.fn() }));
vi.mock("../../service/orgAdminService", () => ({ getOrganizationDashboardInsights: (...a) => m.insights(...a) }));
vi.mock("react-router-dom", async (orig) => ({ ...(await orig()), useNavigate: () => m.navigate }));
vi.mock("recharts", async () => {
  const Chart = ({ children, data }) => <div data-testid="chart" data-points={Array.isArray(data) ? data.length : ""}>{children}</div>;
  const Pass = ({ children }) => <div>{children}</div>;
  return { ResponsiveContainer: Pass, AreaChart: Chart, Area: Pass, BarChart: Chart, Bar: Pass, LineChart: Chart, Line: Pass,
    PieChart: Pass, Pie: ({ data }) => <div data-testid="pie" data-slices={data.length} />, Cell: Pass, XAxis: Pass, YAxis: Pass,
    CartesianGrid: Pass, Tooltip: Pass, Legend: Pass };
});

import DashboardInsights from "./DashboardInsights";

const DATA = {
  range: { date_from: "2026-11-17", date_to: "2026-12-16", granularity: "day" }, currency: "INR",
  kpis: { billed: 125000, collected: 80000, invoices_issued: 7, outstanding: 45000, overdue_count: 2 },
  revenue_series: [{ key: "2026-12-01", period: "Dec 01", revenue: 1000, collected: 500 }, { key: "2026-12-02", period: "Dec 02", revenue: 0, collected: 0 }],
  payment_series: [{ key: "2026-12-01", period: "Dec 01", amount: 500, count: 2 }],
  invoice_status: [{ status: "paid", count: 4 }, { status: "overdue", count: 2 }],
  customer_growth: [{ key: "2026-12-01", period: "Dec 01", new_customers: 3, total_customers: 10 }],
  activity: [
    { id: 1, title: "Invoice INV-7 sent", actor: "Asha Rao", at: new Date().toISOString(), href: "/billing/invoices/9", entity_type: "Invoice", entity_id: 9, action: "send" },
    { id: 2, title: "Refund created", actor: null, at: new Date().toISOString(), href: null, entity_type: "Refund", entity_id: 3, action: "create" },
  ],
};
const EMPTY = { ...DATA, kpis: { billed: 0, collected: 0, invoices_issued: 0, outstanding: 0, overdue_count: 0 },
  revenue_series: [], payment_series: [], invoice_status: [], customer_growth: [], activity: [] };

beforeEach(() => { vi.clearAllMocks(); m.insights.mockResolvedValue(DATA); });
afterEach(() => cleanup());

const render_ = () => render(<MemoryRouter><DashboardInsights /></MemoryRouter>);

describe("DashboardInsights", () => {
  it("loads the last 30 days by default and shows the server's KPIs in the organization's currency", async () => {
    render_();
    await screen.findByText(/Billed in period/);
    expect(m.insights).toHaveBeenCalledTimes(1);
    const params = m.insights.mock.calls[0][0];
    expect(params.date_to >= params.date_from).toBe(true);
    const kpis = screen.getByTestId("insights-kpis");
    await waitFor(() => expect(within(kpis).getByText(/1,25,000|125,000/)).toBeInTheDocument());   // INR grouping per locale
    expect(within(kpis).getByText("7")).toBeInTheDocument();
    expect(within(kpis).getByText("2 overdue")).toBeInTheDocument();
  });

  it("renders every chart from the data (series length, slices)", async () => {
    render_();
    await waitFor(() => expect(screen.getAllByTestId("chart").length).toBe(3));
    const points = screen.getAllByTestId("chart").map((c) => c.dataset.points);
    expect(points).toEqual(["2", "1", "1"]);                 // revenue, payments, growth
    expect(screen.getByTestId("pie").dataset.slices).toBe("2");
  });

  it("re-queries with the new dates when a preset is chosen, and the range label follows", async () => {
    render_();
    await screen.findByText(/Billed in period/);
    fireEvent.change(screen.getByLabelText("Date range"), { target: { value: "last_7_days" } });
    await waitFor(() => expect(m.insights).toHaveBeenCalledTimes(2));
    const [first, second] = m.insights.mock.calls.map((c) => c[0]);
    expect(second.date_to).toBe(first.date_to);
    expect(new Date(second.date_to) - new Date(second.date_from)).toBe(6 * 86400000);
    expect(screen.getByTestId("insights-range")).toHaveTextContent(`${second.date_from} to ${second.date_to}`);
  });

  it("custom range: needs both dates in order, then applies", async () => {
    render_();
    await screen.findByText(/Billed in period/);
    fireEvent.change(screen.getByLabelText("Date range"), { target: { value: "custom" } });
    const apply = screen.getByRole("button", { name: "Apply" });
    expect(apply).toBeDisabled();
    fireEvent.change(screen.getByLabelText("Start date"), { target: { value: "2026-03-01" } });
    fireEvent.change(screen.getByLabelText("End date"), { target: { value: "2026-03-31" } });
    expect(apply).toBeEnabled();
    fireEvent.click(apply);
    await waitFor(() => expect(m.insights).toHaveBeenLastCalledWith({ date_from: "2026-03-01", date_to: "2026-03-31" }));
  });

  it("shows empty states, never sample data, when the period has nothing", async () => {
    m.insights.mockResolvedValue(EMPTY);
    render_();
    expect(await screen.findByText("No invoices or payments in this period.")).toBeInTheDocument();
    expect(screen.getByText("No payments received in this period.")).toBeInTheDocument();
    expect(screen.getByText("No invoices issued in this period.")).toBeInTheDocument();
    expect(screen.getByText("No new customers in this period.")).toBeInTheDocument();
    expect(screen.getByText(/No activity has been recorded yet/)).toBeInTheDocument();
    expect(screen.queryAllByTestId("chart")).toHaveLength(0);
  });

  it("shows an error with a working Retry", async () => {
    m.insights.mockRejectedValueOnce({ detail: "boom" });
    render_();
    expect(await screen.findByRole("alert")).toHaveTextContent("boom");
    fireEvent.click(screen.getAllByRole("button", { name: "Retry" })[0]);
    await waitFor(() => expect(m.insights).toHaveBeenCalledTimes(2));
    await waitFor(() => expect(screen.queryByRole("alert")).toBeNull());
    expect(screen.getAllByTestId("chart").length).toBe(3);                      // the data came back after Retry
  });

  it("lists real activity; a row with a record link navigates to it", async () => {
    render_();
    const feed = await screen.findByTestId("activity-feed");
    fireEvent.click(await within(feed).findByRole("button", { name: "Invoice INV-7 sent" }));
    expect(m.navigate).toHaveBeenCalledWith("/billing/invoices/9");
    expect(within(feed).getByText("Refund created")).toBeInTheDocument();      // no link: plain text
    expect(within(feed).getByText(/Asha Rao/)).toBeInTheDocument();
  });

  it("BUG-21: on phones the person and time sit below the title, which wraps", async () => {
    render_();
    const feed = await screen.findByTestId("activity-feed");
    const title = await within(feed).findByText("Refund created");
    expect(title.className).toMatch(/break-words/);
    expect(title.className).not.toMatch(/(^| )truncate/);          // only from sm up
    expect(title).toHaveAttribute("title", "Refund created");
    const meta = within(feed).getByText(/Asha Rao/);
    expect(meta.parentElement.className.split(" ")).not.toContain("flex");   // side by side only from sm up
    expect(meta.parentElement.className.split(" ")).toContain("sm:flex");
  });
});
