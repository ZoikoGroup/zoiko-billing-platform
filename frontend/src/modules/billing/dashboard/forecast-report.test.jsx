import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { render, screen, cleanup, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";

// Forecast: projections come only from real history (billed / collected
// series and the subscription service's month-end MRR) -- no invented MRR,
// no projection from too little data.

const m = vi.hoisted(() => ({ revenue: vi.fn(), reporting: vi.fn() }));
vi.mock("../../../service/billingService", () => ({
  dashboardApi: { getMonthlyRevenue: (...a) => m.revenue(...a) },
  subscriptionApi: { getReporting: (...a) => m.reporting(...a) },
}));
vi.mock("../utils/CurrencyContext", () => ({ getOrgBaseCurrency: () => "", useCurrency: () => ({ baseCurrency: "USD" }) }));
vi.mock("recharts", async (orig) => {
  const actual = await orig();
  return { ...actual, ResponsiveContainer: ({ children }) => <div style={{ width: 800, height: 300 }}>{children}</div> };
});

import ForecastReport, { buildForecast, linearFit } from "./forecast-report";

const series = (values) => values.map((v, i) => ({ key: `2026-${String(i + 1).padStart(2, "0")}`, period: `M${i + 1}`, revenue: v, collected: v / 2 }));

beforeEach(() => { vi.clearAllMocks(); });
afterEach(() => cleanup());

describe("buildForecast", () => {
  it("fits a straight line and projects six months after the last actual month", () => {
    const f = buildForecast(series([100, 200, 300, 400]), []);
    expect(f.enough).toBe(true);
    expect(f.projection).toHaveLength(6);
    expect(f.projection[0].key).toBe("2026-05");
    expect(f.projection[0].billed).toBeCloseTo(500);
    expect(f.fit).toBeCloseTo(1);
  });

  it("ignores leading empty months and refuses to project from fewer than three", () => {
    const f = buildForecast(series([0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 50, 80]), []);
    expect(f.active).toHaveLength(2);
    expect(f.enough).toBe(false);
    expect(f.projection).toEqual([]);
  });

  it("uses the real MRR series and never derives MRR from invoices", () => {
    const f = buildForecast(series([100, 100, 100]), [{ month: "2026-02", mrr: 40 }, { month: "2026-03", mrr: 60 }]);
    expect(f.history.map((h) => h.mrr)).toEqual([null, 40, 60]);
    expect(f.projection[0].mrr).toBeNull();          // only two MRR points: no MRR projection
  });

  it("linearFit handles flat and tiny inputs", () => {
    expect(linearFit([])).toEqual({ slope: 0, intercept: 0, r2: 0 });
    expect(linearFit([{ x: 0, y: 5 }, { x: 1, y: 5 }]).slope).toBe(0);
  });
});

describe("Forecast page", () => {
  it("shows real MRR and explains that there is not enough history instead of inventing a projection", async () => {
    m.revenue.mockResolvedValue(series([0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 120, 150]));
    m.reporting.mockResolvedValue({ mrr: 900, reporting_currency: "USD", mrr_trend: [] });
    render(<MemoryRouter><ForecastReport /></MemoryRouter>);
    expect(await screen.findByText(/A projection appears after 3 months/)).toBeInTheDocument();
    expect(screen.getByText("Needs 3 months of billing history")).toBeInTheDocument();
    expect(within(screen.getByRole("table")).queryByText("Forecast")).toBeNull();   // no forecast rows
  });

  it("an empty account gets a clear empty state", async () => {
    m.revenue.mockResolvedValue(series(new Array(12).fill(0)));
    m.reporting.mockResolvedValue(null);
    render(<MemoryRouter><ForecastReport /></MemoryRouter>);
    expect(await screen.findByText("No billing history yet")).toBeInTheDocument();
  });

  it("a failed history request shows a retryable error", async () => {
    m.revenue.mockRejectedValue(new Error("Service unavailable"));
    m.reporting.mockResolvedValue(null);
    render(<MemoryRouter><ForecastReport /></MemoryRouter>);
    expect(await screen.findByText("Service unavailable")).toBeInTheDocument();
  });

  it("BUG-13: every column of the month-by-month table has a visible header, including Type", async () => {
    m.revenue.mockResolvedValue(series([0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 120, 150]));
    m.reporting.mockResolvedValue({ mrr: 900, reporting_currency: "USD", mrr_trend: [] });
    render(<MemoryRouter><ForecastReport /></MemoryRouter>);
    await screen.findByText(/A projection appears after 3 months/);
    const headers = within(screen.getByRole("table")).getAllByRole("columnheader").map((th) => th.textContent.trim());
    expect(headers).toEqual(["Month", "Billed", "Collected", "MRR", "Type"]);
    within(screen.getByRole("table")).getAllByRole("columnheader").forEach((th) => expect(th.querySelector(".sr-only")).toBeNull());
  });
});
