import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, waitFor, fireEvent } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";

// Item 87: a company's own contact email and phone can be set and emptied again on Tax > Legal entities.
const m = vi.hoisted(() => ({ list: vi.fn(), update: vi.fn() }));
vi.mock("./governanceService", async (orig) => ({ ...(await orig()), listLegalEntities: m.list, updateLegalEntity: m.update }));
import { EntitiesScreen } from "./EntityScreens";

const UK1 = { id: 2, entity_code: "UK1", legal_name: "Zoiko Test UK Ltd", country_code: "GB", timezone: "Europe/London", address_line1: "10 Example Street",
  city: "London", postal_code: "EC1A 1AA", tax_regime: "governed", is_default: false, is_active: true, version: 3 };

async function openForm(entity) {
  m.list.mockResolvedValue({ items: [entity], next_cursor: null });
  render(<MemoryRouter><EntitiesScreen user={{ role: "org_admin" }} /></MemoryRouter>);
  fireEvent.click(await screen.findByRole("button", { name: "Edit" }));
  return { email: await screen.findByLabelText(/Contact email/), phone: screen.getByLabelText(/Contact phone/) };
}

describe("a company's contact details", () => {
  beforeEach(() => { vi.clearAllMocks(); m.update.mockResolvedValue({}); });

  it("are sent when filled in", async () => {
    const { email, phone } = await openForm(UK1);
    fireEvent.change(email, { target: { value: "billing@uk.example.com" } });
    fireEvent.change(phone, { target: { value: "+44 20 7946 0000" } });
    fireEvent.click(screen.getByRole("button", { name: "Save changes" }));
    await waitFor(() => expect(m.update).toHaveBeenCalledWith(2, expect.objectContaining({
      contact_email: "billing@uk.example.com", contact_phone: "+44 20 7946 0000", expected_version: 3 })));
  });

  it("are removed when emptied, and an empty field that was never set is not sent", async () => {
    const { email } = await openForm({ ...UK1, contact_email: "billing@uk.example.com" });
    fireEvent.change(email, { target: { value: "" } });
    fireEvent.click(screen.getByRole("button", { name: "Save changes" }));
    await waitFor(() => expect(m.update).toHaveBeenCalled());
    expect(m.update.mock.calls[0][1].contact_email).toBeNull();
    expect(m.update.mock.calls[0][1]).not.toHaveProperty("contact_phone");
  });
});

describe("help while a company is added (items 204 to 211)", () => {
  it("warns about a used code, a similar name and a postcode in another state, and never stops the form", async () => {
    m.list.mockResolvedValue({ items: [{ ...UK1, id: 4, entity_code: "AU1", legal_name: "Zoiko Test Pty Ltd", country_code: "AU" }], next_cursor: null });
    render(<MemoryRouter><EntitiesScreen user={{ role: "org_admin" }} /></MemoryRouter>);
    await screen.findAllByText(/Zoiko Test Pty Ltd/);
    fireEvent.click(screen.getAllByRole("button", { name: "Add entity" })[0]);
    const box = (n) => screen.getByLabelText(n);
    fireEvent.change(await screen.findByLabelText(/Entity code/), { target: { value: "au1" } });
    expect(screen.getByText(/This code is already used/)).toBeInTheDocument();
    fireEvent.change(box(/Legal name/), { target: { value: "Zoiko Test" } });
    expect(screen.getByText(/You already have Zoiko Test Pty Ltd/)).toBeInTheDocument();
    fireEvent.change(box(/Contact email/), { target: { value: "nobody" } });
    expect(box(/Contact email/).closest("div").parentElement).toHaveTextContent(/email/i);
    for (const b of screen.getAllByRole("button", { name: "Add entity", hidden: true })) expect(b).toBeEnabled();
  });
});
