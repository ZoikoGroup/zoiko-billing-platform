import { useState } from "react";
import { describe, expect, it } from "vitest";
import { fireEvent, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { formatPostcode, placeName, postcodeField, postcodeWarning, splitAddress, stateName } from "./addressHelp";

function Box({ cc, start = "" }) {
  const [v, setV] = useState(start);
  return <input aria-label="Postcode" {...postcodeField(v, cc, setV)} />;
}
const box = () => screen.getByLabelText("Postcode");

describe("item 313: UK postcodes", () => {
  it.each([["w1w 5pf", "W1W 5PF"], ["w1w5pf", "W1W 5PF"], ["n1  1aa", "N1 1AA"], ["ec1a-1bb", "EC1A 1BB"], ["sw1a1aa", "SW1A 1AA"], ["m11ae", "M1 1AE"], ["w1w", "W1W"], ["", ""]])(
    "%s becomes %s", (typed, tidy) => expect(formatPostcode(typed, "GB")).toBe(tidy));
  it("leaves other countries alone", () => expect([formatPostcode("k1a 0b1", "CA"), formatPostcode("2000 ", "AU")]).toEqual(["k1a 0b1", "2000 "]));
  it("is tidied while it is typed, with or without the space", async () => {
    const user = userEvent.setup();
    render(<Box cc="GB" />);
    await user.type(box(), "w1w5pf");
    expect(box()).toHaveValue("W1W 5PF");
    await user.clear(box());
    await user.type(box(), "ec1a 1bb");
    expect(box()).toHaveValue("EC1A 1BB");
    await user.type(box(), "{Backspace}{Backspace}");
    expect(box()).toHaveValue("EC1A 1");
  });
  it("keeps the cursor when a letter in the middle is changed", async () => {
    const user = userEvent.setup();
    render(<Box cc="GB" start="W1W 5PF" />);
    await user.type(box(), "a", { initialSelectionStart: 2, initialSelectionEnd: 3 });
    expect(box()).toHaveValue("W1A 5PF");
    expect(box().selectionStart).toBe(3);
  });
  it("is tidied on leaving the field when the country was chosen afterwards", () => {
    const { rerender } = render(<Box cc="" start="w1w5pf" />);
    rerender(<Box cc="GB" />);
    fireEvent.blur(box());
    expect(box()).toHaveValue("W1W 5PF");
  });
  it("warns about a wrong format, for the right country only", () => {
    expect(postcodeWarning("W1 5P", "GB")).toMatch(/doesn't look like a postcode of United Kingdom/);
    expect([postcodeWarning("W1W 5PF", "GB"), postcodeWarning("", "GB"), postcodeWarning("whatever", "US")]).toEqual(["", "", ""]);
  });
  it("a split address gets the tidy form too", () => expect(splitAddress("1 High Street, London, w1w5pf", "GB").postal_code).toBe("W1W 5PF"));
});

describe("item 314: a country with its nation", () => {
  it("is written in words, however the code was saved", () => {
    expect(placeName("GB", "GB-ENG")).toBe("United Kingdom · England");
    expect(placeName("GB", "ENG")).toBe("United Kingdom · England");
    expect(placeName("GB", null)).toBe("United Kingdom");
    expect(stateName("AU", "au-nsw")).toBe("New South Wales");
    expect(stateName("US", "Texas")).toBe("Texas");
  });
});
