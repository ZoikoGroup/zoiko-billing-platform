import { describe, expect, it } from "vitest";

import {
  accountStatus, adminShortfallWarning, groupRoles, initialsOf, inviteTab, lastSignIn, outsideAllowedDomains,
} from "./staffPageText";

describe("staff page helpers", () => {
  it("groups the offered roles and never hides an unknown one", () => {
    const groups = groupRoles(["auditor", "platform_administrator", "tax_publisher", "new_role"]);
    expect(groups.map((g) => [g.title, g.roles])).toEqual([
      ["Administration", ["platform_administrator"]], ["Operations", ["auditor"]], ["Tax", ["tax_publisher"]], ["Other", ["new_role"]],
    ]);
  });

  it("relative last sign-in, and Never for none", () => {
    const now = Date.parse("2026-12-24T12:00:00Z");
    expect(lastSignIn(null, now)).toBe("Never");
    expect(lastSignIn("2026-12-24T11:59:40", now)).toBe("Just now");
    expect(lastSignIn("2026-12-24T11:55:00", now)).toBe("5m ago");
    expect(lastSignIn("2026-12-24T10:00:00", now)).toBe("2h ago");          // naive timestamps are UTC
    expect(lastSignIn("2026-12-21T12:00:00Z", now)).toBe("3d ago");
    expect(lastSignIn("2026-10-01T12:00:00Z", now)).toBe("1 Oct 2026");
  });

  it("status badge, initials and the invitation tab", () => {
    expect(accountStatus({ is_active: false }).label).toBe("Deactivated");
    expect(accountStatus({ is_active: true, derived_status: "invited" }).label).toBe("Invited");
    expect(accountStatus({ is_active: true, is_verified: true }).label).toBe("Active");
    expect(initialsOf({ first_name: "pat", last_name: "admin" })).toBe("PA");
    expect(initialsOf({ email: "x@y.test" })).toBe("X");
    expect(["pending", "approved", "withdrawn", "rejected", "expired", "cancelled"].map((status) => inviteTab({ status })))
      .toEqual(["pending", "approved", "closed", "closed", "closed", "closed"]);
  });

  it("warns only when deactivating an active admin would leave fewer than 2", () => {
    const admin = (id, extra) => ({ id, platform_roles: ["platform_administrator"], is_active: true, ...extra });
    const three = [admin(1), admin(2), admin(3)];
    expect(adminShortfallWarning(three[0], three)).toBeNull();
    expect(adminShortfallWarning(three[0], [admin(1), admin(2)])).toMatch(/only 1 active Platform Administrator/);
    expect(adminShortfallWarning(admin(1), [admin(1)])).toMatch(/no active Platform Administrator/);
    expect(adminShortfallWarning({ id: 9, platform_roles: ["auditor"] }, [admin(1)])).toBeNull();
    expect(adminShortfallWarning(admin(1), [admin(1), admin(2), admin(3, { is_active: false })])).toMatch(/only 1/);
  });

  it("the domain hint flags an address outside the allowed list", () => {
    expect(outsideAllowedDomains("a@gmail.com", ["zoikogroup.com"])).toBe(true);
    expect(outsideAllowedDomains("A@ZoikoGroup.com", ["zoikogroup.com"])).toBe(false);
    expect(outsideAllowedDomains("half-typed", ["zoikogroup.com"])).toBe(false);
  });
});
