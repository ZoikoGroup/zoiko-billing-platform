import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
const m = vi.hoisted(() => ({ record: vi.fn() }));
vi.mock("./smartHelpService", () => ({ recordNumberCheck: (...a) => m.record(...a) }));
import NumberCheck from "./NumberCheck";

// Item 245: what a person saw at HMRC or ABN Lookup, with a file. The app looks nothing up.
beforeEach(() => { vi.clearAllMocks(); m.record.mockResolvedValue({}); });
afterEach(cleanup);
const REG = { id: 5, country_code: "AU", registration_number: "51824753556", check_state: null };

it("needs a result and a file, then saves what the page showed", async () => {
  const done = vi.fn();
  render(<NumberCheck registration={REG} canRecord onDone={done} />);
  expect(screen.getByTestId("number-check-5")).toHaveTextContent("No check at ABN Lookup is recorded.");
  fireEvent.click(screen.getByRole("button", { name: "Record a check" }));
  const d = await screen.findByRole("dialog");
  fireEvent.change(within(d).getByLabelText(/What the page showed/), { target: { value: "valid" } });
  fireEvent.change(within(d).getByLabelText(/Name shown/), { target: { value: "Test AU Pty Ltd" } });
  fireEvent.submit(d.querySelector("form") || d);
  if (!m.record.mock.calls.length) fireEvent.click(within(d).getByRole("button", { name: "Save the check" }));
  expect(await within(d).findByText("Add a screenshot or a PDF of the page.")).toBeInTheDocument();
  expect(m.record).not.toHaveBeenCalled();
  const file = new File(["%PDF"], "abn.pdf", { type: "application/pdf" });
  fireEvent.change(within(d).getByLabelText(/Screenshot or PDF/), { target: { files: [file] } });
  fireEvent.click(within(d).getByRole("button", { name: "Save the check" }));
  await waitFor(() => expect(m.record).toHaveBeenCalledWith(5, expect.objectContaining({ result: "valid", name: "Test AU Pty Ltd", file })));
  expect(done).toHaveBeenCalled();
});
it("shows the recorded check, and nothing for a country without a checker", () => {
  const { rerender } = render(<NumberCheck registration={{ ...REG, number_check: { place: "ABN Lookup", checked_on: "2026-12-29", result: "valid", name: "Test AU Pty Ltd", filename: "abn.pdf" } }} canRecord={false} onDone={() => {}} />);
  expect(screen.getByTestId("number-check-5")).toHaveTextContent("Checked at ABN Lookup on 29 Dec 2026: the number is valid, Test AU Pty Ltd. File: abn.pdf");
  expect(screen.queryByRole("button")).toBeNull();
  rerender(<NumberCheck registration={{ ...REG, country_code: "FR" }} canRecord onDone={() => {}} />);
  expect(screen.queryByTestId("number-check-5")).toBeNull();
});
it("item 326: a new registration that waits can be checked; the waiting check has its own line, and stays as history", () => {
  const look = { place: "ABN Lookup", checked_on: "2026-12-29", result: "valid", name: "Test AU Pty Ltd", filename: "abn.pdf" };
  const show = (r) => <NumberCheck registration={{ ...REG, ...r }} canRecord onDone={() => {}} />;
  const { rerender } = render(show({ status: "PENDING", check_state: "pending" }));
  expect(screen.getByRole("button", { name: "Record a check" })).toBeInTheDocument();
  rerender(show({ status: "PENDING", check_state: "pending", number_check_beside: { ...look, state: "waiting" } }));
  expect(screen.getByTestId("number-check-5")).toHaveTextContent("Looked up at ABN Lookup on 29 Dec 2026: the number is valid, Test AU Pty Ltd. File: abn.pdf This check waits for your Finance Approver, separately from the registration.");
  expect(screen.queryByRole("button")).toBeNull();
  rerender(show({ status: "PENDING", check_state: "rejected", number_check_beside: { ...look, state: "registration_rejected" } }));
  expect(screen.getByTestId("number-check-5")).toHaveTextContent("kept as history");
  expect(screen.queryByRole("button")).toBeNull();
  rerender(show({ status: "ACTIVE", check_state: "pending" }));
  expect(screen.queryByRole("button")).toBeNull();
});
