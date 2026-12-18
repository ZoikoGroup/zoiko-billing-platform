import { describe, it, expect, vi } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";

vi.mock("../service/approvalsService", () => ({ getDateRedirect: vi.fn() }));
import MovedDateNote from "./MovedDateNote";
import { getDateRedirect } from "../service/approvalsService";

describe("MovedDateNote", () => {
  it("shows the date the person asked for when a closed month moved the document", async () => {
    getDateRedirect.mockResolvedValue({ redirect: { message: "You dated this 05 Nov 2026. That month was closed, so it was dated 01 Dec 2026." } });
    render(<MovedDateNote type="credit_note" id={4} />);
    expect(await screen.findByTestId("moved-date-note")).toHaveTextContent("05 Nov 2026");
    expect(getDateRedirect).toHaveBeenCalledWith("credit_note", 4);
  });
  it("shows nothing when nothing moved, or the lookup fails", async () => {
    getDateRedirect.mockResolvedValueOnce({ redirect: null });
    const { container, rerender } = render(<MovedDateNote type="invoice" id={1} />);
    await waitFor(() => expect(getDateRedirect).toHaveBeenCalled());
    expect(container).toBeEmptyDOMElement();
    getDateRedirect.mockRejectedValueOnce(new Error("x"));
    rerender(<MovedDateNote type="invoice" id={2} />);
    await waitFor(() => expect(getDateRedirect).toHaveBeenCalledTimes(2));
    expect(container).toBeEmptyDOMElement();
  });
});
