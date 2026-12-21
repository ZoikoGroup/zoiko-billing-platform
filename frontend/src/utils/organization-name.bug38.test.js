import { describe, expect, it } from "vitest";
import { organizationNameError } from "./text-validation";

// Same cases as backend/tests/test_organization_name_bug38.py.
describe("organizationNameError (BUG-38)", () => {
  it.each(["", null, "Zoiko Test Org QA", "AT&T", "Moody\u2019s", "Yahoo!", "Smith & Co. (UK) Ltd", "3M", "A/S Norsk", "Société Générale", "टाटा मोटर्स", "株式会社日立"])(
    "accepts %s", (v) => expect(organizationNameError("Organization name", v)).toBe(""));
  it.each(["QA@@@@###", "Acme \u{1F60A}", "Acme $", "Acme_1", "<b>Acme</b>", "Acme 1\uFE0F\u20E3", "&&&"])(
    "refuses %s", (v) => expect(organizationNameError("Organization name", v)).toMatch(/emojis or symbols/));
});
