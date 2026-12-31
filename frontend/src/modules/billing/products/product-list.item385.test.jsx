// Item 385: the list shows every status, a card filters it, its count matches, an import shows straight away, and "Select all" can take every page.
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";

const m = vi.hoisted(() => ({ list: vi.fn(), summary: vi.fn(), bulkStatus: vi.fn(), rows: [] }));
vi.mock("../../../service/billingService", () => ({
  productApi: { list: (...a) => m.list(...a), listCategories: vi.fn().mockResolvedValue([]), getCatalogSummary: (...a) => m.summary(...a),
                bulkStatus: (...a) => m.bulkStatus(...a) },
}));
vi.mock("./import-wizard", () => ({ default: ({ onImported }) => (
  <button onClick={() => { m.rows = m.catalog; onImported({ imported: 25 }); }}>finish import</button>) }));
HTMLElement.prototype.scrollTo = HTMLElement.prototype.scrollTo || function noop() {};

import ProductListPage from "./product-list";

const inactive = (n) => Array.from({ length: n }, (_, i) => ({ id: i + 1, name: `Plan ${String(i + 1).padStart(2, "0")}`, code: `P${i + 1}`,
  status: "inactive", is_active: false, product_type: "service", default_price: 10, currency: "GBP" }));
const last = () => m.list.mock.calls.at(-1)[0];

beforeEach(() => {
  m.catalog = inactive(25);
  m.rows = m.catalog;
  // like the server: no status means active only
  m.list.mockImplementation(async ({ page, per_page, status }) => {
    const rows = m.rows.filter((r) => (status === "not_archived" || status === "all" ? true : r.status === (status || "active")));
    return { items: rows.slice((page - 1) * per_page, page * per_page), total: rows.length };
  });
  m.summary.mockImplementation(async () => ({ products: { active: 0, inactive: m.rows.length, archived: 0, goods_active: 0 }, meters: {}, plans: {} }));
  m.bulkStatus.mockImplementation(async (ids) => ({ updated: ids, failed: [] }));
});
afterEach(() => { cleanup(); vi.clearAllMocks(); });
const open = () => render(<MemoryRouter><ProductListPage /></MemoryRouter>);

describe("item 385: the product list", () => {
  it("shows inactive products by default, with a count that matches the Catalog card", async () => {
    open();
    expect((await screen.findAllByText("Plan 01")).length).toBeGreaterThan(0);
    expect(last().status).toBe("not_archived");
    expect(screen.getByText("25 catalog items")).toBeInTheDocument();
    expect(await screen.findByRole("button", { name: "Show all products" })).toHaveTextContent("25");
  });

  it("filters the list when a card is clicked", async () => {
    open();
    fireEvent.click(await screen.findByRole("button", { name: "Show active products" }));
    await waitFor(() => expect(last().status).toBe("active"));
    expect(await screen.findByText("0 catalog items")).toBeInTheDocument();
    expect(screen.getAllByText("No products match your filters").length).toBeGreaterThan(0);
    fireEvent.click(screen.getByRole("button", { name: "Show inactive products" }));
    expect(await screen.findByText("25 catalog items")).toBeInTheDocument();
  });

  it("shows imported inactive products and their count straight away", async () => {
    m.rows = [];
    open();
    fireEvent.click((await screen.findAllByRole("button", { name: /import catalog/i }))[0]);
    fireEvent.click(await screen.findByText("finish import"));
    expect((await screen.findAllByText("Plan 01")).length).toBeGreaterThan(0);
    await waitFor(() => expect(screen.getByRole("button", { name: "Show all products" })).toHaveTextContent("25"));
  });

  it("offers every page after this page is ticked, and the action goes to all 25", async () => {
    open();
    fireEvent.click(await screen.findByRole("checkbox", { name: "Select all products on this page" }));
    expect(screen.getByText("10 selected")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Select all 25 products" }));
    expect(await screen.findByText("All 25 selected")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Activate" }));
    await waitFor(() => expect(m.bulkStatus).toHaveBeenCalledTimes(1));
    expect(m.bulkStatus.mock.calls[0][0]).toHaveLength(25);
    expect(m.bulkStatus.mock.calls[0][1]).toBe("active");
  });

  it("clears the selection", async () => {
    open();
    fireEvent.click(await screen.findByRole("checkbox", { name: "Select all products on this page" }));
    fireEvent.click(screen.getByRole("button", { name: "Clear selection" }));
    expect(screen.queryByText("10 selected")).toBeNull();
  });
});
