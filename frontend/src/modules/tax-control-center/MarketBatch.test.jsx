import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("./taxRegistryService", async (orig) => ({ ...(await orig()), decideMarkets: vi.fn() }));
import { MarketBatch, marketGroups } from "./MarketBatch";
import { SourceFallbacks } from "./MarketAvailabilityScreen";
import { SourceDependencies } from "./RulePackDetail";
import { decideMarkets } from "./taxRegistryService";
import { axe } from "../../test/a11y";
import { api } from "../../service/api";
import { useActions, versionDone } from "./guide";

/* Items 223 (several markets on one screen) and 230 (which evidence is used), 29 December 2026. */
const m = (id, country = "AU") => ({ id, country, name: `#${id} · ${country} GST` });
const group = marketGroups([m(1), m(2), m(3), m(9, "GB")], { country: (i) => i.country })[0];
const show = (props = {}) => {
  const onDone = vi.fn();
  render(<MarketBatch group={group} actions={["approve", "reject"]} labelOf={(i) => i.name} contentOf={(i) => <p>Gates of {i.id}</p>} onDone={onDone} {...props} />);
  fireEvent.click(screen.getByRole("button", { name: /together/ }));
  return onDone;
};
beforeEach(() => vi.clearAllMocks());

describe("several markets of one country (item 223)", () => {
  it("groups by country, and one alone is not a batch", () => {
    expect(group.items.map((i) => i.id)).toEqual([1, 2, 3]);
    expect(marketGroups([m(1), m(9, "GB")], { country: (i) => i.country })).toEqual([]);
  });

  it("shows every market's content, needs a reason, and leaves out what was unticked", async () => {
    decideMarkets.mockResolvedValue({ items: [{ id: 1, result: "approved" }, { id: 3, result: "approved" }] });
    const onDone = show();
    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).getByText("Gates of 2")).toBeInTheDocument();
    expect(await axe(dialog)).toHaveNoViolations();
    expect(within(dialog).getByRole("button", { name: "Approve all 3" })).toBeDisabled();
    fireEvent.change(within(dialog).getByLabelText(/Reason/), { target: { value: "Gates checked against the register" } });
    fireEvent.click(within(dialog).getByRole("checkbox", { name: /#2/ }));
    fireEvent.click(within(dialog).getByRole("button", { name: "Approve 2 of 3" }));
    await waitFor(() => expect(decideMarkets).toHaveBeenCalledWith("approve", { ids: [1, 3], reason: "Gates checked against the register" }));
    await waitFor(() => expect(onDone).toHaveBeenCalledWith("Approved 2 of 2 markets of Australia. Next: publish them."));
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("one can be rejected alone, and one the server refuses is named while the rest go ahead", async () => {
    decideMarkets.mockResolvedValue({ items: [{ id: 2, label: "#2", result: "error", message: "You submitted this market." }] });
    show();
    const dialog = await screen.findByRole("dialog");
    for (const n of [/#1/, /#3/]) fireEvent.click(within(dialog).getByRole("checkbox", { name: n }));
    fireEvent.change(within(dialog).getByLabelText(/Reason/), { target: { value: "Gate 07 names another market" } });
    fireEvent.click(within(dialog).getByRole("button", { name: "Reject 1 of 3" }));
    expect(await within(dialog).findByRole("alert")).toHaveTextContent("#2: You submitted this market.");
    expect(decideMarkets).toHaveBeenCalledWith("reject", expect.objectContaining({ ids: [2] }));
  });
});

describe("which evidence is used (item 230)", () => {
  const text = "Using AU-10 rev 20; rev 21 has no captured evidence yet";
  it("is said on the market gates and on the rule pack, and nothing is said without a fallback", () => {
    const { container } = render(<><SourceFallbacks version={{ source_fallbacks: [{ gate: "legal_source", message: text }] }} />
      <SourceDependencies deps={[{ handoff_ref: "AU-10", approved: true, fallback: text }, { handoff_ref: "AU-11", approved: true, fallback: null }]} /></>);
    expect(container.querySelectorAll('[data-testid="source-fallback"]')).toHaveLength(2);
    expect(screen.getAllByText(new RegExp(text))).toHaveLength(2);
  });
});

describe("who a request went to (item 222)", () => {
  it("is said in the message after Submit, from the same list as My actions", async () => {
    const get = vi.spyOn(api, "get").mockResolvedValue({ text: "Sent to info@example.com and 1 other", link: null });
    const toast = { show: vi.fn() };
    function Probe() {
      const a = useActions({ toast, done: versionDone("market_availability") });
      return <button onClick={() => a.act("submit", () => Promise.resolve({ id: 9, status: "IN_APPROVAL" }))}>go</button>;
    }
    render(<Probe />);
    fireEvent.click(screen.getByRole("button", { name: "go" }));
    await waitFor(() => expect(toast.show).toHaveBeenLastCalledWith(expect.stringContaining("Sent to info@example.com and 1 other."), expect.objectContaining({ to: "/super-admin/tax/inbox?item=market_availability-9" })));
    expect(get).toHaveBeenCalledWith("/api/super-admin/my-actions/sent-to", { params: { key: "market_availability:9" } });
    get.mockRestore();
  });
});
