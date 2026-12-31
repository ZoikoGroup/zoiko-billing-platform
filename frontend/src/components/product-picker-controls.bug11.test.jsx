import { describe, it, expect, vi, afterEach } from "vitest";
import { render, screen, fireEvent, waitFor, cleanup } from "@testing-library/react";

// BUG-11.4 / 11.13: the controls of the invoice product picker stay visible. Items 359-361 replaced Prev/Next with one
// growing list and "Show more"; a page that comes back empty or fails never takes the products away.

if (typeof HTMLElement !== "undefined") {
  HTMLElement.prototype.scrollIntoView = HTMLElement.prototype.scrollIntoView || function noop() {};
}

import { BulkProductPickerModal } from "./billing-shared";

const products = Array.from({ length: 20 }, (_, i) => ({
  id: `p${i}`, name: `Product ${i}`, sku: `SKU-${i}`, unit_price: 10, currency: "USD", product_type: "product", is_active: true,
}));

afterEach(() => cleanup());

const renderPicker = (fetchProducts) =>
  render(<BulkProductPickerModal open onClose={() => {}} fetchProducts={fetchProducts} fetchCategories={() => Promise.resolve([])} onAddSelected={() => {}} />);

describe("BUG-11 product picker controls", () => {
  it("disabled Clear Selection is muted but readable, not faded to opacity-40", async () => {
    renderPicker(vi.fn().mockResolvedValue({ items: products, total: 45, pages: 3 }));
    await screen.findByText("Product 0");
    const clear = screen.getByRole("button", { name: "Clear Selection" });
    expect(clear).toBeDisabled();
    expect(clear.className).not.toContain("opacity-40");
    // slate-600 on slate-100: ~6.9:1, above the 4.5:1 normal-text guideline
    // (slate-500 measured 4.35:1 in the Phase 6 browser check).
    expect(clear.className).toContain("disabled:text-slate-600");
    expect(clear.className).not.toContain("disabled:text-slate-500");
    expect(clear.className).toContain("disabled:cursor-not-allowed");
  });

  it("Show more adds the next page under the first, and goes away at the end", async () => {
    const next = Array.from({ length: 5 }, (_, i) => ({ ...products[0], id: `q${i}`, name: `Later ${i}` }));
    const fetchProducts = vi.fn(({ page }) => Promise.resolve({ items: page === 1 ? products : next, total: 25 }));
    renderPicker(fetchProducts);
    await screen.findByText("Product 0");
    expect(screen.getByText("Showing 20 of 25")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Show more" }));
    expect(await screen.findByText("Later 4")).toBeInTheDocument();
    expect(fetchProducts.mock.calls.at(-1)[0].page).toBe(2);
    expect(screen.getByText("Product 0")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Show more" })).toBeNull();
    expect(screen.getByRole("checkbox", { name: /Later 0/ })).toHaveFocus();
  });

  it("a page that comes back empty or fails keeps the products", async () => {
    const fetchProducts = vi.fn().mockResolvedValueOnce({ items: products, total: 45 }).mockRejectedValueOnce(new Error("down")).mockResolvedValue({ items: [], total: 45 });
    renderPicker(fetchProducts);
    await screen.findByText("Product 0");
    fireEvent.click(screen.getByRole("button", { name: "Show more" }));
    expect(await screen.findByText(/More products could not be loaded/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Show more" }));
    await waitFor(() => expect(screen.queryByRole("button", { name: "Show more" })).toBeNull());
    expect(screen.getByText("Product 0")).toBeInTheDocument();
  });

  it("an empty search says so", async () => {
    renderPicker(vi.fn().mockResolvedValue({ items: [], total: 0 }));
    expect(await screen.findByText(/No products found/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Show more" })).toBeNull();
  });
});
