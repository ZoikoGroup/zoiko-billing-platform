import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, waitFor, fireEvent, cleanup } from "@testing-library/react";

// R2-10: the issuing-company picker and the draft-invoice edit card.

const mockListLegalEntities = vi.fn();
const mockUpdate = vi.fn();
vi.mock("../../tax-governance/governanceService", () => ({ listLegalEntities: (...a) => mockListLegalEntities(...a) }));
vi.mock("../../../service/billingService", () => ({ invoiceApi: { update: (...a) => mockUpdate(...a) } }));

import SellerEntityPicker from "./seller-entity-picker";
import DraftSellerEntityCard from "./draft-seller-entity-card";

const E = (id, over = {}) => ({ id, entity_code: `E${id}`, legal_name: `Entity ${id} Ltd`, country_code: "GB", is_active: true, is_default: false, ...over });

beforeEach(() => { cleanup(); vi.clearAllMocks(); mockUpdate.mockResolvedValue({}); });

describe("SellerEntityPicker", () => {
  it("renders nothing with zero or one entity", () => {
    const { container, rerender } = render(<SellerEntityPicker entities={[]} value={null} onChange={() => {}} />);
    expect(container).toBeEmptyDOMElement();
    rerender(<SellerEntityPicker entities={[E(1)]} value={1} onChange={() => {}} />);
    expect(container).toBeEmptyDOMElement();
  });

  it("lists every entity, shows the selected one and reports the numeric choice", () => {
    const onChange = vi.fn();
    render(<SellerEntityPicker entities={[E(1, { is_default: true }), E(2)]} value={1} onChange={onChange} />);
    const select = screen.getByLabelText("Issuing company");
    expect(select).toHaveValue("1");
    expect(screen.getByRole("option", { name: /Entity 1 Ltd.*default/ })).toBeInTheDocument();
    fireEvent.change(select, { target: { value: "2" } });
    expect(onChange).toHaveBeenCalledWith(2);
  });
});

describe("DraftSellerEntityCard", () => {
  it("is hidden with one entity", async () => {
    mockListLegalEntities.mockResolvedValue({ items: [E(1, { is_default: true })] });
    const { container } = render(<DraftSellerEntityCard invoice={{ id: 9, status: "draft", seller_entity_id: 1 }} />);
    await waitFor(() => expect(mockListLegalEntities).toHaveBeenCalled());
    expect(container).toBeEmptyDOMElement();
  });

  it("is hidden once the invoice is issued", async () => {
    mockListLegalEntities.mockResolvedValue({ items: [E(1, { is_default: true }), E(2)] });
    const { container } = render(<DraftSellerEntityCard invoice={{ id: 9, status: "sent", seller_entity_id: 1 }} />);
    await waitFor(() => expect(mockListLegalEntities).toHaveBeenCalled());
    expect(container).toBeEmptyDOMElement();
  });

  it("shows the invoice's current entity and sends the new one on save", async () => {
    mockListLegalEntities.mockResolvedValue({ items: [E(1, { is_default: true }), E(2)] });
    const onSaved = vi.fn();
    render(<DraftSellerEntityCard invoice={{ id: 9, status: "draft", seller_entity_id: 2 }} onSaved={onSaved} />);
    const select = await screen.findByLabelText("Issuing company");
    expect(select).toHaveValue("2");
    const save = screen.getByRole("button", { name: /save issuing company/i });
    expect(save).toBeDisabled();
    fireEvent.change(select, { target: { value: "1" } });
    fireEvent.click(save);
    await waitFor(() => expect(mockUpdate).toHaveBeenCalledWith(9, { seller_entity_id: 1 }));
    await waitFor(() => expect(onSaved).toHaveBeenCalled());
  });

  it("shows the server's refusal", async () => {
    mockListLegalEntities.mockResolvedValue({ items: [E(1, { is_default: true }), E(2)] });
    mockUpdate.mockRejectedValue({ detail: "Only draft invoices can be edited" });
    render(<DraftSellerEntityCard invoice={{ id: 9, status: "draft", seller_entity_id: 1 }} />);
    fireEvent.change(await screen.findByLabelText("Issuing company"), { target: { value: "2" } });
    fireEvent.click(screen.getByRole("button", { name: /save issuing company/i }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Only draft invoices can be edited");
  });
});
