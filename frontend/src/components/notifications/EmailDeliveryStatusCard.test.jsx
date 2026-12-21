import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, render, screen } from "@testing-library/react";

const m = vi.hoisted(() => ({ status: vi.fn() }));
vi.mock("../../service/notificationsService", () => ({ notificationsApi: { emailDeliveryStatus: () => m.status() } }));

import EmailDeliveryStatusCard from "./EmailDeliveryStatusCard";
import { formatDisplayDateTime } from "../../utils/billing-helpers";

afterEach(() => cleanup());

describe("EmailDeliveryStatusCard (BUG-26)", () => {
  it("shows the last send with its timezone", async () => {
    const at = "2026-12-07T10:28:58.765288Z";
    m.status.mockResolvedValue({ smtp_configured: true, last_attempt: { status: "SENT", at } });
    render(<EmailDeliveryStatusCard />);
    const shown = formatDisplayDateTime(at, { zone: true });
    expect(shown).toMatch(/Dec 7, 2026, \d+:28 (AM|PM) \S+|Dec 7, 2026, \d+:58 (AM|PM) \S+/);
    expect(await screen.findByText((_, el) => el.tagName === "DD" && el.textContent === `Delivered · ${shown}`)).toBeInTheDocument();
  });
});
