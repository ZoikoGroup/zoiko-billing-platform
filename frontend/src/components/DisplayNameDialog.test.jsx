import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const { patch, auth } = vi.hoisted(() => ({
  patch: vi.fn(),
  auth: { user: { id: 1, email: "pat@zoiko.example", first_name: "Pat", last_name: "" }, updateUser: vi.fn() },
}));
vi.mock("../service/api", () => ({ api: { patch: (...a) => patch(...a) } }));
vi.mock("../context/AuthContext", () => ({ useAuth: () => auth }));

import DisplayNameDialog from "./DisplayNameDialog";
import { __resetErrorReferences, rememberErrorReference } from "../service/errorReference";

beforeEach(() => { patch.mockReset(); auth.updateUser.mockReset(); __resetErrorReferences(); });
afterEach(cleanup);

describe("Change display name (staff profile menu)", () => {
  it("saves the first and last name and updates the signed-in user", async () => {
    patch.mockResolvedValue({ first_name: "Pat", last_name: "Admin" });
    const onClose = vi.fn();
    render(<DisplayNameDialog open onClose={onClose} />);
    expect(screen.getByLabelText(/^First name/)).toHaveValue("Pat");
    expect(screen.getByText(/Name \(pat@zoiko\.example\)/)).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText(/^Last name/), { target: { value: "  Admin " } });
    fireEvent.click(screen.getByRole("button", { name: "Save name" }));
    await waitFor(() => expect(patch).toHaveBeenCalledWith("/api/auth/me/display-name", { first_name: "Pat", last_name: "Admin" }));
    expect(auth.updateUser).toHaveBeenCalledWith({ first_name: "Pat", last_name: "Admin" });
    expect(onClose).toHaveBeenCalled();
  });

  it("shows the server's message with its reference and keeps the dialog open", async () => {
    rememberErrorReference("The name has characters that aren't allowed.", "req-42");
    patch.mockRejectedValue(new Error("The name has characters that aren't allowed."));
    const onClose = vi.fn();
    render(<DisplayNameDialog open onClose={onClose} />);
    fireEvent.click(screen.getByRole("button", { name: "Save name" }));
    expect(await screen.findByText("The name has characters that aren't allowed.")).toBeInTheDocument();
    expect(screen.getByText("Reference: req-42")).toBeInTheDocument();
    expect(onClose).not.toHaveBeenCalled();
  });
});
