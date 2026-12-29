import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { cleanup, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";

import { axe } from "../test/a11y";

// Item 115: a page closed to someone says which roles open it, who holds each one, and where a role is granted.
const m = vi.hoisted(() => ({ holders: vi.fn(), user: null }));
vi.mock("../service/platformRoleService", async (orig) => ({ ...(await orig()), listRoleHolders: (...a) => m.holders(...a) }));
vi.mock("../api/client", async (orig) => ({ ...(await orig()), getStoredUser: () => m.user }));

import RoleAccessNotice from "./RoleAccessNotice";
import PilotReadinessPage from "../modules/tax-control-center/PilotReadinessPage";
import ReleaseEvidencePage from "../modules/tax-control-center/ReleaseEvidencePage";
import MarketCapabilitiesPage from "../modules/tax-control-center/MarketCapabilitiesPage";
import WouldHaveBlockedPage from "../modules/tax-control-center/WouldHaveBlockedPage";
import { CertificationModesPage } from "../modules/tax-control-center/CertificationModesScreen";
import { CertificationPage, ComplianceDashboardPage, TenantApprovalsPage } from "../modules/tax-control-center/TaxComplianceExtras";
import TaxControlCenterPage from "../modules/tax-control-center/TaxControlCenterPage";
import PlatformRolesPage from "../modules/super-admin/PlatformRolesPage";
import PlatformStaffPage from "../modules/super-admin/PlatformStaffPage";

const as = (...roles) => { m.user = { id: 1, role: "super_admin", platform_role: roles[0] || null, platform_roles: roles }; };
const show = (el) => render(<MemoryRouter>{el}</MemoryRouter>);
const NAMES = { release_signatory: ["Ada Test (ada@zoiko.example)", "Bo Test (bo@zoiko.example)"], tax_publisher: [], auditor: ["cy@zoiko.example"] };

beforeEach(() => {
  as("support_operator");
  m.holders.mockReset().mockImplementation((roles) => Promise.resolve({ roles: roles.map((role) => ({ role, holders: NAMES[role] || [] })) }));
});
afterEach(() => cleanup());

const valueOf = (term) => screen.getByText(term, { selector: "dt" }).nextElementSibling;

describe("the notice", () => {
  const notice = <RoleAccessNotice title="Pilot readiness" roles={["release_signatory", "tax_publisher", "auditor"]} />;

  it("names each role and who holds it, and says when nobody does", async () => {
    const { container } = show(notice);
    expect(screen.getByRole("alert")).toHaveTextContent("No access to Pilot readinessYou need one of these platform roles");
    expect(await screen.findByText("Ada Test (ada@zoiko.example)")).toBeInTheDocument();
    expect(valueOf("Release Signatory")).toHaveTextContent("Bo Test (bo@zoiko.example)");
    expect(valueOf("Tax Publisher")).toHaveTextContent("Nobody holds this role yet.");
    expect(valueOf("Auditor")).toHaveTextContent("cy@zoiko.example");
    expect(screen.getByText("You hold: Support Operator.")).toBeInTheDocument();
    expect(await axe(container)).toHaveNoViolations();
  });

  it("someone who may not grant roles is told whom to ask, with no link", async () => {
    show(notice);
    expect(await screen.findByText(/ask a Platform Administrator to grant you one of them/)).toBeInTheDocument();
    expect(screen.queryByRole("link")).toBeNull();
  });

  it("a platform administrator gets the link, and is told which roles they can't give themselves", async () => {
    as("platform_administrator");
    show(notice);
    expect(await screen.findByRole("link", { name: "Platform Roles" })).toHaveAttribute("href", "/super-admin/platform-roles");
    expect(screen.getByText(/You can't give yourself Release Signatory or Tax Publisher\./)).toBeInTheDocument();
  });

  it("still names the roles when the holders can't be loaded", async () => {
    m.holders.mockRejectedValue(new Error("down"));
    show(notice);
    expect(await screen.findAllByText("Couldn't check who holds it.")).toHaveLength(3);
    expect(screen.getByText("Release Signatory", { selector: "dt" })).toBeInTheDocument();
  });
});

describe("the pages that use it keep their access rule", () => {
  const PAGES = [
    ["Pilot readiness", PilotReadinessPage, ["release_signatory", "tax_publisher", "auditor"]],
    ["Release evidence", ReleaseEvidencePage, ["release_signatory", "auditor"]],
    ["Market capabilities", MarketCapabilitiesPage, ["release_signatory", "tax_publisher", "auditor"]],
    ["Would have blocked", WouldHaveBlockedPage, ["release_signatory", "tax_publisher", "auditor"]],
    ["Certification modes", CertificationModesPage, ["platform_administrator"]],
    ["Tenant Approvals", TenantApprovalsPage, ["tenant_tax_approver"]],
    ["the Compliance Dashboard", ComplianceDashboardPage, ["tenant_tax_approver", "tax_publisher", "auditor"]],
    ["Certification & Release", CertificationPage, ["release_signatory", "tax_publisher", "auditor"]],
    ["the Tax Control Center", TaxControlCenterPage, ["tax_reviewer", "tax_publisher"]],
    ["Platform Roles", PlatformRolesPage, ["platform_administrator"]],
    ["Zoiko staff", PlatformStaffPage, ["platform_administrator"]],
  ];
  const ALL = ["platform_administrator", "support_operator", "security_operator", "reliability_operator", "auditor", "finance_readonly",
    "tax_reviewer", "tax_publisher", "tenant_tax_approver", "release_signatory"];

  it.each(PAGES)("%s: every other role, and no role, sees the notice with exactly the roles that open it", async (title, Page, roles) => {
    for (const held of [[], ...ALL.filter((r) => !roles.includes(r)).map((r) => [r])]) {
      as(...held);
      show(<Page />);
      expect(screen.getByRole("heading", { level: 1, name: `No access to ${title}` })).toBeInTheDocument();
      await screen.findByText(held.length ? /^You hold: / : "You don't hold any platform role yet.");
      expect(m.holders).toHaveBeenLastCalledWith(roles);
      cleanup();
    }
  });
});
