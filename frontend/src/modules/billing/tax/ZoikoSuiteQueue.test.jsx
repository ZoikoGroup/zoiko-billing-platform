import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";

vi.mock("../../../service/accountingExportService", () => ({ getZoikoSuiteQueue: vi.fn(), redriveZoikoSuiteException: vi.fn() }));
import ZoikoSuiteQueue from "./ZoikoSuiteQueue";
import { getZoikoSuiteQueue, redriveZoikoSuiteException } from "../../../service/accountingExportService";

const item = (o = {}) => ({ id: 4, source: "exception", kind: "BLOCKED", state: "BLOCKED", severity: "medium", owner: "Org Admin",
  reason: "Delivery was refused before sending.", what_to_do: "Fix the cause, then redrive it.", link: "/billing/invoices/9", reason_code: "NO_BINDING", redrivable: true, ...o });
const show = () => render(<MemoryRouter><ZoikoSuiteQueue /></MemoryRouter>);
beforeEach(() => vi.clearAllMocks());

describe("ZoikoSuite quarantine on the Exceptions screen", () => {
  it("shows nothing when the queue is empty or cannot be read", async () => {
    getZoikoSuiteQueue.mockResolvedValue({ items: [], note: "x" });
    const { container } = show();
    await waitFor(() => expect(getZoikoSuiteQueue).toHaveBeenCalled());
    expect(container).toBeEmptyDOMElement();
  });

  it("shows owner, severity, reason and a document link", async () => {
    getZoikoSuiteQueue.mockResolvedValue({ items: [item()], note: "Read only. ZoikoSuite is not connected; nothing here has been sent." });
    show();
    expect(await screen.findByText("Org Admin")).toBeInTheDocument();
    expect(screen.getByText("medium")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Open the document" })).toHaveAttribute("href", "/billing/invoices/9");
    expect(screen.getByText(/nothing here has been sent/)).toBeInTheDocument();
  });

  it("offers a redrive only for an eligible item, and needs a note", async () => {
    getZoikoSuiteQueue.mockResolvedValue({ items: [item(), item({ id: 5, kind: "CONFLICT", state: "CONFLICT", severity: "high", redrivable: false })], note: "n" });
    redriveZoikoSuiteException.mockResolvedValue({ state: "requeued" });
    show();
    expect(await screen.findAllByRole("row")).toBeTruthy();
    expect(screen.getAllByRole("button", { name: /Redrive item/ })).toHaveLength(1);
    await userEvent.click(screen.getByRole("button", { name: "Redrive item 4" }));
    const go = screen.getByRole("button", { name: "Confirm with MFA" });
    expect(go).toBeDisabled();
    await userEvent.type(screen.getByLabelText(/Why you are redriving item 4/), "binding fixed");
    await userEvent.click(go);
    await waitFor(() => expect(redriveZoikoSuiteException).toHaveBeenCalledWith(4, expect.objectContaining({ note: "binding fixed" })));
  });
});
