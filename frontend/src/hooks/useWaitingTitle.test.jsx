import { afterEach, expect, it } from "vitest";
import { render } from "@testing-library/react";
import useWaitingTitle, { waitingTitle } from "./useWaitingTitle";

const T = ({ on = true, n, path }) => { useWaitingTitle(on, n, path); return null; };
afterEach(() => { document.title = ""; });

it("the browser tab carries the number that waits (item 301)", () => {
  expect(waitingTitle(3, "/billing/approvals")).toBe("(3) Approvals");
  expect(waitingTitle(3, "/billing/my-work")).toBe("(3) My work");
  expect(waitingTitle(0, "/billing/my-work")).toBe("My work");
  expect(waitingTitle(undefined, "/billing/invoices")).toBe("Zoiko Billing");
});

it("follows the count, and gives the old title back when it goes", () => {
  document.title = "Before";
  const { rerender, unmount } = render(<T n={3} path="/billing/approvals" />);
  expect(document.title).toBe("(3) Approvals");
  rerender(<T n={2} path="/billing/approvals" />);
  expect(document.title).toBe("(2) Approvals");
  unmount();
  expect(document.title).toBe("Before");
});

it("does nothing for other roles", () => {
  document.title = "Before";
  render(<T on={false} n={3} path="/billing/approvals" />);
  expect(document.title).toBe("Before");
});
