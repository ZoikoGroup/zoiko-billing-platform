import { useState } from "react";
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { axe } from "../test/a11y";
import DateInput from "./DateInput";
import { OverflowMenu, Select, menuPlace } from "./billing-ui";
import { dateInWords, parseTypedDate, shortDate } from "../utils/dateText";

/* 28 December 2026: item 51 (row menu), 65 (long select labels) and 66 (dates nobody can misread). */

const VIEW = { width: 1000, height: 800 };
const MENU = { width: 256, height: 180 };
const button = (top) => ({ top, bottom: top + 40, left: 900, right: 940 });

describe("item 51: the row menu", () => {
  it("opens under the button, and above it when there is no room below", () => {
    expect(menuPlace(button(100), MENU, VIEW)).toEqual({ up: false, top: 148, left: 684 });
    expect(menuPlace(button(700), MENU, VIEW)).toEqual({ up: true, top: 512, left: 684 });
  });

  it("always stays inside the window", () => {
    const tiny = menuPlace({ top: 60, bottom: 100, left: 0, right: 30 }, { width: 256, height: 400 }, { width: 320, height: 300 });
    expect(tiny.left).toBeGreaterThanOrEqual(8);
    expect(tiny.top).toBeGreaterThanOrEqual(8);
  });

  const first = vi.fn();
  const Row = () => (
    <div data-testid="scroll-box" style={{ overflow: "hidden", height: 40 }}>
      <OverflowMenu label="Actions for ann@zoiko.example" items={[{ label: "Edit roles", onClick: first }, { label: "Off", disabled: true }, { label: "Deactivate" }]} />
    </div>
  );
  const open = () => {
    render(<Row />);
    const trigger = screen.getByRole("button", { name: "Actions for ann@zoiko.example" });
    trigger.focus();
    fireEvent.click(trigger);
    return trigger;
  };

  it("is drawn outside the table's scroll box, so it cannot be cut off", () => {
    open();
    const menu = screen.getByRole("menu", { name: "Actions for ann@zoiko.example" });
    expect(screen.getByTestId("scroll-box")).not.toContainElement(menu);
    expect(menu.parentElement).toBe(document.body);
    expect(menu.className).toContain("fixed");
  });

  it("focus goes into the menu, arrows move it and skip a disabled item, and Esc returns it to the button", () => {
    const trigger = open();
    const item = (name) => screen.getByRole("menuitem", { name });
    expect(item("Edit roles")).toHaveFocus();
    fireEvent.keyDown(item("Edit roles"), { key: "ArrowDown" });
    expect(item("Deactivate")).toHaveFocus();
    fireEvent.keyDown(item("Deactivate"), { key: "ArrowDown" });
    expect(item("Edit roles")).toHaveFocus();
    fireEvent.keyDown(item("Edit roles"), { key: "End" });
    expect(item("Deactivate")).toHaveFocus();
    fireEvent.keyDown(document.activeElement, { key: "Escape" });
    expect(screen.queryByRole("menu")).toBeNull();
    expect(trigger).toHaveFocus();
  });

  it("closes on a click outside, on Tab, and after choosing an item (focus back on the button)", () => {
    const trigger = open();
    fireEvent.mouseDown(document.body);
    expect(screen.queryByRole("menu")).toBeNull();
    fireEvent.click(trigger);
    fireEvent.keyDown(screen.getByRole("menuitem", { name: "Edit roles" }), { key: "Tab" });
    expect(screen.queryByRole("menu")).toBeNull();
    expect(trigger).toHaveFocus();
    fireEvent.click(trigger);
    fireEvent.click(screen.getByRole("menuitem", { name: "Edit roles" }));
    expect(first).toHaveBeenCalledTimes(1);
    expect(screen.queryByRole("menu")).toBeNull();
    expect(trigger).toHaveFocus();
  });
});

describe("item 65: a long chosen label is shown whole", () => {
  const LONG = "Digital services (for example software or SaaS)";
  it("the whole label is drawn wrapped and is the hover text; a short one is left as it was", () => {
    const options = [{ value: "d", label: LONG }, { value: "s", label: "Services" }];
    const { rerender } = render(<Select aria-label="Supply type" value="d" options={options} onChange={() => {}} />);
    const select = screen.getByLabelText("Supply type");
    expect(select).toHaveAttribute("title", LONG);
    expect(select.parentElement).toHaveAttribute("data-label", LONG);
    expect(select).toHaveDisplayValue(LONG);
    expect(screen.getAllByText(LONG)).toHaveLength(1);              // only the option: nothing is read out twice
    rerender(<Select aria-label="Supply type" value="s" options={options} onChange={() => {}} />);
    expect(select).toHaveAttribute("title", "Services");
    expect(select.parentElement).not.toHaveAttribute("data-label");
  });
});

describe("item 66: dates", () => {
  afterEach(() => vi.restoreAllMocks());

  it("reads a month as a word or ISO, and refuses a date that could mean two days", () => {
    expect(parseTypedDate("28 Dec 2026")).toEqual({ iso: "2026-12-28" });
    expect(parseTypedDate("28 december 2026")).toEqual({ iso: "2026-12-28" });
    expect(parseTypedDate("Dec 28, 2026")).toEqual({ iso: "2026-12-28" });
    expect(parseTypedDate("2026-12-28")).toEqual({ iso: "2026-12-28" });
    expect(parseTypedDate("28/12/2026")).toEqual({ iso: "2026-12-28" });
    expect(parseTypedDate("03/04/2026").error).toMatch(/two different dates/);
    expect(parseTypedDate("31 Feb 2026").error).toBeTruthy();
    expect(dateInWords("2026-12-28")).toBe("28 December 2026");
    expect(shortDate("2026-12-28")).toBe("28 Dec 2026");
  });

  it("shows 28 Dec 2026, never mm/dd/yyyy, with the date in words and ISO underneath", async () => {
    const { container } = render(<><label htmlFor="d">Start date</label><DateInput id="d" value="2026-12-28" onChange={() => {}} /></>);
    const field = screen.getByLabelText("Start date");
    expect(field).toHaveDisplayValue("28 Dec 2026");
    expect(field).toHaveAttribute("type", "text");
    expect(screen.getByTestId("date-in-words")).toHaveTextContent("28 December 2026 · 2026-12-28");
    expect(field).toHaveAccessibleDescription("28 December 2026 · 2026-12-28");
    expect((await axe(container)).violations).toEqual([]);
  });

  it("typing gives the form an ISO date; an unclear one gives none and says why on leaving the field", () => {
    const onChange = vi.fn();
    render(<><label htmlFor="d">Start date</label><DateInput id="d" value="" onChange={onChange} /></>);
    const field = screen.getByLabelText("Start date");
    fireEvent.change(field, { target: { value: "4 Jan 2027" } });
    expect(onChange.mock.calls.at(-1)[0].target.value).toBe("2027-01-04");
    fireEvent.change(field, { target: { value: "03/04/2026" } });
    fireEvent.blur(field);
    expect(screen.getByRole("alert")).toHaveTextContent("Write the month as a word, like 28 Dec 2026.");
    expect(field).toBeInvalid();
  });

  it("a value cleared or set from outside replaces what was typed; half a date does not wipe itself", () => {
    let set;
    const Form = () => { const [v, setV] = useState(""); set = setV; return <><label htmlFor="d">Start date</label><DateInput id="d" value={v} onChange={(e) => setV(e.target.value)} /></>; };
    render(<Form />);
    const field = screen.getByLabelText("Start date");
    fireEvent.change(field, { target: { value: "4 Jan 2027" } });
    fireEvent.change(field, { target: { value: "4 Jan 20" } });
    expect(field).toHaveValue("4 Jan 20");
    fireEvent.change(field, { target: { value: "4 Jan 2028" } });
    act(() => set(""));
    expect(field).toHaveValue("");
    act(() => set("2026-12-01"));
    expect(field).toHaveValue("1 Dec 2026");
  });

  it("the calendar button opens the native picker, and a date picked there is used", () => {
    const onChange = vi.fn();
    const { container } = render(<><label htmlFor="d">Start date</label><DateInput id="d" value="" onChange={onChange} /></>);
    const picker = container.querySelector("[data-date-picker]");
    picker.showPicker = vi.fn();
    fireEvent.click(screen.getByRole("button", { name: "Open calendar" }));
    expect(picker.showPicker).toHaveBeenCalled();
    fireEvent.change(picker, { target: { value: "2027-02-01" } });
    expect(onChange.mock.calls.at(-1)[0].target.value).toBe("2027-02-01");
  });

  it("a date before the earliest allowed one is refused in words", async () => {
    render(<><label htmlFor="d">Start date</label><DateInput id="d" value="2026-01-01" min="2026-04-01" onChange={() => {}} /></>);
    await waitFor(() => expect(within(document.body).getByRole("alert")).toHaveTextContent("Choose 1 Apr 2026 or later."));
  });
});
