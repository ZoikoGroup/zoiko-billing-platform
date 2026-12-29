import { act, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { expect, it, vi } from "vitest";

const api = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn() }));
vi.mock("../service/api", () => ({ api }));

import useApprovalCounts from "./useApprovalCounts";
import { rejectItem } from "../service/approvalsService";

const Badge = () => <output>{useApprovalCounts(true).total}</output>;

it("the sidebar number follows a decision at once (item 124)", async () => {
  api.get.mockResolvedValueOnce({ waiting_for_me: 7 }).mockResolvedValue({ waiting_for_me: 6 });
  api.post.mockResolvedValue({});
  render(<MemoryRouter><Badge /></MemoryRouter>);
  await waitFor(() => expect(screen.getByRole("status")).toHaveTextContent("7"));
  await act(() => rejectItem("credit_note", 1, "Wrong invoice picked"));
  await waitFor(() => expect(screen.getByRole("status")).toHaveTextContent("6"));
});
