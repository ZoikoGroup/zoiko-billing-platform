import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";

// Items 324 to 327: the registration's own date, replacing its certificate, advice before a decision, and the name as HMRC shows it.
const svc = vi.hoisted(() => ({ replaceCertificate: vi.fn(), getCertificateFile: vi.fn(), listLegalEntities: vi.fn(), applyCheckedName: vi.fn(), recordNumberCheck: vi.fn() }));
vi.mock("./governanceService", async (original) => ({ ...(await original()), ...svc }));
vi.mock("./smartHelpService", async (original) => ({ ...(await original()), recordNumberCheck: svc.recordNumberCheck, getIssuingCompany: () => Promise.resolve(null) }));
import { Advice } from "../approvals/advice";
import DecisionDialog from "../approvals/DecisionDialog";
import ReviewDrawer from "../approvals/ReviewDrawer";
import { EntitiesScreen } from "./EntityScreens";
import NumberCheck from "./NumberCheck";
import RegistrationCertificate from "./RegistrationCertificate";
import { effectiveDateLabel, looksLikeCheckDay } from "./registrationDate";

beforeEach(() => vi.clearAllMocks());
afterEach(cleanup);
const PDF = new File(["%PDF-1.4"], "new.pdf", { type: "application/pdf" });

describe("324: the effective date", () => {
  it("names the certificate of the country", () => {
    expect(effectiveDateLabel("GB")).toBe("Effective date of registration (from the VAT certificate)");
    expect(effectiveDateLabel("AU")).toContain("GST registration notice");
    expect(effectiveDateLabel("")).toContain("registration certificate");
  });
  it("recognises the day of a check, recorded or waiting, and today", () => {
    const regs = [{ number_check: { checked_on: "2026-12-20" } }, { pending_changes: { verification_response: { checked_on: "2026-12-21" } } }, {}];
    expect(["2026-12-20", "2026-12-21", "2026-12-30", "2024-04-01", ""].map((d) => looksLikeCheckDay(d, regs, "2026-12-30"))).toEqual([true, true, true, false, false]);
  });
  it("says so when a check is recorded on the registration's own start day", () => {
    render(<NumberCheck registration={{ id: 3, country_code: "GB", registration_number: "GB1", valid_from: "2026-12-20" }} canRecord onDone={() => {}} />);
    fireEvent.click(screen.getByRole("button", { name: "Record a check" }));
    expect(screen.queryByText(/looks like the date you checked/)).toBeNull();
    fireEvent.change(screen.getByLabelText(/Day of the check/), { target: { value: "2026-12-20" } });
    expect(screen.getByText(/This looks like the date you checked the number, not the registration date/)).toBeInTheDocument();
  });
});

describe("325: replace the certificate", () => {
  const FILES = [{ version: 1, filename: "old.pdf", current: false, added_by: 2, added_at: "2026-12-01T10:00:00Z", reason: null },
    { version: 2, filename: "now.pdf", current: true, added_by: 2, added_at: "2026-12-05T10:00:00Z", reason: "The first scan was cut off" }];
  const show = (props) => render(<RegistrationCertificate registration={{ id: 5, certificates: FILES }} nameOf={() => "Sam"} onDone={() => {}} {...props} />);

  it("needs a file and a reason, then sends both", async () => {
    const onDone = vi.fn();
    svc.replaceCertificate.mockResolvedValue({});
    show({ canReplace: true, onDone });
    fireEvent.click(screen.getByRole("button", { name: "Replace certificate" }));
    const d = screen.getByRole("dialog");
    fireEvent.change(within(d).getByLabelText(/New certificate/), { target: { files: [PDF] } });
    fireEvent.change(within(d).getByLabelText(/Reason/), { target: { value: "short" } });
    fireEvent.submit(d.querySelector("form") || d);
    expect(await within(d).findByText(/at least 10 characters\.$/)).toBeInTheDocument();
    expect(svc.replaceCertificate).not.toHaveBeenCalled();
    fireEvent.change(within(d).getByLabelText(/Reason/), { target: { value: "The scan was cut off" } });
    fireEvent.submit(d.querySelector("form") || d);
    await waitFor(() => expect(svc.replaceCertificate).toHaveBeenCalledWith(5, PDF, "The scan was cut off"));
    await waitFor(() => expect(onDone).toHaveBeenCalled());
  });

  it("keeps the earlier file in reach, and only people who may change it see Replace", async () => {
    svc.getCertificateFile.mockResolvedValue(new Blob(["x"], { type: "application/pdf" }));
    globalThis.URL.createObjectURL = vi.fn(() => "blob:x");
    globalThis.URL.revokeObjectURL = vi.fn();
    show({ canReplace: false });
    expect(screen.queryByRole("button", { name: "Replace certificate" })).toBeNull();
    expect(screen.getByText("1 earlier file")).toBeInTheDocument();
    fireEvent.click(screen.getByText(/old\.pdf/));
    await waitFor(() => expect(svc.getCertificateFile).toHaveBeenCalledWith(5, 1));
  });
});

describe("326: advice on the Finance Approver's card", () => {
  const item = { key: "registration:4", type: "registration", id: 4, title: "Change to a tax registration", can_decide: true, diff: [], reason_min: 10,
    advice: { routine: false, flags: [{ key: "number_check", text: "No number check recorded yet" }] } };
  it("shows before the decision and never disables it", () => {
    render(<MemoryRouter><ReviewDrawer item={item} onClose={() => {}} onDecide={() => {}} /></MemoryRouter>);
    expect(screen.getByTestId("advice")).toHaveTextContent("No number check recorded yet");
    expect(screen.getByRole("button", { name: /Approve/ })).toBeEnabled();
    cleanup();
    render(<DecisionDialog item={item} mode="approve" onClose={() => {}} onCancel={() => {}} onConfirm={() => {}} />);
    expect(screen.getByTestId("advice")).toHaveTextContent("No number check recorded yet");
  });
  it("shows nothing when there is nothing to say", () => {
    const { container } = render(<Advice item={{ ...item, advice: null }} />);
    expect(container).toBeEmptyDOMElement();
  });
});

describe("327: the name as HMRC shows it", () => {
  const UK = { id: 1, entity_code: "UK1", legal_name: "Fixture UK Limited", country_code: "GB", timezone: "Europe/London", tax_regime: "legacy_manual", is_default: true, is_active: true, version: 1,
    name_as_checked: { name: "FIXTURE UK LTD", place: "HMRC", checked_on: "2026-12-20" } };
  it("offers it to an Org Admin in one click", async () => {
    svc.listLegalEntities.mockResolvedValue({ items: [UK] });
    svc.applyCheckedName.mockResolvedValue({});
    render(<MemoryRouter><EntitiesScreen user={{ role: "org_admin" }} /></MemoryRouter>);
    fireEvent.click(await screen.findByRole("button", { name: "Use the name as HMRC shows it" }));
    await waitFor(() => expect(svc.applyCheckedName).toHaveBeenCalledWith(1, "FIXTURE UK LTD"));
    await waitFor(() => expect(svc.listLegalEntities.mock.calls.length).toBeGreaterThan(1));
  });
  it("shows it to others without the button, and nothing when the names agree", async () => {
    svc.listLegalEntities.mockResolvedValue({ items: [UK, { ...UK, id: 2, entity_code: "UK2", name_as_checked: null }] });
    render(<MemoryRouter><EntitiesScreen user={{ role: "billing_admin" }} /></MemoryRouter>);
    expect(await screen.findByTestId("checked-name-1")).toHaveTextContent(/HMRC shows this company as “FIXTURE UK LTD”/);
    expect(screen.queryByRole("button", { name: /Use the name/ })).toBeNull();
    expect(screen.queryByTestId("checked-name-2")).toBeNull();
  });
});
