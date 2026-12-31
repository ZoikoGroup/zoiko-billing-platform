// Item 362: the header names the company on every page, for every role, never a placeholder, and there is no "Next step" tab at the edge.
import { act, cleanup, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const m = vi.hoisted(() => ({ auth: {}, org: vi.fn(), get: vi.fn() }));
vi.mock("../context/AuthContext", () => ({ useAuth: () => m.auth }));
vi.mock("../context/CommandCenterContext", () => ({ useCommandCenter: () => null }));
vi.mock("../service/orgAdminService", () => ({ getMyOrganization: m.org, getOrganizationDetails: vi.fn(() => new Promise(() => {})) }));
vi.mock("../service/api", async (real) => ({ ...(await real()), api: { get: m.get, post: vi.fn(), put: vi.fn() } }));
vi.mock("../service/notificationsLive", () => ({ useLiveNotifications: () => ({ unreadCount: 0, items: [], ready: true, markRead: vi.fn(), markAllRead: vi.fn() }), onNewNotifications: () => () => {} }));
vi.mock("../hooks/useCockpitStatus", () => ({ default: () => ({ openIncidents: 0, loading: false }) }));
vi.mock("../hooks/useIsDesktopViewport", () => ({ default: () => true }));
vi.mock("./useSubscriptionLock", () => ({ default: () => ({ checking: false, locked: false }), SUBSCRIPTION_PAGE: "/billing/subscription" }));
vi.mock("../service/billingConfigCache", () => ({ loadGlobalBillingConfig: () => Promise.resolve({}), subscribeBillingConfigInvalidation: () => () => {} }));
vi.mock("./TrialBanner", () => ({ default: () => null }));
vi.mock("../modules/ai-assistant/AssistantPanel", () => ({ default: () => null }));
vi.mock("../api/client", async (real) => ({ ...(await real()), getStoredUser: () => m.auth.user }));

import { forgetCompany } from "../hooks/useCompany";
import { resetMyActions } from "../hooks/useMyActions";
import BillingShell from "./BillingShell";

const WAITING = { items: [{ key: "a", kind: "x", group: "do", title: "Do this", link: "/billing/customers", button: "Open" }], counts: { mine: 1 } };
const page = (role, path) => {
  m.auth = { role, user: { id: 5, organization_id: 1, role, email: "a@example.com" }, logout: vi.fn() };
  return render(<MemoryRouter initialEntries={[path]}><BillingShell><h1>Page</h1></BillingShell></MemoryRouter>);
};

beforeEach(() => { forgetCompany(); resetMyActions(); window.localStorage.setItem("zoiko_next_step_open", "1"); m.get.mockResolvedValue(WAITING); m.org.mockReset(); m.org.mockResolvedValue({ organization_name: "Northwind Ltd" }); });
afterEach(cleanup);

const PLACEHOLDERS = /Your company|Organization$|undefined|null/;
describe("the company in the header", () => {
  it.each([["an Admin page", "/organization-admin/dashboard"], ["a Billing page", "/billing/invoices"], ["Create invoice", "/billing/invoices/create"]])("shows the name on %s", async (_, path) => {
    page("org_admin", path);
    const header = screen.getByTestId("company-identity");
    await waitFor(() => expect(header).toHaveTextContent("Northwind Ltd"));
    expect(screen.getByTestId("company-initials")).toHaveTextContent("NL");
  });

  it.each(["org_admin", "billing_admin", "finance_approver", "auditor"])("names the company for %s", async (role) => {
    page(role, "/billing/invoices/create");
    const header = screen.getByTestId("company-identity");
    await waitFor(() => expect(header).toHaveTextContent("Northwind Ltd"));
    expect(header).not.toHaveTextContent(/^Organization/);
  });

  it("keeps the name on the next page when a read fails, but not for another company", async () => {
    page("org_admin", "/billing");
    await waitFor(() => expect(screen.getByTestId("company-identity")).toHaveTextContent("Northwind Ltd"));
    cleanup();
    m.org.mockRejectedValue(new Error("down"));
    page("org_admin", "/billing/quotations");
    expect(screen.getByTestId("company-identity")).toHaveTextContent("Northwind Ltd");
  });

  it("a failed read keeps the loading shape and is tried again until the name is known", async () => {
    vi.useFakeTimers();
    try {
      m.org.mockRejectedValueOnce(new Error("down")).mockRejectedValueOnce(new Error("down"));
      page("org_admin", "/billing/invoices/create");
      await act(() => vi.advanceTimersByTimeAsync(500));
      const header = screen.getByTestId("company-identity");
      expect(header).not.toHaveTextContent(PLACEHOLDERS);
      expect(screen.queryByTestId("company-initials")).toBeNull();
      await act(() => vi.advanceTimersByTimeAsync(5000));
      expect(m.org).toHaveBeenCalledTimes(3);
      expect(header).toHaveTextContent("Northwind Ltd");
    } finally { vi.useRealTimers(); }
  });

  it.each(["   ", "NA", "-", null])("a display name of %j is not a name: the registered one is shown", async (display_name) => {
    m.org.mockResolvedValue({ display_name, organization_name: "AMAZONS" });
    page("billing_admin", "/billing");
    await waitFor(() => expect(screen.getByTestId("company-identity")).toHaveTextContent("AMAZONS"));
  });

  it.each(["/billing", "/billing/invoices/create", "/billing/quotations"])("has no Next step tab on %s, even with work waiting", async (path) => {
    page("org_admin", path);
    await screen.findByTestId("my-actions-badge");
    for (const id of ["next-step-tab", "next-step-panel", "next-step-mobile"]) expect(screen.queryByTestId(id)).toBeNull();
  });
});
