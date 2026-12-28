import { cleanup, render, screen, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it } from "vitest";

import { SetupStepper, setupSteps } from "./SetupStepper";

const ent = (o) => ({ id: 1, entity_code: "MAIN", legal_name: "Acme Ltd", country_code: "GB", tax_regime: "LEGACY_MANUAL", is_default: true, ...o });
const P = (o = {}) => ({ registrations: [], activations: [], changes: [], ...o });
const states = (e, progress, incomplete = false) => setupSteps(e, { incomplete, progress }).map((s) => s.state);
afterEach(cleanup);

describe("setup steps (derived from the existing readiness data)", () => {
  it("nothing done: step 1 is to do and is the only one with a button", () => {
    const steps = setupSteps(ent(), { incomplete: true, progress: P() });
    expect(steps.map((s) => s.state)).toEqual(["todo", "todo", "todo", "todo", "todo"]);
    expect(steps.filter((s) => s.action)).toHaveLength(1);
    expect(steps[0]).toMatchObject({ action: "Complete entity details", to: "/billing/tax/governance/entities", who: "You (Org Admin)" });
  });

  it("entity complete, no registration: step 2 is next", () => {
    const steps = setupSteps(ent(), { incomplete: false, progress: P() });
    expect(steps.map((s) => s.state)).toEqual(["done", "todo", "todo", "todo", "todo"]);
    expect(steps[1]).toMatchObject({ action: "Add registration", to: "/billing/tax/governance/registrations" });
  });

  it("registration added: step 3, request activation", () => {
    const steps = setupSteps(ent(), { incomplete: false, progress: P({ registrations: [{ status: "APPROVED" }] }) });
    expect(steps[2]).toMatchObject({ state: "todo", action: "Request activation", to: "/billing/tax/governance/activations" });
  });

  it("a withdrawn or rejected registration or activation does not count", () => {
    expect(states(ent(), P({ registrations: [{ status: "WITHDRAWN" }, { status: "REJECTED" }] }))[1]).toBe("todo");
    expect(states(ent(), P({ registrations: [{ status: "APPROVED" }], activations: [{ status: "REJECTED" }] }))[2]).toBe("todo");
  });

  it("activation requested and not approved: step 3 done, step 4 waiting for Zoiko", () => {
    const steps = setupSteps(ent(), { incomplete: false, progress: P({ registrations: [{ status: "APPROVED" }], activations: [{ status: "PROPOSED" }] }) });
    expect(steps.map((s) => s.state)).toEqual(["done", "done", "done", "waiting", "todo"]);
    expect(steps[3].who).toBe("Zoiko's tax approver");
  });

  it("activation approved, still legacy: step 5 is next (to do, by you)", () => {
    const steps = setupSteps(ent(), { incomplete: false, progress: P({ registrations: [{ status: "APPROVED" }], activations: [{ status: "APPROVED" }] }) });
    expect(steps.map((s) => s.state)).toEqual(["done", "done", "done", "done", "todo"]);
    expect(steps[4]).toMatchObject({ action: "Switch to Governed", to: `/billing/tax/governance/regime?entity=${ent().id}` });
  });

  it("a regime switch already requested: step 5 waits for Zoiko", () => {
    const steps = setupSteps(ent(), { incomplete: false, progress: P({ registrations: [{ status: "APPROVED" }], activations: [{ status: "APPROVED" }], changes: [{ status: "PROPOSED" }] }) });
    expect(steps[4]).toMatchObject({ state: "waiting", action: "See the request" });
  });

  it("governed: all five done, no button; the API's lower-case regime value counts too", () => {
    const full = P({ registrations: [{ status: "APPROVED" }], activations: [{ status: "APPROVED" }] });
    for (const regime of ["GOVERNED", "governed"]) {
      const steps = setupSteps(ent({ tax_regime: regime }), { incomplete: false, progress: full });
      expect(steps.every((s) => s.state === "done")).toBe(true);
      expect(steps.some((s) => s.action)).toBe(false);
    }
  });

  it("a list that could not be read is 'unknown', never claimed as to do", () => {
    const steps = setupSteps(ent(), { incomplete: false, progress: P({ registrations: null }) });
    expect(steps[1].state).toBe("unknown");
  });
});

describe("SetupStepper", () => {
  const mount = (progress, incomplete = false) => render(<MemoryRouter><SetupStepper entity={ent()} incomplete={incomplete} progress={progress} name="Acme Ltd (GB) (default)" /></MemoryRouter>);

  it("renders five labelled steps with state and who acts, and one next-step button", () => {
    mount(P({ registrations: [{ status: "APPROVED" }], activations: [{ status: "PROPOSED" }] }));
    const list = screen.getByRole("list", { name: "Setup steps for Acme Ltd (GB) (default)" });
    const items = within(list).getAllByRole("listitem");
    expect(items).toHaveLength(5);
    ["Complete entity", "Add tax registration", "Request activation", "Zoiko approves", "Governed tax on"].forEach((l, i) => expect(items[i]).toHaveTextContent(l));
    expect(items[3]).toHaveTextContent("Waiting");
    expect(items[3]).toHaveTextContent("Waiting for Zoiko's tax approver.");
    expect(screen.getByText(/3 of 5 steps done/)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "See activation status" })).toHaveAttribute("href", "/billing/tax/governance/activations");
  });

  it("says it is checking while the lists load", () => {
    mount(undefined);
    expect(screen.getByText("Checking setup…")).toBeInTheDocument();
  });
});

describe("SetupStepper variants", () => {
  const entity = { id: 1, tax_regime: "LEGACY_MANUAL" };
  const progress = { registrations: [{ status: "ACTIVE" }], activations: [], changes: [] };
  it("horizontal and vertical render the compact track with the same steps; the default list is unchanged", () => {
    const { rerender } = render(<MemoryRouter><SetupStepper entity={entity} incomplete={false} progress={progress} name="Acme" variant="horizontal" /></MemoryRouter>);
    expect(screen.getByRole("list", { name: "Setup steps for Acme" })).toBeInTheDocument();
    expect(screen.getByText("Your turn")).toBeInTheDocument();
    expect(screen.getAllByRole("listitem")).toHaveLength(5);
    rerender(<MemoryRouter><SetupStepper entity={entity} incomplete={false} progress={progress} name="Acme" variant="vertical" /></MemoryRouter>);
    expect(screen.getAllByRole("listitem")).toHaveLength(5);
    rerender(<MemoryRouter><SetupStepper entity={entity} incomplete={false} progress={progress} name="Acme" /></MemoryRouter>);
    expect(screen.getByRole("link", { name: "Request activation" })).toBeInTheDocument();
  });
  it("setupSteps adds who acts and marks the current step", () => {
    const steps = setupSteps(entity, { incomplete: false, progress });
    expect(steps.map((x) => x.actor)).toEqual(["You", "You", "You", "Zoiko", "You, then Zoiko"]);
    expect(steps.filter((x) => x.current).map((x) => x.n)).toEqual([3]);
  });
});
