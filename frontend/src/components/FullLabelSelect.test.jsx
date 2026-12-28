import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import FullLabelSelect from "./FullLabelSelect";

afterEach(cleanup);
const LONG = "Digital services (such as software or SaaS) to UK businesses";

describe("FullLabelSelect (item 80)", () => {
  it("draws a long chosen label in full behind the select, once for screen readers", () => {
    const change = vi.fn();
    const ui = (v) => <FullLabelSelect aria-label="Type" className="w-full" value={v} onChange={change}><option value="a">{LONG}</option><option value="b">Goods</option></FullLabelSelect>;
    const { container, rerender } = render(ui("a"));
    const select = screen.getByRole("combobox", { name: "Type" });
    expect(select).toHaveAttribute("title", LONG);
    expect(container.querySelector("[data-label]")).toHaveAttribute("data-label", LONG);
    expect(screen.getAllByText(LONG)).toHaveLength(1);                        // the option only
    fireEvent.change(select, { target: { value: "b" } });
    expect(change).toHaveBeenCalled();
    rerender(ui("b"));
    expect(container.querySelector("[data-label]")).toBeNull();
  });
});

describe("tax, invoice, quote, product and customer screens", () => {
  const files = import.meta.glob("../modules/{billing/{tax,invoicing,quotations,products,customers},approvals,tax-governance,tax-control-center}/**/*.jsx", { query: "?raw", import: "default", eager: true });
  it("have no plain select left that could cut its label", () => {
    const bad = Object.entries(files).filter(([f, src]) => !f.includes(".test.") && /<select\s[^>]*(value|className)=/.test(src)).map(([f]) => f);
    expect(Object.keys(files).length).toBeGreaterThan(50);
    expect(bad).toEqual([]);
  });
});
