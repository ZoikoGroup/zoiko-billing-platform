import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { useState } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

// Smart round 2: launching a country and its pilot (items 237, 238, 240, 242, 243, 244 and 246). Nothing here decides by itself.
const s = vi.hoisted(() => Object.fromEntries(["getGateFill", "getDraftAll", "draftAll", "listManifests", "getManifest", "uploadManifest", "decideManifest",
  "getCountryProgress", "getDrills", "startDrill", "stepDrill", "stopDrill", "getGoNoGo", "signGate", "exportGoNoGo"].map((k) => [k, vi.fn()])));
vi.mock("./launchService", () => s);

import CountryChecklistScreen from "./CountryChecklistScreen";
import { DraftAllModal, FillButton, FilledFrom, useGateFill } from "./GateFill";
import GoNoGo from "./GoNoGo";
import ManifestCompare from "./ManifestCompare";
import PauseDrill from "./PauseDrill";
import { apiEnum } from "./shared";

const wrap = (ui) => render(<MemoryRouter>{ui}</MemoryRouter>);
beforeEach(() => { vi.clearAllMocks(); });
afterEach(cleanup);

const G1 = "LEGAL_AUTHORITY_AND_USAGE_RIGHTS", G2 = "SOURCE_PROVENANCE_AND_FRESHNESS";
function Gates() {
  const [gates, setGates] = useState({ [G1]: { status: "", evidence_ref: "" }, [G2]: { status: "", evidence_ref: "" } });
  const fill = useGateFill({ jurisdiction_id: "3", tax_type_id: "4", transaction_class: "DOMESTIC_SERVICES", mode: "CALCULATE" });
  return (
    <>
      <FillButton fill={fill} gates={gates} onChange={setGates} wanted={[G1, G2]}>Fill</FillButton>
      {[G1, G2].map((k) => (
        <div key={k} data-testid={k}>
          <input aria-label={k} value={gates[k].evidence_ref} onChange={(e) => setGates((g) => ({ ...g, [k]: { ...g[k], evidence_ref: e.target.value } }))} />
          <FilledFrom said={fill.filled[k]} entry={gates[k]} />
        </div>
      ))}
    </>
  );
}

describe("item 237: fill gates from records", () => {
  it("fills what the records say with a link, leaves the rest empty with what is missing, and the text can be changed", async () => {
    s.getGateFill.mockResolvedValue({ gates: {
      [G1]: { status: "MET", evidence_ref: "GST Act s 9-70, revision 2", from: [{ label: "GST Act, revision 2", link: "/super-admin/tax/sources?open=2" }] },
      [G2]: { missing: "No captured source is cited by the rule pack.", from: [] } } });
    wrap(<Gates />);
    fireEvent.click(screen.getByRole("button", { name: "Fill" }));
    const one = screen.getByTestId(G1);
    await waitFor(() => expect(within(one).getByRole("textbox")).toHaveValue("GST Act s 9-70, revision 2"));
    expect(within(one).getByRole("link", { name: "GST Act, revision 2" })).toHaveAttribute("href", "/super-admin/tax/sources?open=2");
    expect(within(screen.getByTestId(G2)).getByRole("textbox")).toHaveValue("");
    expect(screen.getByTestId(G2)).toHaveTextContent("No captured source is cited by the rule pack.");
    fireEvent.change(within(one).getByRole("textbox"), { target: { value: "My own words" } });
    expect(within(one).queryByTestId("filled-from")).toBeNull();                          // no longer the record's text
  });
});

describe("item 240: draft all sale types at once", () => {
  it("shows what each draft gets, leaves out the one that exists, and creates only what is ticked", async () => {
    s.getDraftAll.mockResolvedValue({ rule_pack: { code: "AU-GST", version: 3 }, items: [
      { transaction_class: "SERVICES_B2B", label: "Services to businesses", existing: null, gates: { [G1]: { evidence_ref: "x", status: "MET" }, [G2]: { missing: "No licence is recorded." } } },
      { transaction_class: "DIGITAL_B2B", label: "Digital to businesses", existing: null, gates: {} },
      { transaction_class: "SERVICES_B2C", label: "Services to consumers", existing: { id: 9, status: "ACTIVE" }, gates: {} }] });
    s.draftAll.mockResolvedValue({ items: [{ id: 1 }] });
    const onDone = vi.fn();
    wrap(<DraftAllModal country="AU" name="Australia" onClose={() => {}} onDone={onDone} />);
    expect(await screen.findByText(/No licence is recorded\./)).toBeInTheDocument();
    expect(screen.getByRole("checkbox", { name: "Services to consumers" })).toBeDisabled();
    fireEvent.click(screen.getByRole("checkbox", { name: "Digital to businesses" }));
    expect(s.draftAll).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "Create 1 draft" }));
    await waitFor(() => expect(s.draftAll).toHaveBeenCalledWith("AU", [apiEnum("SERVICES_B2B")]));
    expect(onDone).toHaveBeenCalled();
  });
});

describe("item 238: compare with a manifest", () => {
  const M = { id: 4, filename: "au.csv", uploaded_by: "Ann", uploaded_at: "2026-12-29T10:00:00Z", state: "waiting", counts: { match: 1, mismatch: 1, missing: 1 },
    rows: [{ reference: "R1", file: "a.pdf", result: "match" }, { reference: "R2", result: "mismatch", note: "Another hash" }, { reference: "R3", result: "missing" }] };
  it("shows each result; the uploader can't confirm, somebody else can", async () => {
    s.listManifests.mockResolvedValue({ items: [M] });
    s.uploadManifest.mockResolvedValue({ ...M, can_decide: false, reason_if_not: "You uploaded it, so somebody else confirms it." });
    wrap(<ManifestCompare onClose={() => {}} />);
    fireEvent.change(screen.getByLabelText("Manifest CSV"), { target: { files: [new File(["x"], "au.csv", { type: "text/csv" })] } });
    const box = await screen.findByTestId("manifest-result");
    for (const w of ["Match", "Different", "Not captured", "You uploaded it, so somebody else confirms it."]) expect(within(box).getByText(w)).toBeInTheDocument();
    expect(within(box).queryByRole("button", { name: "Confirm the comparison" })).toBeNull();
    s.getManifest.mockResolvedValue({ ...M, can_decide: true });
    s.decideManifest.mockResolvedValue({ ...M, state: "confirmed", decided_by: "Bo", decided_at: "2026-12-30T10:00:00Z" });
    fireEvent.click(screen.getByRole("button", { name: "au.csv" }));
    fireEvent.click(await screen.findByRole("button", { name: "Confirm the comparison" }));
    await waitFor(() => expect(s.decideManifest).toHaveBeenCalledWith(4, true));
    expect(await screen.findByText(/Confirmed by Bo/)).toBeInTheDocument();
  });
});

describe("item 242: the launch checklist", () => {
  it("shows each step with its state, who did it and the next button, for the chosen country", async () => {
    const steps = [{ key: "sources", title: "Sources captured", state: "done", owner: "Source Researcher", done_by: [{ text: "GST Act", by: "Ann", at: "2026-12-01T10:00:00Z" }] },
      { key: "pack", title: "Rule pack published", state: "waiting", owner: "Tax Publisher", action: { text: "Approve the pack", link: "/super-admin/tax/rule-packs", label: "Open", waits_for: "Bo" } }];
    s.getCountryProgress.mockResolvedValue({ items: [{ country: "AU", name: "Australia", done: 1, total: 2, next: "pack", steps }, { country: "GB", name: "United Kingdom", done: 2, total: 2, steps: [steps[0]] }] });
    wrap(<CountryChecklistScreen />);
    expect(await screen.findByTestId("check-pack")).toHaveTextContent("Next: Approve the pack (waits for Bo)");
    expect(screen.getByRole("link", { name: /Open/ })).toHaveAttribute("href", "/super-admin/tax/rule-packs");
    fireEvent.click(screen.getByRole("button", { name: /United Kingdom/ }));
    await waitFor(() => expect(screen.queryByTestId("check-pack")).toBeNull());
  });
});

describe("items 243 and 244: the go/no-go record", () => {
  const gate = (over) => ({ key: "a", label: "Rule pack", owner_role: "Tax Lead", state: "unsigned", done: true, can_sign: true, fingerprint: "f1", link: "/super-admin/tax/rule-packs", ...over });
  const data = (over) => ({ decision: "NO-GO", why: "2 gates are open.", gates: [gate(), gate({ key: "b", label: "Backups", done: false, can_sign: false, reason_if_not: "You made this evidence.", who_can_sign: ["Bo"] })], ...over });
  it("shows the worked-out decision, says who can sign, and signs with a reason", async () => {
    s.getGoNoGo.mockResolvedValue(data());
    s.signGate.mockResolvedValue(data({ decision: "CONDITIONAL GO", why: "One gate is not signed." }));
    wrap(<GoNoGo country="AU" />);
    expect(await screen.findByTestId("decision")).toHaveTextContent("NO-GO2 gates are open.");
    expect(screen.getByTestId("go-b")).toHaveTextContent("You made this evidence. It can be signed by Bo.");
    expect(within(screen.getByTestId("go-b")).queryByRole("button")).toBeNull();
    fireEvent.click(within(screen.getByTestId("go-a")).getByRole("button", { name: /Sign off/ }));
    const dialog = await screen.findByRole("dialog");
    fireEvent.change(within(dialog).getByLabelText("Decision"), { target: { value: "GO" } });
    fireEvent.change(within(dialog).getByLabelText("Reason"), { target: { value: "Checked the published pack." } });
    fireEvent.click(within(dialog).getByRole("button", { name: "Sign" }));
    await waitFor(() => expect(s.signGate).toHaveBeenCalledWith("AU", "a", { decision: "GO", reason: "Checked the published pack.", evidence_link: "/super-admin/tax/rule-packs", fingerprint: "f1" }));
    expect(await screen.findByText("CONDITIONAL GO")).toBeInTheDocument();
  });
  it("an open gate can only be signed NO-GO", async () => {
    s.getGoNoGo.mockResolvedValue(data({ gates: [gate({ done: false, state: "open" })] }));
    wrap(<GoNoGo country="AU" />);
    fireEvent.click(await screen.findByRole("button", { name: /Sign off/ }));
    const options = within(await screen.findByRole("dialog")).getAllByRole("option").map((o) => o.textContent);
    expect(options).toContain("NO-GO"); expect(options).not.toContain("GO");
  });
});

describe("item 246: the pause rehearsal", () => {
  const drill = (over) => ({ id: 2, organization: "Test AU Pty Ltd", state: "open", next: "checked_refused", can_do_next: true, log: [{ label: "Pause asked for", by: "Ann", at: "2026-12-30T10:00:00Z" }], ...over });
  it("runs the next step, and tells the other person when it isn't theirs", async () => {
    s.getDrills.mockResolvedValue({ organizations: [], items: [drill()] });
    s.stepDrill.mockResolvedValue(drill({ next: "resume_requested" }));
    const { unmount } = wrap(<PauseDrill country="AU" roles={["tax_publisher"]} />);
    fireEvent.click(await screen.findByRole("button", { name: "Check that new invoices are refused" }));
    await waitFor(() => expect(s.stepDrill).toHaveBeenCalledWith(2, "checked_refused", {}));
    unmount();
    s.getDrills.mockResolvedValue({ organizations: [], items: [drill({ next: "pause_approved", can_do_next: false, reason_if_not: "A second person approves the pause." })] });
    wrap(<PauseDrill country="AU" roles={["tax_publisher"]} />);
    expect(await screen.findByText(/A second person approves the pause\./)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Pause the test organization" })).toBeNull();
  });
  it("says who can start one when this person can't", async () => {
    s.getDrills.mockResolvedValue({ organizations: [], items: [] });
    wrap(<PauseDrill country="AU" roles={["tax_publisher"]} />);
    expect(await screen.findByText("No rehearsal has been started. A Tax Reviewer can start one.")).toBeInTheDocument();
  });
});
