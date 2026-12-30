import { useState } from "react";
import { fireEvent, render, screen, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { CountryPicker, CurrencyPicker, currencyGroups } from "./OptionPicker";
import { CURRENCY_MASTER, currencyLabel } from "../utils/currency";

function Host({ start = "", onChange = () => {}, ...rest }) {
  const [v, setV] = useState(start);
  return <CurrencyPicker aria-label="Currency" value={v} onChange={(x) => { setV(x); onChange(x); }} {...rest} />;
}

describe("261: currency and country pickers", () => {
  it("names a currency once, with its code and symbol", () => {
    expect(currencyLabel("NZD")).toBe("New Zealand Dollar · NZD · NZ$");
  });

  it("lists every currency exactly once: the country's and the company's first, then AUD, GBP, INR, then the rest", () => {
    const groups = currencyGroups(["New Zealand", "GB"]);
    expect(groups[0].options.map((o) => o.value)).toEqual(["NZD", "GBP"]);
    expect(groups[1].options.map((o) => o.value)).toEqual(["AUD", "INR"]);
    const all = groups.flatMap((g) => g.options.map((o) => o.value));
    expect(all.length).toBe(new Set(all).size);
    expect(all.sort()).toEqual(Object.keys(CURRENCY_MASTER).sort());
  });

  it("finds a currency by its name, its code or its country, and chooses with the keyboard", () => {
    const onChange = vi.fn();
    render(<Host onChange={onChange} />);
    const box = screen.getByRole("combobox", { name: "Currency" });
    fireEvent.change(box, { target: { value: "switzer" } });
    expect(screen.getAllByRole("option")).toHaveLength(1);
    fireEvent.keyDown(box, { key: "Enter" });
    expect(onChange).toHaveBeenCalledWith("CHF");
    expect(box).toHaveValue(currencyLabel("CHF"));
    fireEvent.change(box, { target: { value: "zzz" } });
    expect(screen.getByText("No match")).toBeInTheDocument();
    fireEvent.blur(box);
    expect(box).toHaveValue(currencyLabel("CHF"));
    fireEvent.change(box, { target: { value: "eur" } });
    expect(onChange).toHaveBeenLastCalledWith("EUR");
  });

  it("draws the flag as a picture, not as letters", () => {
    render(<Host start="NZD" />);
    fireEvent.click(screen.getByRole("combobox"));
    const option = screen.getByRole("option", { name: "New Zealand Dollar · NZD · NZ$" });
    expect(option.querySelector("img[data-flag='NZ']")).not.toBeNull();
    expect(within(option).queryByText("NZ")).toBeNull();
  });

  it("a country is a flag and its name; emptying the box takes it away", () => {
    const onChange = vi.fn();
    render(<CountryPicker aria-label="Country" value="Australia" onChange={onChange} />);
    const box = screen.getByRole("combobox");
    fireEvent.change(box, { target: { value: "" } });
    expect(onChange).not.toHaveBeenCalled();
    fireEvent.blur(box);
    expect(onChange).toHaveBeenCalledWith("");
  });
});
