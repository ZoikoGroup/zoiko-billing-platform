import { describe, it, expect, vi, afterEach } from "vitest";
import { render, screen, fireEvent, cleanup } from "@testing-library/react";
import { MemoryRouter, Routes, Route, useLocation } from "react-router-dom";
import { KpiGrid, KpiCard } from "./KpiGrid";

function Where() { const l = useLocation(); return <div data-testid="where">{l.pathname}{l.search}</div>; }
afterEach(() => cleanup());

describe("KpiCard", () => {
  it("a linked card is a keyboard button named 'Label: value' that navigates", () => {
    render(
      <MemoryRouter initialEntries={["/"]}>
        <Routes>
          <Route path="/" element={<KpiGrid><KpiCard label="Active" value="12" to="/x?status=active" tooltip="Active records" /></KpiGrid>} />
          <Route path="*" element={<Where />} />
        </Routes>
      </MemoryRouter>,
    );
    const card = screen.getByRole("button", { name: "Active: 12. Active records" });
    expect(card).toHaveAttribute("tabindex", "0");
    expect(screen.getByRole("tooltip")).toHaveTextContent("Active records");
    fireEvent.keyDown(card, { key: "Enter" });
    expect(screen.getByTestId("where")).toHaveTextContent("/x?status=active");
  });

  it("a filter card reports its pressed state; a plain card is not a button", () => {
    const onClick = vi.fn();
    render(
      <MemoryRouter>
        <KpiCard label="Inactive" value={3} onClick={onClick} active ariaLabel="Show inactive customers" progress={40} />
        <KpiCard label="Revenue" value="$1K" />
      </MemoryRouter>,
    );
    const card = screen.getByRole("button", { name: "Show inactive customers" });
    expect(card).toHaveAttribute("aria-pressed", "true");
    fireEvent.click(card);
    expect(onClick).toHaveBeenCalledTimes(1);
    expect(screen.getAllByRole("button")).toHaveLength(1);
  });
});
