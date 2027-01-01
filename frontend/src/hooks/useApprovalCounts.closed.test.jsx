import { cleanup, renderHook } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, expect, it, vi } from "vitest";

vi.mock("../service/approvalsService", () => ({ getApprovalCounts: vi.fn() }));
import { getApprovalCounts } from "../service/approvalsService";
import useApprovalCounts from "./useApprovalCounts";

afterEach(() => { vi.unstubAllGlobals(); cleanup(); });

// CI once failed here: the answer came after the page (and its window) had gone, and the counter still tried to show it.
it.each(["an answer", "a failure"])("%s that comes after the page has closed is ignored", async (what) => {
  let settle;
  getApprovalCounts.mockImplementation(() => new Promise((yes, no) => { settle = () => (what === "a failure" ? no(new Error("offline")) : yes({ waiting_for_me: 3 })); }));
  const { unmount } = renderHook(() => useApprovalCounts(true), { wrapper: MemoryRouter });
  await vi.waitFor(() => expect(settle).toBeTypeOf("function"));
  unmount();
  const late = vi.fn();
  process.on("unhandledRejection", late);
  vi.stubGlobal("window", undefined);
  settle();
  await new Promise((r) => { setTimeout(r, 30); });
  process.off("unhandledRejection", late);
  expect(late).not.toHaveBeenCalled();
});
