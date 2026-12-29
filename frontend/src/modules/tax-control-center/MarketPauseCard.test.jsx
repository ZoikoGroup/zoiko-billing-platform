import { beforeEach, describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";

const svc = vi.hoisted(() => ({ getMarketPause: vi.fn(), requestMarketPause: vi.fn(), decideMarketPause: vi.fn() }));
vi.mock("./taxRegistryService", async (importOriginal) => ({ ...(await importOriginal()), ...svc, listTaxPeople: () => Promise.resolve({ items: [] }) }));
import MarketPauseCard from "./MarketPauseCard";

const reviewer = { id: 1, role: "super_admin", platform_role: "tax_reviewer" };
const publisher = { id: 2, role: "super_admin", platform_role: "tax_publisher" };
const open = { name: "UK VAT", state: "OPEN", sale_types: [], waiting: null, scheduled: [] };
const waiting = { action: "pause", reason: "Pilot paused", requested_by: 1, requested_at: "2026-12-29T08:00:00Z", versions: [1, 2, 3, 4] };
const give = (label, text) => {
  fireEvent.change(screen.getByLabelText(/Reason/), { target: { value: text } });
  fireEvent.click(screen.getByRole("button", { name: label }));
};

describe("Pause UK VAT (item 111)", () => {
  beforeEach(() => { vi.clearAllMocks(); });

  it("a tax reviewer asks once, with a reason", async () => {
    svc.getMarketPause.mockResolvedValue(open);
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
    svc.getMarketPause.mockResolvedValue({ ...open, waiting });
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

  it("shows Resume when paused, and nothing when the UK is not open", async () => {
    svc.getMarketPause.mockResolvedValue({ ...open, state: "PAUSED" });
    const { unmount } = render(<MarketPauseCard user={reviewer} />);
    expect(await screen.findByRole("button", { name: "Resume UK VAT" })).toBeInTheDocument();
    unmount();
    svc.getMarketPause.mockResolvedValue({ ...open, state: "NOT_OPEN" });
    const { container } = render(<MarketPauseCard user={reviewer} />);
    await waitFor(() => expect(svc.getMarketPause).toHaveBeenCalledTimes(2));
    expect(container).toBeEmptyDOMElement();
  });
});
