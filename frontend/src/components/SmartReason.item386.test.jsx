import { cleanup, createEvent, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { useState } from "react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

vi.mock("../service/reasonHelpService", () => ({ getReasonHelp: vi.fn() }));
import { getReasonHelp } from "../service/reasonHelpService";
import { REASON_HEADER, forgetReason, reasonHeader } from "../service/reasonNote";
import DecisionReasonDialog from "./DecisionReasonDialog";
import SmartReason from "./SmartReason";

const TEXT = "Checked: credit note CN-1, GBP 100.00. Looks routine.";
const sent = (reason) => reasonHeader("POST", { reason })[REASON_HEADER];
function Box() {
  const [v, setV] = useState("");
  return <div><textarea aria-label="Reason" value={v} onChange={(e) => setV(e.target.value)} /><SmartReason ask={{ action: "approve", type: "credit_note", ids: [1] }} value={v} onPick={setV} /></div>;
}
const open = async () => { render(<Box />); await screen.findByTestId("smart-reason"); return screen.getByLabelText("Reason"); };
const use = () => fireEvent.click(screen.getByRole("button", { name: "Use this reason" }));
const type = (box, value) => fireEvent.change(box, { target: { value } });
const press = (box, init) => { const e = createEvent.keyDown(box, init); fireEvent(box, e); return e.defaultPrevented; };
beforeEach(() => { getReasonHelp.mockReset().mockResolvedValue({ suggestion: TEXT, token: "tok.sig", recent: ["Agreed on the phone", "Checked the log", "A fourth one"] }); forgetReason(); });
afterEach(cleanup);

it("386: the box starts empty with a placeholder and at most three suggestions, each with Use", async () => {
  const box = await open();
  expect(box).toHaveValue("");
  expect(box.placeholder).toMatch(/Type your reason/);
  expect(screen.getAllByRole("listitem")).toHaveLength(3);
  expect(screen.getAllByText("Use")).toHaveLength(3);
  expect(screen.queryByRole("button", { name: "Undo" })).toBeNull();
});

it("386: Use fills the box, and Undo gives back exactly what was typed before, also after later edits", async () => {
  const box = await open();
  type(box, "my own start ");
  expect(screen.queryByRole("listitem")).toBeNull();                          // typing hides the suggestions
  fireEvent.click(screen.getByRole("button", { name: "Show suggestions" }));
  use();
  expect(box).toHaveValue(TEXT);
  type(box, `${TEXT} And called.`);
  fireEvent.click(screen.getByRole("button", { name: "Undo" }));
  expect(box).toHaveValue("my own start ");
  expect(sent("my own start")).toBe("tok.sig.0");                             // typed again
});

it("386: Clear empties the box and shows the suggestions again", async () => {
  const box = await open();
  use();
  expect(box).toHaveFocus();
  fireEvent.click(screen.getByRole("button", { name: "Clear the reason" }));
  expect(box).toHaveValue("");
  expect(screen.getAllByRole("listitem")).toHaveLength(3);
});

it("386: Tab in the empty box takes the first suggestion, and moves on as always once there is text", async () => {
  const box = await open();
  expect(press(box, { key: "Tab", shiftKey: true })).toBe(false);
  expect(press(box, { key: "Tab" })).toBe(true);
  expect(box).toHaveValue(TEXT);
  expect(press(box, { key: "Tab" })).toBe(false);
});

it("386: Ctrl+Z undoes the fill; text typed later is left to the browser first", async () => {
  const box = await open();
  use();
  type(box, `${TEXT}!`);
  expect(press(box, { key: "z", ctrlKey: true })).toBe(false);
  type(box, TEXT);
  expect(press(box, { key: "z", ctrlKey: true })).toBe(true);
  expect(box).toHaveValue("");
});

it("386: the note says suggested or typed: as-is, edited, and typed after everything was removed", async () => {
  const box = await open();
  use();
  expect(sent(TEXT)).toBe("tok.sig.1");
  type(box, `${TEXT} And called.`);
  expect(sent(`${TEXT} And called.`)).toBe("tok.sig.1");
  type(box, "");
  type(box, "My own words here");
  expect(sent("My own words here")).toBe("tok.sig.0");
});

it("386: approving with an empty or short reason is impossible", async () => {
  const onConfirm = vi.fn();
  render(<DecisionReasonDialog title="Approve?" confirmLabel="Approve refund" help={{ action: "approve", type: "refund", ids: [1] }} onConfirm={onConfirm} onClose={() => {}} />);
  await waitFor(() => expect(screen.getByTestId("smart-reason")).toBeInTheDocument());
  const go = screen.getByRole("button", { name: "Approve refund" });
  expect(go).toBeDisabled();
  type(screen.getByRole("textbox"), "too short");
  expect(go).toBeDisabled();
  type(screen.getByRole("textbox"), "long enough");
  expect(go).toBeEnabled();
});

it("395: after Use the collapsed row starts with Used, and drops it once the words are changed", async () => {
  const box = await open();
  use();
  const row = screen.getByRole("status").parentElement;
  expect(row).toHaveTextContent(/^Used ✓ ?Undo ?ClearShow suggestions$/);
  expect(screen.queryByRole("listitem")).toBeNull();
  type(box, `${TEXT} And called.`);
  expect(screen.queryByRole("status")).toBeNull();
  expect(screen.getByRole("button", { name: "Undo" })).toBeInTheDocument();
});
