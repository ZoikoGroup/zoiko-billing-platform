import { beforeEach, describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";

vi.mock("./governanceService", async () => ({ ...(await vi.importActual("./governanceService")),
  listLegalEntities: vi.fn(), updateLegalEntity: vi.fn(), getMigrationReadiness: vi.fn(), listMigrations: vi.fn() }));
vi.mock("./smartHelpService", async () => ({ ...(await vi.importActual("./smartHelpService")),
  getIssuingCompany: vi.fn(async () => ({ warnings: [] })), getKnownTowns: vi.fn(async () => []) }));
import * as svc from "./governanceService";
import { EntitiesScreen } from "./EntityScreens";
import MigrationPanel from "./MigrationPanel";
import { CompanyCard } from "./OverviewParts";
import { profileCompleteness } from "../organization-admin/OrganizationPage";

const UK = { id: 7, entity_code: "UK1", legal_name: "Albion Ltd", country_code: "GB", subdivision_code: "GB-ENG", timezone: "Europe/London", tax_regime: "LEGACY",
  primary_tax_id: "••••6789", tax_id_from_registration: true, postal_code: "N1 1AA", city: "London", address_line1: "1 High Street", version: 3, is_default: true };
beforeEach(() => { vi.clearAllMocks(); svc.listLegalEntities.mockResolvedValue({ items: [UK] }); svc.listMigrations.mockResolvedValue({ items: [] }); });
const page = (node) => render(<MemoryRouter>{node}</MemoryRouter>);

describe("item 314: the company card names the place", () => {
  it("in the list and on the overview card", async () => {
    page(<EntitiesScreen user={{ role: "org_admin" }} />);
    expect(await screen.findByText("United Kingdom · England")).toBeInTheDocument();
    page(<ul><CompanyCard entity={UK} name="Albion" incomplete={false} progress={null} /></ul>);
    expect(screen.getByTestId("company-7")).toHaveTextContent("United Kingdom · England");
    expect(document.body.textContent).not.toMatch(/GB-ENG/);
  });
});

describe("item 319: the number comes from the registration", () => {
  it("is read-only on the company, and is not sent back", async () => {
    svc.updateLegalEntity.mockResolvedValue(UK);
    page(<EntitiesScreen user={{ role: "org_admin" }} />);
    expect(await screen.findByText("From registration")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Edit" }));
    const box = await screen.findByLabelText(/Primary tax ID/);
    expect(box).toHaveAttribute("readonly");
    expect(box).toHaveAccessibleDescription(/From registration/);
    fireEvent.change(screen.getByLabelText(/^Postcode/), { target: { value: "w1w5pf" } });              // item 313 on the same form
    fireEvent.click(screen.getByRole("button", { name: "Save changes" }));
    await waitFor(() => expect(svc.updateLegalEntity).toHaveBeenCalled());
    const [, body] = svc.updateLegalEntity.mock.calls[0];
    expect(body.postal_code).toBe("W1W 5PF");
    expect(body).not.toHaveProperty("primary_tax_id");
  });
  it("the profile doesn't count the Tax ID as missing while the registration waits", () => {
    expect(profileCompleteness({}).missing).toContain("Tax ID");
    expect(profileCompleteness({ tax_registration_waiting: true }).missing).not.toContain("Tax ID");
  });
});

describe("item 315: the final check of an empty list", () => {
  it("says there are none yet, in amber, never Ready", async () => {
    svc.getMigrationReadiness.mockResolvedValue({ items: [
      { key: "products_tax_class", label: "Products have a tax code", status: "warning", mark: "No products yet", count: 0, detail: "None yet." },
      { key: "customers_tax_location", label: "Customers have a tax location", status: "warning", mark: "No customers yet", count: 0, detail: "None yet." },
      { key: "numbering", label: "Numbering", status: "ok", count: 0, detail: "Fine." }] });
    page(<MigrationPanel entity={UK} user={{ role: "org_admin" }} />);
    const products = await screen.findByTestId("ready-products_tax_class");
    expect(products).toHaveTextContent("No products yet");
    expect(products).not.toHaveTextContent("Ready");
    expect(screen.getByText("No customers yet")).toHaveClass("text-amber-900");
    expect(screen.getByTestId("ready-numbering")).toHaveTextContent("Ready");
  });
});
