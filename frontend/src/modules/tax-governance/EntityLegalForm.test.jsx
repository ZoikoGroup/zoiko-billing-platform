import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, waitFor, fireEvent, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";

// 1 Jan 2027: a company's legal form. A sole trader or partnership trades under a plain name, so the UK check for a brand-only
// legal name (spec v2.0 section 7) skips it.
const m = vi.hoisted(() => ({ list: vi.fn(), update: vi.fn(), create: vi.fn() }));
vi.mock("./governanceService", async (orig) => ({ ...(await orig()), listLegalEntities: m.list, updateLegalEntity: m.update, createLegalEntity: m.create }));
import { EntitiesScreen } from "./EntityScreens";

const UK1 = { id: 2, entity_code: "UK1", legal_name: "John Smith", country_code: "GB", timezone: "Europe/London", address_line1: "10 Example Street",
  city: "London", postal_code: "EC1A 1AA", tax_regime: "governed", is_default: false, is_active: true, version: 3 };

async function openForm(entity) {
  m.list.mockResolvedValue({ items: [entity], next_cursor: null });
  render(<MemoryRouter><EntitiesScreen user={{ role: "org_admin" }} /></MemoryRouter>);
  fireEvent.click(await screen.findByRole("button", { name: "Edit" }));
  return screen.findByLabelText("Legal form");
}

describe("a company's legal form", () => {
  beforeEach(() => { vi.clearAllMocks(); m.update.mockResolvedValue({}); });

  it("is shown on the company, 'Not set' until someone chooses", async () => {
    m.list.mockResolvedValue({ items: [UK1, { ...UK1, id: 3, entity_code: "UK2", legal_form: "sole_trader" }], next_cursor: null });
    render(<MemoryRouter><EntitiesScreen user={{ role: "org_admin" }} /></MemoryRouter>);
    expect(await screen.findByText("Not set")).toBeInTheDocument();
    expect(screen.getByText("Sole trader")).toBeInTheDocument();
  });

  it("offers the five forms with plain labels and sends the one chosen", async () => {
    const select = await openForm(UK1);
    expect([...select.options].map((o) => o.textContent)).toEqual(["Not set", "Limited company", "LLP", "Partnership", "Sole trader", "Other"]);
    fireEvent.change(select, { target: { value: "sole_trader" } });
    fireEvent.click(screen.getByRole("button", { name: "Save changes" }));
    await waitFor(() => expect(m.update).toHaveBeenCalledWith(2, expect.objectContaining({ legal_form: "sole_trader", expected_version: 3 })));
  });

  it("is not sent when it was never set, and is cleared when it is set back to Not set", async () => {
    await openForm(UK1);
    fireEvent.click(screen.getByRole("button", { name: "Save changes" }));
    await waitFor(() => expect(m.update).toHaveBeenCalled());
    expect(m.update.mock.calls[0][1]).not.toHaveProperty("legal_form");

    vi.clearAllMocks(); m.update.mockResolvedValue({});
    document.body.innerHTML = "";
    const select = await openForm({ ...UK1, legal_form: "partnership" });
    expect(select.value).toBe("partnership");
    fireEvent.change(select, { target: { value: "" } });
    fireEvent.click(screen.getByRole("button", { name: "Save changes" }));
    await waitFor(() => expect(m.update).toHaveBeenCalled());
    expect(m.update.mock.calls[0][1].legal_form).toBeNull();
  });

  it("suggests a registered ending for a new company, but not for a sole trader, partnership or other form", async () => {
    m.list.mockResolvedValue({ items: [], next_cursor: null });
    render(<MemoryRouter><EntitiesScreen user={{ role: "org_admin" }} /></MemoryRouter>);
    fireEvent.click((await screen.findAllByRole("button", { name: "Add entity" }))[0]);
    const dialog = await screen.findByRole("dialog");
    fireEvent.change(within(dialog).getByLabelText(/^Legal name/), { target: { value: "John Smith" } });
    const country = within(dialog).getByRole("combobox", { name: /^Country/ });
    fireEvent.focus(country);
    fireEvent.change(country, { target: { value: "united king" } });
    fireEvent.mouseDown(await within(dialog).findByRole("option", { name: /^United Kingdom/ }));
    const ending = () => within(dialog).queryByText('Use "John Smith Ltd"');
    expect(ending()).toBeInTheDocument();                                                  // not set: as before
    for (const [value, suggested] of [["sole_trader", false], ["company", true], ["partnership", false], ["llp", true], ["other", false]]) {
      fireEvent.change(within(dialog).getByLabelText("Legal form"), { target: { value } });
      expect(Boolean(ending()), value).toBe(suggested);
    }
  });
});
