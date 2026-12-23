import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";

import { ScrollRow } from "./scroll-row";

const SIZES = { scrollWidth: 600, clientWidth: 300, offsetLeft: 400, offsetWidth: 100 };
const saved = {};
function fakeLayout() {
  Object.entries(SIZES).forEach(([k, v]) => {
    saved[k] = Object.getOwnPropertyDescriptor(HTMLElement.prototype, k);
    Object.defineProperty(HTMLElement.prototype, k, { configurable: true, get: () => v });
  });
}
afterEach(() => {
  cleanup();
  Object.entries(saved).forEach(([k, d]) => { if (d) Object.defineProperty(HTMLElement.prototype, k, d); else delete HTMLElement.prototype[k]; });
});

const row = () => <ScrollRow activeKey="c"><ul><li><a href="#a">A</a></li><li><a href="#c" aria-current="page">C</a></li></ul></ScrollRow>;

describe("ScrollRow", () => {
  it("shows no hint when everything fits", () => {
    render(row());
    expect(screen.queryByTestId("scroll-hint-right")).toBeNull();
    expect(screen.queryByTestId("scroll-hint-left")).toBeNull();
  });

  it("when tabs overflow: the active tab is scrolled into view and the chevron hints show, hidden from assistive tech", () => {
    fakeLayout();
    const { container } = render(row());
    const scroller = container.querySelector(".overflow-x-auto");
    expect(scroller.scrollLeft).toBe(300);                                   // 400 - (300 - 100) / 2: the active tab is centred
    expect(screen.getByTestId("scroll-hint-left")).toHaveAttribute("aria-hidden", "true");   // scrolled, so more on the left
    expect(screen.queryByTestId("scroll-hint-right")).toBeNull();            // at the far end: nothing more on the right
    scroller.scrollLeft = 100;
    fireEvent.scroll(scroller);
    expect(screen.getByTestId("scroll-hint-right")).toHaveAttribute("aria-hidden", "true");
    expect(screen.getByTestId("scroll-hint-left")).toBeInTheDocument();
    scroller.scrollLeft = 0;
    fireEvent.scroll(scroller);
    expect(screen.queryByTestId("scroll-hint-left")).toBeNull();
    expect(screen.getByTestId("scroll-hint-right")).toBeInTheDocument();
  });
});
