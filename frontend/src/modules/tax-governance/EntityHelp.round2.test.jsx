import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, expect, it, vi } from "vitest";

const g = vi.hoisted(() => ({ list: vi.fn(), update: vi.fn(), issuing: vi.fn() }));
vi.mock("./governanceService", async (orig) => ({ ...(await orig()), listLegalEntities: g.list, updateLegalEntity: g.update }));
vi.mock("./smartHelpService", async (orig) => ({ ...(await orig()), getIssuingCompany: g.issuing, getKnownTowns: () => Promise.resolve([]) }));
import { EntitiesScreen, defaultHelp } from "./EntityScreens";

const AU = { id: 2, entity_code: "AU1", legal_name: "Zed Pty Ltd", country_code: "AU", subdivision_code: "NSW", timezone: null, tax_regime: "GOVERNED", is_default: false, version: 3 };
const US = { id: 1, entity_code: "US1", legal_name: "Zed Inc", country_code: "US", subdivision_code: "TX", timezone: "America/Chicago", tax_regime: "legacy_manual", is_default: true, version: 1 };
const issuing = { default: { id: 1 }, countries: [{ country_code: "AU", country: "Australia", company: "Zed Pty Ltd", code: "AU1", still_default: 2 }], warnings: ["2 customers in Australia are still billed by Zed Inc, although Zed Pty Ltd is on automatic tax there."] };
beforeEach(() => { g.list.mockResolvedValue({ items: [US, AU], next_cursor: null }); g.issuing.mockResolvedValue(issuing); g.update.mockResolvedValue({}); });
const show = () => render(<MemoryRouter><EntitiesScreen user={{ role: "org_admin" }} /></MemoryRouter>);

it("253 and 254: a status is a chip with an explanation, the country is a name, and the state has its own line", async () => {
  show();
  const chip = (await screen.findByText("Automatic tax")).parentElement;
  expect(chip).toHaveAttribute("title", expect.stringContaining("worked out"));
  expect(chip.className).toMatch(/emerald|green/);
  expect(screen.getByText("Legacy manual").parentElement).toHaveAttribute("title", expect.stringContaining("you enter yourself"));
  const card = screen.getByText(/AU1 — Zed Pty Ltd/).closest("li");
  expect(within(card).getByText("Australia")).toBeInTheDocument();
  expect(within(card).getByText("New South Wales")).toBeInTheDocument();
  expect(screen.queryByText("AU-NSW")).toBeNull();
});

it("254: a company with no timezone is flagged, and the suggestion is saved only when pressed", async () => {
  show();
  const flag = await screen.findByTestId("no-timezone");
  expect(g.update).not.toHaveBeenCalled();
  fireEvent.click(within(flag).getByRole("button", { name: "Use Australia/Sydney" }));
  await waitFor(() => expect(g.update).toHaveBeenCalledWith(2, { timezone: "Australia/Sydney", expected_version: 3 }));
});

it("255: explains the default company in one line and warns about customers still billed by it", async () => {
  show();
  expect(await screen.findByTestId("issuing-warning")).toHaveTextContent("2 customers in Australia are still billed by Zed Inc");
  expect(screen.getByText('Used when the customer has no "Billed by"; customers in Australia can use AU1.')).toBeInTheDocument();
  expect(defaultHelp(null)).toBe('Used when the customer has no "Billed by".');
});
