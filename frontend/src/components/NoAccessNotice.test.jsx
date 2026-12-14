import { describe, it, expect } from "vitest";
import { fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import NoAccessNotice, { pageNameFromPath } from "./NoAccessNotice";

describe("NoAccessNotice (UX-003)", () => {
  it("names the page the user asked for and offers a next step", () => {
    render(<MemoryRouter initialEntries={[{ pathname: "/billing", state: { noAccess: "/organization-admin/stripe-onboarding" } }]}><NoAccessNotice /></MemoryRouter>);
    expect(screen.getByRole("status")).toHaveTextContent(/don't have access to "Stripe onboarding"/);
    expect(screen.getByRole("status")).toHaveTextContent(/ask an organization admin/i);
    fireEvent.click(screen.getByRole("button", { name: "Dismiss this message" }));
    expect(screen.queryByRole("status")).toBeNull();
  });
  it("shows nothing on a normal visit", () => {
    render(<MemoryRouter initialEntries={["/billing"]}><NoAccessNotice /></MemoryRouter>);
    expect(screen.queryByRole("status")).toBeNull();
  });
  it("turns a path into words", () => {
    expect(pageNameFromPath("/billing/tax/governance/failed-calculations?x=1")).toBe("Failed calculations");
  });
});
