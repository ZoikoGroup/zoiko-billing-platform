import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { render, screen, fireEvent, waitFor, within, cleanup } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";

// BUG-05: when the plan's customer cap (billing.customer.max) is reached the
// Customers page says so up front: a banner with an upgrade link, and "New
// Customer" / "Import" show the limit panel instead of a form the server
// will refuse. The import dialog warns before importing and shows the limit
// panel when rows were refused, and stays open on its result step.

const m = vi.hoisted(() => ({
  planLimits: vi.fn(),
  list: vi.fn(),
  importPreview: vi.fn(),
  importConfirm: vi.fn(),
}));

vi.mock("../../../service/billingService", () => ({
  customerApi: {
    list: (...a) => m.list(...a), getKPI: () => Promise.resolve(null), create: vi.fn(),
    update: vi.fn(), activate: vi.fn(), deactivate: vi.fn(), suspend: vi.fn(), bulkDelete: vi.fn(), exportData: vi.fn(),
    importPreview: (...a) => m.importPreview(...a), importConfirm: (...a) => m.importConfirm(...a),
    downloadTemplate: vi.fn(),
  },
  settingsApi: { getConfig: () => Promise.resolve({ base_currency: "USD" }) },
}));

vi.mock("../../../service/platformSelfServiceApi", () => ({
  platformSelfServiceApi: { getPlanLimits: (...a) => m.planLimits(...a) },
  getZoikoSubscriptionCached: () => Promise.resolve(null),
}));

import CustomerListPage from "./customer-list";
import CustomerImportWizard from "./customer-import-wizard";
import { customerLimitFromPlanLimits } from "./customer-limit";

const limits = (value, used) => ({
  entitlements: [
    { key: "billing.invoice.monthly_limit", value: 50, current_usage: 1 },
    { key: "billing.customer.max", value, value_type: "integer", enforcement_type: "hard", current_usage: used },
  ],
});

async function renderPage() {
  render(<MemoryRouter><CustomerListPage /></MemoryRouter>);
  await waitFor(() => expect(m.list).toHaveBeenCalled());
  await waitFor(() => expect(m.planLimits).toHaveBeenCalled());
}

beforeEach(() => {
  vi.clearAllMocks();
  m.list.mockResolvedValue({ items: [], total: 0 });
});
afterEach(() => cleanup());

describe("customerLimitFromPlanLimits", () => {
  it("derives reached / near / remaining", () => {
    expect(customerLimitFromPlanLimits(limits(5, 5))).toMatchObject({ limit: 5, used: 5, remaining: 0, reached: true, near: false });
    expect(customerLimitFromPlanLimits(limits(5, 4))).toMatchObject({ reached: false, near: true, remaining: 1 });
    expect(customerLimitFromPlanLimits(limits(100, 10))).toMatchObject({ reached: false, near: false });
    expect(customerLimitFromPlanLimits(limits(5, 7))).toMatchObject({ reached: true, remaining: 0 });
  });

  it("is null for an unlimited plan or an uncounted usage", () => {
    expect(customerLimitFromPlanLimits(limits(null, 3))).toBeNull();
    expect(customerLimitFromPlanLimits(limits(5, null))).toBeNull();
    expect(customerLimitFromPlanLimits({ entitlements: [] })).toBeNull();
    expect(customerLimitFromPlanLimits(undefined)).toBeNull();
  });
});

describe("BUG-05 customer limit on the Customers page", () => {
  it("shows a limit-reached banner with an upgrade link", async () => {
    m.planLimits.mockResolvedValue(limits(5, 5));
    await renderPage();
    const banner = await screen.findByTestId("customer-limit-banner");
    expect(banner).toHaveTextContent("You've reached your plan's limit of 5 customers.");
    expect(banner).toHaveTextContent(/Upgrade your plan to add more customers/);
    expect(within(banner).getByRole("link", { name: /upgrade plan/i })).toHaveAttribute("href", "/billing/workspace/zoiko-subscription");
    expect(banner).not.toHaveTextContent("billing.customer.max");
  });

  it("New Customer shows the limit panel instead of the create form", async () => {
    m.planLimits.mockResolvedValue(limits(5, 5));
    await renderPage();
    await screen.findByTestId("customer-limit-banner");
    fireEvent.click(screen.getByRole("button", { name: /new customer/i }));
    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).getByText("Customer Limit Reached")).toBeInTheDocument();
    expect(within(dialog).getByText(/allows a maximum of 5 customers/)).toBeInTheDocument();
    expect(within(dialog).getByText(/upgrade your subscription/i)).toBeInTheDocument();
    expect(within(dialog).getByRole("button", { name: /upgrade plan/i })).toBeInTheDocument();
    expect(screen.queryByRole("dialog", { name: /^New Customer$/i })).not.toBeInTheDocument();
  });

  it("Import shows the limit panel instead of the import wizard", async () => {
    m.planLimits.mockResolvedValue(limits(5, 5));
    await renderPage();
    await screen.findByTestId("customer-limit-banner");
    fireEvent.click(screen.getByRole("button", { name: /^import$/i }));
    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).getByText("Customer Limit Reached")).toBeInTheDocument();
    expect(screen.queryByText("Import Customers")).not.toBeInTheDocument();
    fireEvent.click(within(dialog).getByRole("button", { name: /^close$/i }));
    await waitFor(() => expect(screen.queryByText("Customer Limit Reached")).not.toBeInTheDocument());
  });

  it("near the limit: a hint, and New Customer still opens the form", async () => {
    m.planLimits.mockResolvedValue(limits(5, 4));
    await renderPage();
    const hint = await screen.findByTestId("customer-limit-banner");
    expect(hint).toHaveTextContent("You're using 4 of 5 customers on your plan (1 left).");
    fireEvent.click(screen.getByRole("button", { name: /new customer/i }));
    expect(await screen.findByRole("dialog", { name: /^New Customer$/i })).toBeInTheDocument();
  });

  it("no banner for an unlimited plan or when plan limits can't be read", async () => {
    m.planLimits.mockResolvedValue(limits(null, 40));
    await renderPage();
    expect(screen.queryByTestId("customer-limit-banner")).not.toBeInTheDocument();
    cleanup();

    m.planLimits.mockRejectedValue(Object.assign(new Error("Forbidden"), { status: 403 }));
    await renderPage();
    fireEvent.click(screen.getByRole("button", { name: /new customer/i }));
    expect(await screen.findByRole("dialog", { name: /^New Customer$/i })).toBeInTheDocument();
    expect(screen.queryByTestId("customer-limit-banner")).not.toBeInTheDocument();
  });
});

describe("BUG-05 import wizard and the customer limit", () => {
  const PREVIEW = {
    session_id: "s1", total: 3, valid: 3, invalid: 0, duplicate: 0, warning: 0,
    rows: [1, 2, 3].map((i) => ({ row_index: i, status: "valid", raw_data: {}, mapped_data: { company_name: `C${i}` }, errors: [], warnings: [] })),
  };

  async function goToPreview(props) {
    const onImported = vi.fn();
    const onViewSubscription = vi.fn();
    render(<CustomerImportWizard onClose={vi.fn()} onImported={onImported} onViewSubscription={onViewSubscription}
      terminology={{ singular: "Customer", plural: "Customers" }} {...props} />);
    const input = document.querySelector('input[type="file"]');
    fireEvent.change(input, { target: { files: [new File(["a,b\n1,2"], "c.csv", { type: "text/csv" })] } });
    fireEvent.click(screen.getByRole("button", { name: /^next/i }));
    fireEvent.click(await screen.findByRole("button", { name: /validate & preview/i }));
    await screen.findByText("Row Preview");
    return { onImported, onViewSubscription };
  }

  it("warns before importing more rows than the plan has room for", async () => {
    m.importPreview.mockResolvedValue(PREVIEW);
    await goToPreview({ customerLimit: { limit: 5, used: 4, remaining: 1, reached: false, near: true } });
    expect(screen.getByTestId("import-limit-warning")).toHaveTextContent(
      "Your plan allows 5 customers and you have 4, so only the first 1 new row will be imported. The rest will fail. Upgrade your plan to add more.",
    );
  });

  it("no pre-import warning when the rows fit", async () => {
    m.importPreview.mockResolvedValue(PREVIEW);
    await goToPreview({ customerLimit: { limit: 100, used: 4, remaining: 96, reached: false, near: false } });
    expect(screen.queryByTestId("import-limit-warning")).not.toBeInTheDocument();
  });

  it("shows the limit panel on the result step when rows were refused by the plan limit", async () => {
    m.importPreview.mockResolvedValue(PREVIEW);
    const msg = "Your Essentials plan allows up to 5 customers. Upgrade your plan to add more.";
    m.importConfirm.mockResolvedValue({
      imported: 1, skipped: 0, failed: 2, warnings: 0, is_complete: true, total_rows: 3,
      failed_details: [{ row: 2, error: msg, code: "SUBSCRIPTION_LIMIT_REACHED" }, { row: 3, error: msg, code: "SUBSCRIPTION_LIMIT_REACHED" }],
    });
    const { onImported, onViewSubscription } = await goToPreview({ customerLimit: { limit: 5, used: 4, remaining: 1 } });
    fireEvent.click(screen.getByRole("button", { name: /import 3 customers/i }));

    const panel = await screen.findByTestId("import-limit-reached");
    expect(within(panel).getByText("Customer Limit Reached")).toBeInTheDocument();
    expect(panel).toHaveTextContent("2 rows were not imported because your plan's limit was reached.");
    expect(screen.getAllByText(/Row 2: Your Essentials plan allows up to 5 customers/)).toHaveLength(1);
    expect(onImported).toHaveBeenCalled();
    fireEvent.click(within(panel).getByRole("button", { name: /upgrade plan/i }));
    expect(onViewSubscription).toHaveBeenCalled();
  });

  it("no limit panel when failures are ordinary row errors", async () => {
    m.importPreview.mockResolvedValue(PREVIEW);
    m.importConfirm.mockResolvedValue({
      imported: 2, skipped: 0, failed: 1, warnings: 0, is_complete: true, total_rows: 3,
      failed_details: [{ row: 3, error: "Invalid email" }],
    });
    await goToPreview({});
    fireEvent.click(screen.getByRole("button", { name: /import 3 customers/i }));
    await screen.findByText(/Row 3: Invalid email/);
    expect(screen.queryByTestId("import-limit-reached")).not.toBeInTheDocument();
  });
});

describe("BUG-05 import result stays visible", () => {
  it("the page keeps the import wizard open after the import finishes", async () => {
    m.planLimits.mockResolvedValue(limits(5, 4));
    m.importPreview.mockResolvedValue({
      session_id: "s2", total: 1, valid: 1, invalid: 0, duplicate: 0, warning: 0,
      rows: [{ row_index: 1, status: "valid", raw_data: {}, mapped_data: {}, errors: [], warnings: [] }],
    });
    m.importConfirm.mockResolvedValue({ imported: 1, skipped: 0, failed: 0, warnings: 0, is_complete: true, total_rows: 1, failed_details: [] });
    await renderPage();
    fireEvent.click(screen.getByRole("button", { name: /^import$/i }));
    fireEvent.change(document.querySelector('input[type="file"]'), { target: { files: [new File(["a"], "c.csv", { type: "text/csv" })] } });
    fireEvent.click(screen.getByRole("button", { name: /^next/i }));
    fireEvent.click(await screen.findByRole("button", { name: /validate & preview/i }));
    fireEvent.click(await screen.findByRole("button", { name: /import 1 customers/i }));
    expect(await screen.findByText("Import Complete!")).toBeInTheDocument();
    // Usage is re-read after the import so the banner reflects the new count.
    await waitFor(() => expect(m.planLimits.mock.calls.length).toBeGreaterThanOrEqual(2));
    fireEvent.click(screen.getByRole("button", { name: /^done$/i }));
    await waitFor(() => expect(screen.queryByText("Import Complete!")).not.toBeInTheDocument());
  });
});

describe("BUG-32 the limit is named as the trial's during a free trial", () => {
  it("banner and limit panel say free trial, not plan", async () => {
    m.planLimits.mockResolvedValue({ ...limits(5, 5), trial: true });
    await renderPage();
    const banner = await screen.findByTestId("customer-limit-banner");
    expect(banner).toHaveTextContent("You've reached your free trial's limit of 5 customers.");
    expect(banner).toHaveTextContent("Activate a paid plan to add more customers.");
    fireEvent.click(screen.getByRole("button", { name: /new customer/i }));
    expect(await screen.findByText(/Your free trial allows a maximum of 5 customers/)).toBeInTheDocument();
  });
});
