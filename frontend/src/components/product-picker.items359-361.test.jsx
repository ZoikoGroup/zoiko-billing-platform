// Items 359-361: search, selection and currency of the product picker shared by invoices, quotes and contracts.
import { useState } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { axe, toHaveNoViolations } from "jest-axe";
import { BulkProductPickerModal, ProductSelector } from "./billing-shared";

expect.extend(toHaveNoViolations);
const product = (id, name, over) => ({ id, name, code: `SKU-${id}`, default_price: "10.00", currency: "USD", product_type: "service", is_active: true, description: "", ...over });
const ALL = [product(1, "Site survey"), product(2, "Consulting"), product(3, "Laptop", { currency: "GBP", product_type: "good" })];
// What the server does with the question.
const server = (p) => {
  const items = ALL.filter((x) => (!p.currency || x.currency === p.currency) && (!p.search_term || `${x.name} ${x.code}`.toLowerCase().includes(p.search_term.toLowerCase())));
  return Promise.resolve({ items, total: items.length });
};

let fetchProducts, onAddSelected, onQuickAdd, redraw;
function Page(props) {
  const [picked, setPicked] = useState([]);
  const [, set] = useState(0);
  redraw = () => set((n) => n + 1);
  // Inline functions on purpose: every page passes them like this.
  return <ProductSelector multiSelect selectedProducts={picked} onSelectionChange={setPicked} invoiceCurrency="USD" fetchProducts={(p) => fetchProducts(p)}
    onAddSelected={onAddSelected} onQuickAdd={onQuickAdd} {...props} />;
}
const box = () => screen.getByRole("searchbox");
const type = (value) => fireEvent.change(box(), { target: { value } });
const openList = async (props) => { const r = render(<Page {...props} />); fireEvent.click(box()); await screen.findByRole("checkbox", { name: /Site survey/ }); return r; };
const row = (name) => screen.getByRole("checkbox", { name });

beforeEach(() => { localStorage.clear(); fetchProducts = vi.fn(server); onAddSelected = vi.fn(); onQuickAdd = vi.fn().mockResolvedValue(true); });
afterEach(cleanup);

describe("Search (359)", () => {
  it("has one × only, and no browser one", async () => {
    await openList();
    type("s");
    expect(box()).toHaveAttribute("type", "text");
    expect(screen.getAllByRole("button", { name: /clear search/i })).toHaveLength(1);
    fireEvent.click(screen.getByRole("button", { name: "Clear search" }));
    expect(box()).toHaveValue("");
    expect(box()).toHaveFocus();
  });

  it("finds from the first letter, asks once after the typing stops, and never says none while it is asking", async () => {
    await openList();
    fetchProducts.mockClear();
    type("l"); type("la"); type("s");
    expect(screen.queryByText(/No products/)).toBeNull();
    await waitFor(() => expect(fetchProducts).toHaveBeenCalledTimes(1));
    expect(fetchProducts).toHaveBeenCalledWith(expect.objectContaining({ search_term: "s", page: 1, is_active: true }));
    expect(await screen.findByRole("checkbox", { name: /Site survey/ })).toBeInTheDocument();
  });

  it("a redraw of the page does not start the search again", async () => {
    await openList();
    const before = fetchProducts.mock.calls.length;
    for (let i = 0; i < 5; i += 1) { redraw(); await new Promise((r) => setTimeout(r, 80)); }
    expect(fetchProducts).toHaveBeenCalledTimes(before);
  });

  it("a slow answer to older words does not replace the newer one", async () => {
    await openList();
    const answers = {};
    fetchProducts = vi.fn((p) => new Promise((done) => { answers[p.search_term] = done; }));
    type("c"); await waitFor(() => expect(answers.c).toBeTruthy());
    type("site"); await waitFor(() => expect(answers.site).toBeTruthy());
    answers.site({ items: [ALL[0]], total: 1 });
    await waitFor(() => expect(screen.getAllByRole("listitem")).toHaveLength(1));
    answers.c({ items: [], total: 0 });
    await new Promise((r) => setTimeout(r, 30));
    expect(row(/Site survey/)).toBeInTheDocument();
  });

  it("says a failure is a failure and offers to try again", async () => {
    await openList();
    fetchProducts = vi.fn().mockRejectedValueOnce(new Error("down")).mockImplementation(server);
    type("s");
    expect(await screen.findByText(/could not be loaded/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByRole("checkbox", { name: /Site survey/ })).toBeInTheDocument();
  });

  it("works from the keyboard: arrows move, Enter ticks, Esc clears, then closes", async () => {
    await openList();
    box().focus();
    fireEvent.keyDown(box(), { key: "ArrowDown" });
    expect(row(/Site survey/)).toHaveFocus();
    fireEvent.keyDown(document.activeElement, { key: "ArrowDown" });
    expect(row(/Consulting/)).toHaveFocus();
    fireEvent.keyDown(document.activeElement, { key: "Enter" });
    expect(row(/Consulting/)).toBeChecked();
    fireEvent.keyDown(document.activeElement, { key: "ArrowUp" });
    fireEvent.keyDown(document.activeElement, { key: "ArrowUp" });
    expect(box()).toHaveFocus();
    type("con");
    fireEvent.keyDown(box(), { key: "Escape" });
    expect(box()).toHaveValue("");
    expect(screen.getByTestId("picker-bar")).toBeInTheDocument();
    fireEvent.keyDown(box(), { key: "Escape" });
    expect(screen.queryByTestId("picker-bar")).toBeNull();
  });
});

describe("Selection (360)", () => {
  it("Add Selected counts, sits with the selection, and sends each quantity", async () => {
    await openList();
    fireEvent.click(row(/Site survey/)); fireEvent.click(row(/Consulting/));
    fireEvent.change(screen.getByLabelText("Quantity for Consulting"), { target: { value: "3" } });
    const add = screen.getByRole("button", { name: "Add Selected (2)" });
    expect(add.nextElementSibling).toHaveTextContent("Clear Selection");
    fireEvent.click(add);
    await waitFor(() => expect(onAddSelected).toHaveBeenCalledTimes(1));
    expect(onAddSelected.mock.calls[0][0].map((p) => [p.id, p.quantity])).toEqual([[1, 1], [2, 3]]);
  });

  it("one product goes straight on the lines with its quantity, and the list stays open", async () => {
    await openList();
    fireEvent.change(screen.getByLabelText("Quantity for Site survey"), { target: { value: "2.5" } });
    fireEvent.click(screen.getByRole("button", { name: "Add Site survey" }));
    expect(await screen.findByText("Added 2.5 × Site survey.")).toBeInTheDocument();
    expect(onQuickAdd.mock.calls[0][0]).toEqual([expect.objectContaining({ id: 1, quantity: 2.5 })]);
    expect(onAddSelected).not.toHaveBeenCalled();
    onQuickAdd.mockResolvedValue(false);
    fireEvent.click(screen.getByRole("button", { name: "Add Consulting" }));
    expect(await screen.findByText(/Consulting could not be added/)).toBeInTheDocument();
  });

  it("is accessible", async () => {
    const { container } = await openList();
    expect(await axe(container)).toHaveNoViolations();
  });
});

describe("Currency (361)", () => {
  it("asks only for the document's currency until the person wants the others", async () => {
    await openList();
    expect(fetchProducts).toHaveBeenLastCalledWith(expect.objectContaining({ currency: "USD" }));
    expect(screen.queryByText("Laptop")).toBeNull();
    fireEvent.click(screen.getByRole("checkbox", { name: /Show other currencies/ }));
    expect(await screen.findByText("Laptop")).toBeInTheDocument();
    expect(fetchProducts.mock.calls.at(-1)[0]).not.toHaveProperty("currency");
    expect(screen.getByText("Priced in GBP")).toBeInTheDocument();
  });

  it("offers the other currencies when nothing matches", async () => {
    await openList();
    type("lap");
    expect(await screen.findByText(/No products match "lap" in USD/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Show other currencies" }));
    expect(await screen.findByText("Laptop")).toBeInTheDocument();
  });

  it.each([["one product", "Add Laptop", () => onQuickAdd], ["the selection", "Add Selected (1)", () => onAddSelected]])(
    "warns before adding %s in another currency", async (_, button, sent) => {
      await openList({ otherCurrencyNote: "Check the price." });
      fireEvent.click(screen.getByRole("checkbox", { name: /Show other currencies/ }));
      const laptop = await screen.findByRole("checkbox", { name: /Laptop/ });
      if (button !== "Add Laptop") fireEvent.click(laptop);
      fireEvent.click(screen.getByRole("button", { name: button }));
      const warning = screen.getByRole("alert");
      expect(warning).toHaveTextContent("Laptop is priced in GBP, not USD. Check the price.");
      expect(sent()).not.toHaveBeenCalled();
      fireEvent.click(within(warning).getByRole("button", { name: "Don't add" }));
      expect(sent()).not.toHaveBeenCalled();
      fireEvent.click(screen.getByRole("button", { name: button }));
      fireEvent.click(screen.getByRole("button", { name: "Add anyway" }));
      await waitFor(() => expect(sent()).toHaveBeenCalledTimes(1));
    });
});

it("the Add Products window: one product keeps it open, the selection closes it", async () => {
  const onClose = vi.fn();
  render(<BulkProductPickerModal open onClose={onClose} fetchProducts={server} fetchCategories={() => Promise.resolve([])} onAddSelected={onAddSelected} invoiceCurrency="USD" />);
  expect(box()).toHaveFocus();
  fireEvent.click(await screen.findByRole("button", { name: "Add Site survey" }));
  await waitFor(() => expect(onAddSelected).toHaveBeenCalledTimes(1));
  expect(onClose).not.toHaveBeenCalled();
  await screen.findByText(/Added 1 × Site survey/);
  fireEvent.click(row(/Consulting/));
  fireEvent.click(screen.getByRole("button", { name: "Add Selected (1)" }));
  await waitFor(() => expect(onClose).toHaveBeenCalledTimes(1));
});
