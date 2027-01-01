import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { useState } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("../service/reasonHelpService", () => ({ getReasonHelp: vi.fn() }));
import { getReasonHelp } from "../service/reasonHelpService";
import { REASON_HEADER, forgetReason, reasonHeader } from "../service/reasonNote";
import DecisionDialog from "../modules/approvals/DecisionDialog";
import DecisionReasonDialog from "./DecisionReasonDialog";
import SmartReason from "./SmartReason";

const TEXT = "Checked: credit note CN-1, GBP 100.00. Looks routine.";
const HELP = { suggestion: TEXT, token: "tok.sig", recent: ["Agreed on the phone", "Checked the delivery log"] };
const ASK = { action: "approve", type: "credit_note", ids: [1] };
const sent = (reason) => reasonHeader("POST", { reason })[REASON_HEADER];

function Box({ onSubmit }) {
  const [v, setV] = useState("");
  return (
    <form onSubmit={(e) => { e.preventDefault(); onSubmit(v); }}>
      <textarea aria-label="Reason" value={v} onChange={(e) => setV(e.target.value)} />
      <SmartReason ask={ASK} value={v} onPick={setV} />
      <button type="submit">Approve</button>
    </form>
  );
}

beforeEach(() => { getReasonHelp.mockReset().mockResolvedValue(HELP); forgetReason(); });
afterEach(cleanup);

describe("item 328: suggested reasons", () => {
  it("leaves the box empty, fills it on one click, and submits nothing by itself", async () => {
    const submit = vi.fn();
    render(<Box onSubmit={submit} />);
    const use = await screen.findByRole("button", { name: "Use this reason" });
    expect(screen.getByLabelText("Reason")).toHaveValue("");
    fireEvent.click(use);
    expect(screen.getByLabelText("Reason")).toHaveValue(TEXT);
    fireEvent.click(screen.getByRole("button", { name: "Show suggestions" }));
    fireEvent.click(screen.getByRole("button", { name: "Use: Agreed on the phone" }));
    expect(screen.getByLabelText("Reason")).toHaveValue("Agreed on the phone");
    expect(submit).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "Approve" }));
    expect(submit).toHaveBeenCalledWith("Agreed on the phone");
  });

  it("tells the server that the suggestion was picked, edited or left alone", async () => {
    render(<Box onSubmit={() => {}} />);
    const box = screen.getByLabelText("Reason");
    fireEvent.click(await screen.findByRole("button", { name: "Use this reason" }));
    expect(sent(TEXT)).toBe("tok.sig.1");
    fireEvent.change(box, { target: { value: `${TEXT} And called.` } });
    expect(sent(`${TEXT} And called.`)).toBe("tok.sig.1");
    fireEvent.change(box, { target: { value: "" } });
    fireEvent.change(box, { target: { value: "My own words here" } });
    expect(sent("My own words here")).toBe("tok.sig.0");
    expect(sent("Another request's reason")).toBeUndefined();
    expect(reasonHeader("GET", { reason: "My own words here" })).toEqual({});
  });

  it("offers nothing for a rejection, and sends no note with it", async () => {
    const item = { ...ASK, id: 1, title: "Credit note CN-1", can_decide: true };
    render(<DecisionDialog item={item} mode="reject" onCancel={() => {}} onSubmit={() => {}} />);
    fireEvent.change(screen.getByLabelText(/^Reason/), { target: { value: "The amount is wrong" } });
    expect(getReasonHelp).not.toHaveBeenCalled();
    expect(screen.queryByTestId("smart-reason")).toBeNull();
    expect(sent("The amount is wrong")).toBeUndefined();
  });

  it("works in both decision dialogs", async () => {
    const onSubmit = vi.fn(), onConfirm = vi.fn();
    render(<DecisionDialog item={{ id: 1, type: "credit_note", title: "Credit note CN-1" }} mode="approve" onCancel={() => {}} onSubmit={onSubmit} />);
    fireEvent.click(await screen.findByRole("button", { name: "Use this reason" }));
    expect(onSubmit).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "Approve" }));
    expect(onSubmit).toHaveBeenCalledWith(expect.objectContaining({ reason: TEXT }));
    cleanup();
    render(<DecisionReasonDialog title="Approve?" confirmLabel="Approve refund" help={ASK} onConfirm={onConfirm} onClose={() => {}} />);
    fireEvent.click(await screen.findByRole("button", { name: "Use this reason" }));
    expect(onConfirm).not.toHaveBeenCalled();
  });

  it("never stands in the way: when the server has no answer, the box works as before", async () => {
    getReasonHelp.mockRejectedValue(new Error("404"));
    render(<Box onSubmit={() => {}} />);
    await waitFor(() => expect(getReasonHelp).toHaveBeenCalled());
    fireEvent.change(screen.getByLabelText("Reason"), { target: { value: "Typed by hand" } });
    expect(screen.queryByTestId("smart-reason")).toBeNull();
    expect(sent("Typed by hand")).toBeUndefined();
  });
});
