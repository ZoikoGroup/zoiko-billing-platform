import { describe, expect, it } from "vitest";

import { canApproveTenantSupport, canManagePlatformRoles, conflictingRolesOf, hasAnyPlatformRole, platformRolesOf } from "./roles";
import { canApproveTaxRegistry, canReadCertification, canWriteTaxRegistry } from "../modules/tax-control-center/access";

describe("several platform roles on one user (21 Dec 2026)", () => {
  it("reads the list when sent and falls back to the single role", () => {
    expect(platformRolesOf({ platform_role: "auditor", platform_roles: ["auditor", "tax_reviewer"] })).toEqual(["auditor", "tax_reviewer"]);
    expect(platformRolesOf({ platform_role: "auditor" })).toEqual(["auditor"]);
    expect(platformRolesOf({ platform_role: null })).toEqual([]);
    expect(platformRolesOf(null)).toEqual([]);
  });

  it("every check passes when ANY held role allows it, and still accepts one role", () => {
    expect(hasAnyPlatformRole(["auditor", "security_operator"], ["security_operator"])).toBe(true);
    expect(hasAnyPlatformRole("auditor", ["security_operator"])).toBe(false);
    expect(canApproveTenantSupport(["auditor", "security_operator"])).toBe(true);
    expect(canApproveTenantSupport("support_operator")).toBe(false);
    expect(canManagePlatformRoles(["auditor", "platform_administrator"])).toBe(true);
    expect(canWriteTaxRegistry(["auditor", "tax_reviewer"])).toBe(true);
    expect(canApproveTaxRegistry(["auditor", "tax_reviewer"])).toBe(false);
    expect(canReadCertification(["tax_reviewer", "release_signatory"])).toBe(true);
  });

  it("names the role that conflicts with a ticked one", () => {
    expect(conflictingRolesOf(["tax_reviewer"]).tax_publisher.with).toBe("tax_reviewer");
    expect(conflictingRolesOf(["tax_publisher"]).tax_reviewer.with).toBe("tax_publisher");
    expect(conflictingRolesOf(["tax_reviewer", "auditor"]).auditor).toBeUndefined();
    expect(conflictingRolesOf([])).toEqual({});
  });
});
