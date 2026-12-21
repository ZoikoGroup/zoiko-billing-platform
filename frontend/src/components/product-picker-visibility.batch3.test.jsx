import { describe, it, expect, vi, afterEach } from "vitest";
import { render, screen, fireEvent, waitFor, cleanup } from "@testing-library/react";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { dirname, join } from "node:path";

// Batch 3 / H: "Prev / Next / Clear Selection not visible" on invoice create.
// jsdom has no layout, so the geometry is asserted through the classes that
// produce it: the picker list is the one part that shrinks and scrolls, the
// selection footer below it never does, Clear Selection is a real button,
// and the shell reserves room under every page for the floating assistant
// launcher that covered the wizard's bottom-right Next button.

if (typeof HTMLElement !== "undefined") {
  HTMLElement.prototype.scrollIntoView = HTMLElement.prototype.scrollIntoView || function noop() {};
}

import { BulkProductPickerModal } from "./billing-shared";

const products = Array.from({ length: 20 }, (_, i) => ({
  id: `p${i}`, name: `Product ${i}`, sku: `SKU-${i}`, unit_price: 10, currency: "USD", product_type: "product", is_active: true,
}));

afterEach(() => cleanup());

function renderPicker() {
  const fetchProducts = vi.fn().mockResolvedValue({ items: products, total: 45, pages: 3 });
  render(<BulkProductPickerModal open onClose={() => {}} fetchProducts={fetchProducts} fetchCategories={() => Promise.resolve([])} onAddSelected={() => {}} />);
  return fetchProducts;
}

describe("H. Bulk product picker controls stay reachable", () => {
  it("is a labelled dialog with Prev/Next pagination", async () => {
    const fetchProducts = renderPicker();
    expect(screen.getByRole("dialog", { name: "Add Products / Services" })).toBeInTheDocument();
    await waitFor(() => expect(fetchProducts).toHaveBeenCalled());
    const next = await screen.findByRole("button", { name: /Next/ });
    expect(screen.getByRole("button", { name: /Prev/ })).toBeDisabled();
    expect(next).toBeEnabled();
    fireEvent.click(next);
    await waitFor(() => expect(fetchProducts.mock.calls.at(-1)[0].page).toBe(2));
  });

  it("BUG-45: only the list gives way, so selecting a product cannot push the footer out", async () => {
    renderPicker();
    const list = await screen.findByRole("listbox");
    expect(list.className).toContain("min-h-0 flex-1 overflow-y-auto");
    expect(list.parentElement.className).toContain("flex min-h-0");
    const subtitle = screen.getByText(/Search the catalog, check the items/);
    const before = subtitle.textContent;
    fireEvent.click(await screen.findByText("Product 0"));
    expect(await screen.findByText("1 selected")).toBeInTheDocument();
    expect(subtitle.textContent).toBe(before); // it used to grow onto a second line
  });

  it("Clear Selection is a visible bordered button in a footer that never shrinks", async () => {
    renderPicker();
    await screen.findByText("Product 0");
    const clear = screen.getByRole("button", { name: "Clear Selection" });
    expect(clear).toBeDisabled();
    expect(clear.className).toMatch(/\bborder\b/);
    expect(clear.parentElement.parentElement.className).toContain("shrink-0");
    fireEvent.click(screen.getByRole("button", { name: /Select All/ }));
    expect(clear).toBeEnabled();
    fireEvent.click(clear);
    expect(clear).toBeDisabled();
  });
});

describe("H. Assistant launcher never floats over page content", () => {
  it("launcher is wired into the TopBar and the page keeps its bottom padding", () => {
    const src = readFileSync(join(dirname(fileURLToPath(import.meta.url)), "BillingShell.jsx"), "utf8");
    // The launcher moved from a fixed bottom-right button (which covered page
    // controls) into the TopBar at every width.
    expect(src).toMatch(/onAssistantClick=\{\(\) => setAssistantOpen\(true\)\}/);
    expect(src).not.toMatch(/aria-label="Open AI Billing Assistant"/);
    // (overflow-x-clip where supported, so page sticky bars can pin to <main>.)
    expect(src).toMatch(/min-w-0 max-w-full overflow-x-hidden supports-\[overflow:clip\]:overflow-x-clip px-4 pt-6 pb-24/);
  });
});
