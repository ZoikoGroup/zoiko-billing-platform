import { cleanup, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, expect, it } from "vitest";
import RegistrationSuccessPage from "./RegistrationSuccessPage";

afterEach(cleanup);
const show = (state) => render(<MemoryRouter initialEntries={[{ pathname: "/register/success", state: { organizationName: "Acme", email: "a@example.com", startMode: "trial", ...state } }]}><RegistrationSuccessPage /></MemoryRouter>);

it("item 279: says the trial started only when the server attached one", () => {
  show({ trialEndsAt: "2027-01-13T10:00:00" });
  expect(screen.getByText(/trial has started and runs until .*2027/)).toBeInTheDocument();
  cleanup();
  show({ trialEndsAt: null });
  expect(screen.queryByText(/has started/)).toBeNull();
  expect(screen.getByRole("status")).toHaveTextContent("the free trial could not be started yet");
});
