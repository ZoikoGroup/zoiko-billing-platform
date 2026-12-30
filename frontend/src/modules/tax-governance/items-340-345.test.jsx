import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const m = vi.hoisted(() => ({ record: vi.fn(), expected: vi.fn(), ready: vi.fn(), confirmDate: vi.fn(), address: vi.fn(), loads: vi.fn(), logo: vi.fn() }));
vi.mock("./smartHelpService", () => ({ recordNumberCheck: (...a) => m.record(...a), getExpectedCheck: (...a) => m.expected(...a),
  getReadyToInvoice: () => m.ready(), confirmRegistrationDate: (...a) => m.confirmDate(...a) }));
vi.mock("./governanceService", () => ({ applyCheckedAddress: (...a) => m.address(...a) }));
vi.mock("../../utils/logoLoads", () => ({ useLogoLoads: (url) => (url ? m.logo(url) : null), pictureLoads: (...a) => m.loads(...a) }));
import TaxBeforeIssue from "../billing/tax/tax-before-issue";
import PilotLogos from "../tax-control-center/PilotLogos";
import CheckedAddress from "./CheckedAddress";
import { dryRunText } from "./dryRun";
import { CheckForm } from "./NumberCheck";
import ReadyToInvoice from "./ReadyToInvoice";
import RegistrationDateCheck from "./RegistrationDateCheck";

beforeEach(() => { vi.clearAllMocks(); m.record.mockResolvedValue({}); m.address.mockResolvedValue({}); m.confirmDate.mockResolvedValue({}); m.logo.mockReturnValue("yes"); });
afterEach(cleanup);
const at = (node) => render(<MemoryRouter>{node}</MemoryRouter>);

describe("340: ready to invoice", () => {
  const row = (key, required, done, more = {}) => ({ key, label: key, required, done, detail: `${key} detail`, button: `Fix ${key}`, link: `/x/${key}`, ...more });
  const logo = row("logo", false, null, { logos: [{ url: "https://api.example.com/l", uploaded: true }] });
  const item = (id, ready, rows) => ({ entity_id: id, name: `Company ${id}`, ready, blockers: ready ? 0 : 1, rows });
  it("says what is left, links only open rows to where they are fixed, and opens the first company that needs something", async () => {
    m.ready.mockResolvedValue({ items: [item(1, true, [row("tax", true, true)]), item(2, false, [row("tax", true, false), row("customer", true, true), logo])] });
    at(<ReadyToInvoice />);
    const [one, two] = await screen.findAllByTestId("ready-to-invoice");
    expect([one.open, two.open]).toEqual([false, true]);
    expect(one).toHaveTextContent("Ready to send its first invoice");
    expect(two).toHaveTextContent("1 thing left before the first invoice");
    expect(within(two).getByRole("link", { name: "Fix tax" })).toHaveAttribute("href", "/x/tax");
    expect(within(two).getAllByRole("link")).toHaveLength(1);
    expect(within(two).getByTestId("ready-logo")).toHaveAttribute("data-done", "true");
    expect(within(two).queryByRole("button")).toBeNull();
  });
  it("a saved logo that does not load is not done", async () => {
    m.logo.mockReturnValue("no");
    m.ready.mockResolvedValue({ items: [item(2, false, [logo])] });
    at(<ReadyToInvoice />);
    expect(await screen.findByTestId("ready-logo")).toHaveTextContent("the picture can't be shown right now. Tell Zoiko support.");
  });
  it("the start date is confirmed only by a click", async () => {
    const done = vi.fn(), r = { id: 5, valid_from: "2025-06-01", evidence_attached: true, number_check: { checked_on: "2025-06-01" } };
    const { rerender } = render(<RegistrationDateCheck registration={r} canConfirm onDone={done} />);
    expect(screen.getByTestId("date-check-5")).toHaveTextContent("looks like the date you checked the number");
    expect(m.confirmDate).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "Yes, the date is the same" }));
    await waitFor(() => expect(done).toHaveBeenCalled());
    rerender(<RegistrationDateCheck registration={{ ...r, evidence_attached: false }} canConfirm onDone={done} />);
    expect(screen.queryByTestId("date-check-5")).toBeNull();
  });
});

describe("341: record a check", () => {
  const KNOWN = { country: "GB", place: "HMRC", checker_url: "https://www.gov.uk/check-uk-vat-number", number: "123456789", name: "Fixture UK Limited",
    address: "1 Fixture Street, London, SW1A 1AA", postcode: "SW1A 1AA", state: "", needed: ["1 Fixture Street", "London"] };
  const open = async () => {
    m.expected.mockResolvedValue(KNOWN);
    render(<CheckForm registration={{ id: 5, country_code: "GB", registration_number: "•••••6789" }} onClose={() => {}} onDone={() => {}} />);
    await waitFor(() => expect(screen.getByLabelText(/Name shown/)).toHaveValue("Fixture UK Limited"));
  };
  it("fills in what the app knows, says whether each field matches, and keeps what the person types", async () => {
    await open();
    expect(screen.getAllByText("Matches the company record")).toHaveLength(2);
    fireEvent.change(screen.getByLabelText(/Address shown/), { target: { value: "5 Sample Road, Leeds, LS1 4AP" } });
    expect(screen.getByText(/Differs from the company record: 1 Fixture Street/)).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText(/What the page showed/), { target: { value: "valid" } });
    expect(screen.getByLabelText(/Address shown/)).toHaveValue("5 Sample Road, Leeds, LS1 4AP");
    expect(m.record).not.toHaveBeenCalled();
  });
  it("a number that is not valid has no name on the page, so none is recorded for it", async () => {
    await open();
    fireEvent.change(screen.getByLabelText(/What the page showed/), { target: { value: "not_valid" } });
    await waitFor(() => expect(screen.getByLabelText(/Name shown/)).toHaveValue(""));
    expect(screen.getByLabelText(/Address shown/)).toHaveValue("");
  });
  it("opens the official page in a new tab and copies the number; without a clipboard it shows the number", async () => {
    const write = vi.fn().mockResolvedValue();
    Object.defineProperty(navigator, "clipboard", { value: { writeText: write }, configurable: true });
    await open();
    const link = screen.getByRole("link", { name: /Open HMRC checker/ });
    expect(link).toHaveAttribute("href", KNOWN.checker_url);
    expect(link).toHaveAttribute("target", "_blank");
    expect(link).toHaveAttribute("rel", "noopener noreferrer");
    fireEvent.click(link);
    expect(await screen.findByText(/The number is copied/)).toBeInTheDocument();
    expect(write).toHaveBeenCalledWith("123456789");
    write.mockRejectedValue(new Error("no"));
    fireEvent.click(link);
    expect(await screen.findByText("123456789")).toBeInTheDocument();
  });
});

describe("342: the address HMRC shows", () => {
  const entity = { id: 7, version: 3, legal_name: "Fixture UK Limited", address_as_checked: { address: "5 SAMPLE ROAD, LEEDS, LS1 4AP", ours: "1 Fixture Street, London", place: "HMRC", checked_on: "2026-12-20", reason: "Changed to the address HMRC shows for our VAT number." } };
  it("is split into fields with a suggested reason, and saved only when the person saves it", async () => {
    const done = vi.fn();
    render(<CheckedAddress entity={entity} admin onDone={done} />);
    fireEvent.click(screen.getByRole("button", { name: "Use this address" }));
    const d = await screen.findByRole("dialog");
    expect(within(d).getByLabelText(/Street address/)).toHaveValue("5 SAMPLE ROAD");
    expect(within(d).getByLabelText(/Postcode/)).toHaveValue("LS1 4AP");
    expect(m.address).not.toHaveBeenCalled();
    fireEvent.click(within(d).getByRole("button", { name: "Update the company address" }));
    await waitFor(() => expect(m.address).toHaveBeenCalledWith(7, { address_line1: "5 SAMPLE ROAD", address_line2: null, city: "LEEDS", postal_code: "LS1 4AP",
      reason: entity.address_as_checked.reason, shown: entity.address_as_checked.address, expected_version: 3 }));
    expect(done).toHaveBeenCalled();
  });
  it("others see it without a button", () => {
    render(<CheckedAddress entity={entity} admin={false} onDone={() => {}} />);
    expect(screen.getByTestId("checked-address-7")).toHaveTextContent("An Org Admin can update it.");
    expect(screen.queryByRole("button")).toBeNull();
  });
});

describe("343: the tax before issuing", () => {
  const line = { line_number: 1, item: "Support", includes_tax: true, net: "10.00", tax: "2.00", total: "12.00", rate: "20%", no_tax: null, why: "UK seller, UK customer, SVC-STD, UK rule pack v3" };
  const draft = { governed: true, status: "DRAFT", currency: "GBP", tax_word: "VAT", held: null };
  it("says in one line how much tax is in the price and why", () => {
    render(<TaxBeforeIssue summary={{ ...draft, explained: [line, { ...line, line_number: 2, item: "Setup", includes_tax: false }, { ...line, line_number: 3, item: "Book", no_tax: "Zero-rated", tax: "0.00", total: "10.00" }] }} />);
    const [one, two, three] = screen.getAllByRole("listitem");
    expect(one).toHaveTextContent("Support: £12.00 includes £2.00 VAT (20%). Why: UK seller, UK customer, SVC-STD, UK rule pack v3.");
    expect(two).toHaveTextContent("£10.00 plus £2.00 VAT (20%) is £12.00.");
    expect(three).toHaveTextContent("£10.00, no VAT (zero-rated).");
  });
  it("a held draft says why and what to do; a manual or issued invoice shows nothing", () => {
    const { container, rerender } = render(<TaxBeforeIssue summary={{ ...draft, held: { message: "Held: VAT can't be worked out yet because the customer's address has no country.", fix: { label: "Confirm the address" } } }} />);
    expect(container).toHaveTextContent("What to do: Confirm the address, at the top of this page.");
    rerender(<TaxBeforeIssue summary={{ governed: false }} />);
    expect(container).toBeEmptyDOMElement();
    rerender(<TaxBeforeIssue summary={{ ...draft, status: "SENT", explained: [line] }} />);
    expect(container).toBeEmptyDOMElement();
  });
});

it("344: an empty dry run says why", () => {
  expect(dryRunText({ checked: 0 }, "0 checked")).toBe("No invoices yet, so there's nothing to compare. Moving now is safe.");
  expect(dryRunText({ checked: 2 }, "2 checked", true)).toBe("2 checked");
  expect(dryRunText({ checked: 0 }, "0 checked", true)).toBe("No invoices yet, so there's nothing to compare. Fix the items marked \"Fix first\", then moving is safe.");
});

it("345: pilot readiness has a row per pilot company, and never opens a link to another website", () => {
  m.logo.mockReturnValue("no");
  render(<PilotLogos logos={[{ organization_id: 1, organization_name: "One", kind: "uploaded", url: "https://api.example.com/l" }, { organization_id: 2, organization_name: "Two", kind: "link", url: null }]} />);
  expect(screen.getByTestId("pilot-logo-1")).toHaveAttribute("data-state", "no");
  expect(screen.getByTestId("pilot-logo-2")).toHaveTextContent("It is not opened from here");
  expect(m.logo).toHaveBeenCalledTimes(1);
});
