import { describe, it, expect, vi } from "vitest";
import { fireEvent, render, screen } from "@testing-library/react";
import { useConfirm } from "./common";

// UX-002: legally significant or irreversible actions run only after the user confirms the stated consequence.
function Demo({ run }) {
  const confirm = useConfirm();
  return (
    <div>
      <button onClick={() => confirm.ask({ title: "Revoke it?", message: "It cannot be undone.", confirmLabel: "Revoke", tone: "danger" }, run)}>Revoke</button>
      {confirm.dialog}
    </div>
  );
}

describe("useConfirm", () => {
  it("does not run the action until the user confirms", () => {
    const run = vi.fn();
    render(<Demo run={run} />);
    fireEvent.click(screen.getByRole("button", { name: "Revoke" }));
    expect(run).not.toHaveBeenCalled();
    expect(screen.getByText("It cannot be undone.")).toBeInTheDocument();
    fireEvent.click(screen.getAllByRole("button", { name: "Revoke" }).pop());
    expect(run).toHaveBeenCalledTimes(1);
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("cancel and Esc leave the action unrun", () => {
    const run = vi.fn();
    render(<Demo run={run} />);
    fireEvent.click(screen.getByRole("button", { name: "Revoke" }));
    fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
    expect(run).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "Revoke" }));
    fireEvent.keyDown(document, { key: "Escape" });
    expect(run).not.toHaveBeenCalled();
    expect(screen.queryByRole("dialog")).toBeNull();
  });
});
