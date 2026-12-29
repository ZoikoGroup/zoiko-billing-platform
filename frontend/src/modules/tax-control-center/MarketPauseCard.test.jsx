import { beforeEach, describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";

const svc = vi.hoisted(() => ({ listMarketPauses: vi.fn(), requestMarketPause: vi.fn(), decideMarketPause: vi.fn() }));
vi.mock("./taxRegistryService", async (importOriginal) => ({ ...(await importOriginal()), ...svc, listTaxPeople: () => Promise.resolve({ items: [] }) }));
import MarketPauseCard from "./MarketPauseCard";

const reviewer = { id: 1, role: "super_admin", platform_role: "tax_reviewer" };
const publisher = { id: 2, role: "super_admin", platform_role: "tax_publisher" };
const open = { country: "GB", label: "UK", name: "UK VAT", state: "OPEN", sale_types: [], waiting: null, scheduled: [] };
const australia = { ...open, country: "AU", label: "Australia", name: "Australia GST" };
const only = (...items) => svc.listMarketPauses.mockResolvedValue({ items });
const waiting = { action: "pause", reason: "Pilot paused", requested_by: 1, requested_at: "2026-12-29T08:00:00Z", versions: [1, 2, 3, 4] };
const give = (label, text) => {
  fireEvent.change(screen.getByLabelText(/Reason/), { target: { value: text } });
  fireEvent.click(screen.getByRole("button", { name: label }));
};

describe("Pause a country (item 111)", () => {
  beforeEach(() => { vi.clearAllMocks(); });

  it("a tax reviewer asks once, with a reason", async () => {
    only(open);
    svc.requestMarketPause.mockResolvedValue({ ...open, waiting });
    render(<MarketPauseCard user={reviewer} />);
    fireEvent.click(await screen.findByRole("button", { name: "Pause UK VAT" }));
    give("Send for approval", "short");
    expect(svc.requestMarketPause).not.toHaveBeenCalled();
    give("Send for approval", "Pilot paused today");
    await waitFor(() => expect(svc.requestMarketPause).toHaveBeenCalledWith("GB", { action: "pause", reason: "Pilot paused today" }));
    expect(await screen.findByText(/Pause requested by/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Pause UK VAT" })).toBeNull();
  });

  it("a different tax publisher approves; the person who asked cannot", async () => {
    only({ ...open, waiting });
    svc.decideMarketPause.mockResolvedValue({ ...open, state: "PAUSED", paused_reason: "Pilot paused", paused_at: "2026-12-29T09:00:00Z" });
    const { unmount } = render(<MarketPauseCard user={{ ...publisher, id: 1 }} />);
    expect(await screen.findByRole("button", { name: "Approve: pause UK VAT" })).toBeDisabled();
    unmount();
    render(<MarketPauseCard user={publisher} />);
    fireEvent.click(await screen.findByRole("button", { name: "Approve: pause UK VAT" }));
    give("Approve", "Agreed with the Tax Lead");
    await waitFor(() => expect(svc.decideMarketPause).toHaveBeenCalledWith("GB", { approve: true, reason: "Agreed with the Tax Lead" }));
    expect(await screen.findByText(/Paused\. New invoices are held/)).toBeInTheDocument();
  });

  it("shows Resume when paused, and nothing when no country is open", async () => {
    only({ ...open, state: "PAUSED" });
    const { unmount } = render(<MarketPauseCard user={reviewer} />);
    expect(await screen.findByRole("button", { name: "Resume UK VAT" })).toBeInTheDocument();
    unmount();
    only();
    const { container } = render(<MarketPauseCard user={reviewer} />);
    await waitFor(() => expect(svc.listMarketPauses).toHaveBeenCalledTimes(2));
    expect(container).toBeEmptyDOMElement();
  });

  it("names the sale types that were suspended separately, and offers no Resume when that is all there is", async () => {
    const off = [{ jurisdiction: "GB", tax_type: "VAT", transaction_class: "B2B_SERVICES" }];
    only({ ...open, state: "PAUSED", suspended_separately: off });
    const { unmount } = render(<MarketPauseCard user={reviewer} />);
    expect(await screen.findByText("Suspended separately, and not reopened by Resume: Services to businesses.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Resume UK VAT" })).toBeEnabled();
    unmount();
    only({ ...open, state: "SUSPENDED", suspended_separately: off });
    render(<MarketPauseCard user={reviewer} />);
    expect(await screen.findByText(/Every sale type was suspended separately/)).toBeInTheDocument();
    expect(screen.queryByRole("button")).toBeNull();
  });

  it("each country has its own card, and pausing one leaves the other alone", async () => {
    only(australia, open);
    svc.requestMarketPause.mockResolvedValue({ ...australia, waiting });
    render(<MarketPauseCard user={reviewer} />);
    fireEvent.click(await screen.findByRole("button", { name: "Pause Australia GST" }));
    expect(screen.getByText(/suspend all Australia sale types/)).toBeInTheDocument();
    give("Send for approval", "Pilot paused today");
    await waitFor(() => expect(svc.requestMarketPause).toHaveBeenCalledWith("AU", { action: "pause", reason: "Pilot paused today" }));
    expect(await screen.findByText(/Pause requested by/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Pause Australia GST" })).toBeNull();
    expect(screen.getByRole("button", { name: "Pause UK VAT" })).toBeEnabled();
  });

  it("says so when the list can't be loaded", async () => {
    svc.listMarketPauses.mockRejectedValue(new Error("No connection"));
    render(<MarketPauseCard user={reviewer} />);
    expect(await screen.findByText("No connection")).toBeInTheDocument();
  });
});
