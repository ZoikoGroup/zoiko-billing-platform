import { beforeEach, describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import RegisterPage from "./RegisterPage";
import { apiFetch } from "../api/client";
import { citiesFor } from "../utils/majorCities";
import { getStatesForCountryName, REGISTRATION_COUNTRIES } from "../utils/registrationRegions";
import { postcodeProblem } from "../utils/postcode";
import { dialCode, internationalPhone, isoCode, signupPhoneProblem, splitInternational } from "../utils/signupPhone";
import { looksLikePerson } from "../utils/companyNameHint";

vi.mock("../api/client", () => ({ apiFetch: vi.fn() }));
vi.mock("../context/AuthContext", () => ({ useAuth: () => ({ login: vi.fn() }) }));
const mockNavigate = vi.fn();
vi.mock("react-router-dom", async () => ({ ...(await vi.importActual("react-router-dom")), useNavigate: () => mockNavigate }));

const DEFAULTS = { countries: [["United Kingdom", "GBP"], ["India", "INR"], ["Australia", "AUD"]].map(([name, currency]) => ({ name, currency })) };
beforeEach(() => {
  vi.clearAllMocks();
  apiFetch.mockImplementation((path) => Promise.resolve(path === "/api/auth/country-defaults" ? DEFAULTS : { message: "Check your email." }));
});

const page = async () => {
  render(<MemoryRouter><RegisterPage /></MemoryRouter>);
  await waitFor(() => expect(screen.getByLabelText(/Organization currency/)).toBeEnabled());
};
const box = (label) => screen.getByLabelText(label);
const set = (label, value) => fireEvent.change(box(label), { target: { value } });
const submit = () => fireEvent.click(document.querySelector('button[type="submit"]'));
const sent = () => apiFetch.mock.calls.find(([p]) => p === "/api/auth/register")?.[1].body;
const fill = (country, phone) => {
  set(/^Organization name/, "Harbour Books"); set(/^Admin name/, "Jane Doe"); set(/^Admin email/, "jane@acme.test");
  set(/^Password/, "StrongPass123!"); set(/^Country \*/, country); set(/^Phone number/, phone); set(/^Address/, "1 High Street");
  fireEvent.click(box(/accept the Terms/));
};

describe("the country comes first and sets the rest", () => {
  it.each([
    ["United Kingdom", "+44", "Europe/London", "GBP", "UK region", ["England", "Scotland", "Wales", "Northern Ireland"], "Postcode"],
    ["India", "+91", "Asia/Kolkata", "INR", "State", null, "PIN code"],
    ["Australia", "+61", null, "AUD", "State or territory", null, "Postcode"],
  ])("%s", async (country, code, zone, currency, stateLabel, states, postcodeLabel) => {
    await page();
    const order = ["country", "phone", "address", "state", "city", "postcode"].map((id) => document.getElementById(id));
    order.reduce((a, b) => { expect(a.compareDocumentPosition(b) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy(); return b; });
    set(/^Country \*/, country);
    expect(box("Dialling code")).toHaveValue(code);
    expect(box(/^Timezone/)).toHaveValue(zone || box(/^Timezone/).options[0].value);
    expect(box(/Organization currency/)).toHaveValue(currency);
    const listed = [...box(stateLabel).options].slice(1).map((o) => o.value);
    expect(listed).toEqual(states || getStatesForCountryName(country));
    expect(box(postcodeLabel)).toBeInTheDocument();
  });

  it("has a phone code and a country code for every country on the list", () => {
    expect(REGISTRATION_COUNTRIES.filter((c) => !dialCode(c) || !isoCode(c))).toEqual([]);
  });
});

describe("phone", () => {
  it.each([
    ["United Kingdom", "07400 123456", "+44 7400 123456"],
    ["India", "98765 43210", "+91 98765 43210"],
    ["Australia", "0412 345 678", "+61 412 345 678"],
    ["Australia", "+44 7400 123456", "+44 7400 123456"],
    ["Italy", "06 1234 5678", "+39 06 1234 5678"],
  ])("%s %s is sent as %s", (country, typed, full) => {
    expect(signupPhoneProblem(country, typed)).toBe("");
    expect(internationalPhone(country, typed)).toBe(full);
  });
  it.each([["United Kingdom", "7400 1234"], ["India", "98765 432101"], ["Australia", "412 345"], ["", "7400 123456"], ["India", ""]])(
    "%s %s is refused", (country, typed) => expect(signupPhoneProblem(country, typed)).not.toBe(""));
  it("splits a pasted international number, and keeps Canada when Canada is chosen", () => {
    expect(splitInternational("+91 98765 43210", "United Kingdom")).toEqual({ country: "India", number: "98765 43210" });
    expect(splitInternational("+1 555 123 4567", "Canada")).toEqual({ country: "Canada", number: "555 123 4567" });
    expect(splitInternational("98765 43210", "India")).toBeNull();
  });
  it("shows the problem after leaving the box, then as it is typed", async () => {
    await page();
    set(/^Country \*/, "India"); set(/^Phone number/, "98765");
    expect(screen.queryByText(/must have 10 digits/)).not.toBeInTheDocument();
    fireEvent.blur(box(/^Phone number/));
    expect(screen.getByText(/must have 10 digits/)).toBeInTheDocument();
    set(/^Phone number/, "9876543210");
    expect(screen.queryByText(/must have 10 digits/)).not.toBeInTheDocument();
  });
});

describe("postcode", () => {
  it.each([["GB", "SW1A 1AA"], ["GB", "m11ae"], ["IN", "400001"], ["IN", "400 001"], ["AU", "2000"], ["US", "10001"], ["GB", ""]])(
    "%s takes %s", (cc, v) => expect(postcodeProblem(v, cc)).toBe(""));
  it.each([["GB", "12345"], ["GB", "SW1A"], ["IN", "40001"], ["IN", "012345"], ["AU", "20001"], ["AU", "NSW"]])(
    "%s refuses %s", (cc, v) => expect(postcodeProblem(v, cc)).not.toBe(""));
  it("is sent to be saved, and a wrong one stops the form", async () => {
    await page();
    fill("United Kingdom", "07400 123456");
    set("Postcode", "12345"); submit();
    expect(screen.getByText(/Enter a UK postcode/)).toBeInTheDocument();
    expect(sent()).toBeUndefined();
    set("Postcode", "sw1a1aa"); submit();
    await waitFor(() => expect(sent()).toMatchObject({ postal_code: "SW1A 1AA", phone: "+44 7400 123456", country: "United Kingdom" }));
  });
});

describe("city", () => {
  it("every city list belongs to a state on the form", () => {
    for (const country of ["United Kingdom", "Australia", "India"])
      expect(getStatesForCountryName(country).filter((s) => !citiesFor(country, s).length)).toEqual([]);
  });
  it("suggests the cities of the chosen state, and keeps any other town", async () => {
    await page();
    set(/^Country \*/, "United Kingdom"); set("UK region", "Scotland");
    fireEvent.focus(box("City"));
    const list = within(screen.getByRole("listbox"));
    expect(list.getByText("Glasgow")).toBeInTheDocument();
    expect(list.queryByText("London")).not.toBeInTheDocument();
    fireEvent.mouseDown(list.getByText("Glasgow"));
    expect(box("City")).toHaveValue("Glasgow");
    set("City", "Tobermory"); fireEvent.blur(box("City"));
    expect(box("City")).toHaveValue("Tobermory");
  });
});

describe("industry and organization name", () => {
  it("searches the industries and takes one with the keyboard", async () => {
    await page();
    set("Industry", "soft");
    expect(screen.getAllByRole("option", { name: "Software & SaaS" })).toHaveLength(1);
    fireEvent.keyDown(box("Industry"), { key: "ArrowDown" }); fireEvent.keyDown(box("Industry"), { key: "Enter" });
    expect(box("Industry")).toHaveValue("Software & SaaS");
  });
  it.each([["Jane Doe", "Jane Doe", true], ["Doe", "Jane Doe", true], ["Mr Khan", "", true], ["Jane Doe Ltd", "Jane Doe", false], ["Acme", "Jane Doe", false], ["", "", false]])(
    "%s for %s: %s", (org, admin, hint) => expect(looksLikePerson(org, admin)).toBe(hint));
  it("warns, but doesn't stop the form", async () => {
    await page();
    fill("India", "98765 43210"); set(/^Organization name/, "Jane Doe");
    expect(screen.getByText(/looks like a person's name/)).toBeInTheDocument();
    submit();
    await waitFor(() => expect(sent()).toMatchObject({ organization: "Jane Doe" }));
  });
});

describe("clear messages, and nothing said about accounts", () => {
  it("an empty form lists what is missing, sends nothing and goes to the first field", async () => {
    await page();
    submit();
    for (const text of ["Enter the organization name.", "Enter the admin's name.", "Enter an email address.", "Create a password.", "Choose a country.",
      "Enter a phone number.", "Enter the address.", "Accept the Terms & Conditions to continue."]) expect(screen.getByText(text)).toBeInTheDocument();
    expect(box(/^Organization name/)).toHaveFocus();
    expect(sent()).toBeUndefined();
  });
  it("typing an email never asks the server about it", async () => {
    await page();
    set(/^Admin email/, "jane@acme.test"); fireEvent.blur(box(/^Admin email/));
    expect(apiFetch.mock.calls.map(([p]) => p)).toEqual(["/api/auth/country-defaults"]);
  });
});
