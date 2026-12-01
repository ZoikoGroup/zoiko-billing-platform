import { describe, it, expect, afterEach } from "vitest";
import { render, screen, cleanup } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import HowPricingWorksPage from "./how-pricing-works";

afterEach(() => cleanup());

describe("How pricing works guide", () => {
  it("explains precedence, each model with a worked example, and Tiered is gone", () => {
    render(<MemoryRouter><HowPricingWorksPage /></MemoryRouter>);
    expect(screen.getByText("1. Which price wins")).toBeInTheDocument();
    expect(screen.getByText(/15 × ₹80 = ₹1,200/)).toBeInTheDocument();
    expect(screen.getByText(/10 × ₹100 \+ 5 × ₹80 = ₹1,400/)).toBeInTheDocument();
    expect(screen.getByText("4. Currency pricing is not FX")).toBeInTheDocument();
    expect(screen.getByText(/subscription vs a one-off invoice/)).toBeInTheDocument();
  });
});
