import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";
import { ConversionNote, CurrencyFigures, exactFigures, perCurrency } from "./currency-figures";

afterEach(cleanup);
const row = (currency, revenue, outstanding = 0, overdue = 0) => ({ currency, revenue, outstanding, overdue });

describe("item 267: several currencies", () => {
  it("one currency stays one figure; several are never added up", () => {
    expect(perCurrency({ by_currency: [row("INR", 100)] }, "revenue")).toBeNull();
    const rows = perCurrency({ by_currency: [row("INR", 5000, 10), row("AUD", 110), row("GBP", 0, 24)] }, "revenue");
    expect(rows.map((r) => r.currency)).toEqual(["INR", "AUD"]);
    render(<CurrencyFigures rows={rows} field="revenue" />);
    expect(screen.getByTestId("figure-revenue-INR")).toHaveTextContent("5,000"); expect(screen.getByTestId("figure-revenue-AUD")).toHaveTextContent("110");
    expect(document.body.textContent).not.toContain("5,110"); expect(exactFigures(rows, "revenue")).toContain(" · ");
  });
  it("labels the converted totals with the rate and its date, and says when no rate is saved", () => {
    render(<ConversionNote kpis={{ by_currency: [row("INR", 1), row("AUD", 1), row("GBP", 1)], conversion: { base: "INR", rates: [{ currency: "AUD", rate: 55.5, date: "2026-12-20" }, { currency: "GBP", rate: null, date: null }] } }} />);
    const note = screen.getByTestId("conversion-note");
    expect(note).toHaveTextContent("1 AUD = 55.5 INR (20 Dec 2026)"); expect(note).toHaveTextContent("No exchange rate is saved for GBP");
  });
});
