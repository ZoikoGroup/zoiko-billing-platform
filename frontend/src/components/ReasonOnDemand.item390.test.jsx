import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

const TEXT = "The effective date is no longer right.";
vi.mock("../service/reasonHelpService", () => ({ getReasonHelp: vi.fn(async () => ({ suggestion: "The effective date is no longer right.", token: "t.s", recent: [] })) }));
import { getReasonHelp } from "../service/reasonHelpService";
import ReasonOnDemand from "./ReasonOnDemand";

const onConfirm = vi.fn();
const show = (props = {}) => render(<ReasonOnDemand action="Cancel the request" confirm="Confirm cancel" keep="Keep the request" label="Why cancel it"
  ask={{ action: "cancel", type: "regime_migration", ids: [1] }} onConfirm={onConfirm} {...props} />);
const button = (name) => screen.getByRole("button", { name });
beforeEach(() => { onConfirm.mockReset().mockResolvedValue(true); getReasonHelp.mockClear(); });
afterEach(cleanup);

it("390: only the button shows until it is clicked; then the box, its suggestion and both buttons", async () => {
  show();
  expect(screen.getAllByRole("button")).toHaveLength(1);
  expect(screen.queryByRole("textbox")).toBeNull();
  expect(getReasonHelp).not.toHaveBeenCalled();
  fireEvent.click(button("Cancel the request"));
  expect(screen.getByRole("textbox")).toHaveFocus();
  expect(screen.getByRole("textbox")).toHaveValue("");
  expect(await screen.findByText(TEXT)).toBeInTheDocument();
  expect(button("Confirm cancel")).toBeDisabled();
  expect(onConfirm).not.toHaveBeenCalled();
  fireEvent.click(button("Use this reason"));
  fireEvent.click(button("Confirm cancel"));
  await waitFor(() => expect(onConfirm).toHaveBeenCalledWith(TEXT));
  await waitFor(() => expect(screen.queryByRole("textbox")).toBeNull());
});

it("390: Keep the request and Esc close the box, drop the words and give the keyboard back to the button", () => {
  show();
  fireEvent.click(button("Cancel the request"));
  fireEvent.change(screen.getByRole("textbox"), { target: { value: "Something typed" } });
  fireEvent.click(button("Keep the request"));
  expect(button("Cancel the request")).toHaveFocus();
  fireEvent.click(button("Cancel the request"));
  expect(screen.getByRole("textbox")).toHaveValue("");
  fireEvent.keyDown(screen.getByRole("textbox"), { key: "Escape" });
  expect(screen.queryByRole("textbox")).toBeNull();
  expect(onConfirm).not.toHaveBeenCalled();
});

it("390: an optional reason may stay empty, a short one may not", () => {
  show({ optional: true });
  fireEvent.click(button("Cancel the request"));
  expect(button("Confirm cancel")).toBeEnabled();
  fireEvent.change(screen.getByRole("textbox"), { target: { value: "short" } });
  expect(button("Confirm cancel")).toBeDisabled();
});

it("390: when it fails the box stays open with the words", async () => {
  onConfirm.mockResolvedValue(false);
  show({ ask: null });
  fireEvent.click(button("Cancel the request"));
  fireEvent.change(screen.getByRole("textbox"), { target: { value: "Not needed any more" } });
  fireEvent.click(button("Confirm cancel"));
  await waitFor(() => expect(button("Confirm cancel")).toBeEnabled());
  expect(screen.getByRole("textbox")).toHaveValue("Not needed any more");
  expect(getReasonHelp).not.toHaveBeenCalled();
});
