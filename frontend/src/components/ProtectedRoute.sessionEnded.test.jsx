import { act, render, screen } from "@testing-library/react";
import { MemoryRouter, Route, Routes, useLocation } from "react-router-dom";
import { expect, it, vi } from "vitest";

const session = vi.hoisted(() => ({ token: "t" }));
vi.mock("../api/client", async (orig) => ({ ...(await orig()), getAccessToken: () => session.token, getStoredUser: () => ({ role: "finance_approver" }) }));

import ProtectedRoute from "./ProtectedRoute";
import { AUTH_INVALID_EVENT } from "../service/api";

const Login = () => { const { state } = useLocation(); return <p>sign in, back to {state?.from?.pathname}, ended {String(state?.sessionEnded)}</p>; };

it("goes to sign-in when the session ends on an open page, and remembers the page", () => {
  render(<MemoryRouter initialEntries={["/billing/approvals"]}><Routes>
    <Route element={<ProtectedRoute />}><Route path="/billing/approvals" element={<p>inbox</p>} /></Route><Route path="/login" element={<Login />} />
  </Routes></MemoryRouter>);
  expect(screen.getByText("inbox")).toBeInTheDocument();
  session.token = null;
  act(() => { window.dispatchEvent(new CustomEvent(AUTH_INVALID_EVENT)); });
  expect(screen.getByText("sign in, back to /billing/approvals, ended true")).toBeInTheDocument();
});
