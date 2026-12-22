import React from "react";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import OpsHealthPage from "./OpsHealthPage";

const svc = vi.hoisted(() => ({ getOpsHealth: vi.fn(), getOpsBaseline: vi.fn(), acceptOpsThresholds: vi.fn() }));
vi.mock("../../service/commercialService", () => svc);
const run = vi.hoisted(() => vi.fn());
vi.mock("../tax-control-center/shared", () => ({ useStepUp: () => ({ run, modal: null }) }));

const BASE = {
  method: "proposed = p95 of the daily worst values over 14 days x 1.5; a person must accept it", flag_on: true,
  items: [
    { scope: "ALL", metric: "webhook_backlog", label: "Open webhooks", status: "ready", days_measured: 14, p95: 14, current_threshold: 25, proposed: 21, accepted_threshold: null },
    { scope: "GB", metric: "quote_error_rate", label: "Quote error rate", status: "collecting", days_measured: 3, p95: null, current_threshold: 0.2, proposed: null, note: "Needs 4 more measured day(s).", accepted_threshold: null },
  ],
};

describe("OpsHealthPage baseline panel", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    svc.getOpsHealth.mockResolvedValue({ scopes: [], threshold_status: "provisional", generated_at: "now" });
    svc.getOpsBaseline.mockResolvedValue(BASE);
    run.mockImplementation((fn) => fn({ code: "123456" }));
  });

  it("shows proposals, and only ready rows can be chosen", async () => {
    render(<OpsHealthPage />);
    expect(await screen.findByText("Open webhooks")).toBeTruthy();
    expect(screen.getByText("21")).toBeTruthy();
    expect(screen.getByText("Needs 4 more measured day(s).")).toBeTruthy();
    expect(screen.getByLabelText("Accept GB Quote error rate").disabled).toBe(true);
    expect(screen.getByLabelText("Accept ALL Open webhooks").disabled).toBe(false);
    expect(screen.queryByText(/Accept 1 threshold/)).toBeNull();            // nothing is applied until a person chooses
  });

  it("accepting asks for a reason, goes through the MFA step and sends only scope and metric", async () => {
    svc.acceptOpsThresholds.mockResolvedValue({ accepted: [{ scope: "ALL", metric: "webhook_backlog", threshold: 21 }] });
    render(<OpsHealthPage />);
    fireEvent.click(await screen.findByLabelText("Accept ALL Open webhooks"));
    const button = await screen.findByText(/Accept 1 threshold/);
    expect(button.closest("button").disabled).toBe(true);                    // no reason yet
    fireEvent.change(screen.getByLabelText("Reason"), { target: { value: "baseline reviewed" } });
    fireEvent.click(button);
    await waitFor(() => expect(svc.acceptOpsThresholds).toHaveBeenCalled());
    expect(run).toHaveBeenCalledTimes(1);
    expect(svc.acceptOpsThresholds).toHaveBeenCalledWith({
      items: [{ scope: "ALL", metric: "webhook_backlog" }], factor: 1.5, reason: "baseline reviewed", code: "123456",
    });
    expect(await screen.findByText("Accepted 1 threshold(s).")).toBeTruthy();
  });

  it("says the recorder is off while the flag is off", async () => {
    svc.getOpsBaseline.mockResolvedValue({ ...BASE, flag_on: false, items: [] });
    render(<OpsHealthPage />);
    expect(await screen.findByText(/recorder and the alert emails are OFF/)).toBeTruthy();
    expect(screen.getByText("No samples recorded yet.")).toBeTruthy();
  });
});
