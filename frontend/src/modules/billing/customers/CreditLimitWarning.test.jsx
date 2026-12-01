import { describe, it, expect, vi, afterEach } from "vitest";
import { cleanup, render, screen, waitFor } from "@testing-library/react";

const m = vi.hoisted(() => ({ creditCheck: vi.fn() }));
vi.mock("../../../service/billingService", () => ({ customerApi: { creditCheck: (...a) => m.creditCheck(...a) } }));

import CreditLimitWarning from "./CreditLimitWarning";

afterEach(() => { cleanup(); vi.clearAllMocks(); });

describe("CreditLimitWarning", () => {
  it("warns but lets the admin proceed when blocking is off", async () => {
    m.creditCheck.mockResolvedValue({ over_limit: true, block: false, message: "Acme would owe 600.00 USD, over their credit limit of 500.00 USD." });
    render(<CreditLimitWarning customerId={7} amount={200} currency="USD" />);
    expect(await screen.findByRole("alert")).toHaveTextContent("You can still save this invoice.");
    expect(m.creditCheck).toHaveBeenCalledWith(7, 200, "USD");
  });

  it("says issuing is blocked when the Customer Setting is on", async () => {
    m.creditCheck.mockResolvedValue({ over_limit: true, block: true, message: "Over." });
    render(<CreditLimitWarning customerId={7} amount={900} currency="USD" />);
    expect(await screen.findByRole("alert")).toHaveTextContent("cannot be issued");
  });

  it("renders nothing within the limit or with no limit", async () => {
    m.creditCheck.mockResolvedValue({ over_limit: false, has_limit: false });
    render(<CreditLimitWarning customerId={7} amount={10} currency="USD" />);
    await waitFor(() => expect(m.creditCheck).toHaveBeenCalled());
    expect(screen.queryByRole("alert")).toBeNull();
  });
});
