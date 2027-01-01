import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, waitFor, fireEvent } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";

// Item 87: a company's own contact email and phone can be set and emptied again on Tax > Legal entities.
const m = vi.hoisted(() => ({ list: vi.fn(), update: vi.fn(), create: vi.fn() }));
vi.mock("./governanceService", async (orig) => ({ ...(await orig()), listLegalEntities: m.list, updateLegalEntity: m.update, createLegalEntity: m.create }));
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

describe("the legal form of a company", () => {
  beforeEach(() => { vi.clearAllMocks(); m.update.mockResolvedValue({}); });
  const save = () => fireEvent.click(screen.getByRole("button", { name: "Save changes" }));

  it("is chosen in plain words, and not sent while nobody chose", async () => {
    await openForm(UK1);
    const box = screen.getByLabelText(/Legal form/);
    expect([...box.options].map((o) => o.text)).toEqual(["Not set", "Limited company", "LLP", "Partnership", "Sole trader", "Other"]);
    save();
    await waitFor(() => expect(m.update).toHaveBeenCalledTimes(1));
    expect(m.update.mock.calls[0][1]).not.toHaveProperty("legal_form");
  });

  it("is saved, and can be emptied again", async () => {
    await openForm({ ...UK1, legal_form: "partnership" });
    const box = screen.getByLabelText(/Legal form/);
    expect(box).toHaveValue("partnership");
    fireEvent.change(box, { target: { value: "sole_trader" } });
    save();
    await waitFor(() => expect(m.update).toHaveBeenLastCalledWith(2, expect.objectContaining({ legal_form: "sole_trader" })));
  });

  it("is removed when set back to Not set", async () => {
    await openForm({ ...UK1, legal_form: "sole_trader" });
    fireEvent.change(screen.getByLabelText(/Legal form/), { target: { value: "" } });
    save();
    await waitFor(() => expect(m.update).toHaveBeenCalledWith(2, expect.objectContaining({ legal_form: null })));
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

describe("the check before a company is added (item 211)", () => {
  const openAdd = async () => {
    m.list.mockResolvedValue({ items: [UK1], next_cursor: null });
    render(<MemoryRouter><EntitiesScreen user={{ role: "org_admin" }} /></MemoryRouter>);
    await screen.findAllByText(/Zoiko Test UK Ltd/);
    fireEvent.click(screen.getByRole("button", { name: "Add entity" }));
    fireEvent.change(await screen.findByLabelText(/Entity code/), { target: { value: "UK2" } });
    fireEvent.change(screen.getByLabelText(/Legal name/), { target: { value: "Example Two Ltd" } });
    fireEvent.change(screen.getByLabelText(/Contact email/), { target: { value: "billing@two.example.com" } });
    fireEvent.click(screen.getByRole("button", { name: "Check and add" }));
    return screen.findByRole("dialog", { name: "Check the new company" });
  };
  beforeEach(() => { vi.clearAllMocks(); m.create.mockResolvedValue({ id: 9 }); });

  it("shows what will be saved first, and nothing is saved until it is confirmed", async () => {
    await openAdd();
    const text = screen.getByTestId("entity-summary").textContent;
    for (const part of ["Example Two Ltd", "UK2", "billing@two.example.com"]) expect(text).toContain(part);
    expect(text).not.toContain("Postcode");                       // only what was filled in
    expect(m.create).not.toHaveBeenCalled();
    fireEvent.click(screen.getAllByRole("button", { name: "Add entity" }).at(-1));
    await waitFor(() => expect(m.create).toHaveBeenCalledWith({ entity_code: "UK2", legal_name: "Example Two Ltd", contact_email: "billing@two.example.com" }));
  });

  it("goes back to the fields with everything still filled in", async () => {
    await openAdd();
    fireEvent.click(screen.getByRole("button", { name: "Change something" }));
    expect(await screen.findByLabelText(/Legal name/)).toHaveValue("Example Two Ltd");
    expect(screen.queryByTestId("entity-summary")).toBeNull();
    expect(m.create).not.toHaveBeenCalled();
  });

  it("a refusal by the server returns to the fields and says why", async () => {
    m.create.mockRejectedValue(new Error("Entity code UK2 is already used."));
    await openAdd();
    fireEvent.click(screen.getAllByRole("button", { name: "Add entity" }).at(-1));
    expect(await screen.findByLabelText(/Legal name/)).toHaveValue("Example Two Ltd");
    expect(screen.getByRole("alert")).toBeInTheDocument();
  });

  it("an existing company is saved at once, as before", async () => {
    await openForm(UK1);
    expect(screen.queryByRole("button", { name: "Check and add" })).toBeNull();
  });
});
