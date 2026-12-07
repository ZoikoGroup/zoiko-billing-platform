import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";

import { api, clearSession, setSession, userFacingErrorMessage } from "./api";
import { __resetErrorReferences, errorReference, errorReferenceFor, formatReference } from "./errorReference";
import { ErrorState } from "../components/billing-shared";
import { InlineError } from "../modules/tax-control-center/shared";

// R3-15: the shared backend error envelope {code, message, correlation_id, retryable}: the safe message and
// "Reference: <id>" are shown; nothing else about the failure is.

function jsonResponse(status, body) {
  return Promise.resolve({ ok: false, status, headers: { get: () => "application/json" }, json: () => Promise.resolve(body) });
}
const futureJwt = () => `${btoa('{"alg":"HS256"}')}.${btoa(JSON.stringify({ exp: Math.floor(Date.now() / 1000) + 3600 }))}.sig`;
const conflict = {
  success: false, error: "REVISION_CONFLICT", code: "REVISION_CONFLICT", retryable: false,
  message: "The invoice changed since you loaded it. Reload it and finalize again.",
  detail: "The invoice changed since you loaded it. Reload it and finalize again.",
  request_id: "corr-409", correlation_id: "corr-409",
};

describe("api client reads the envelope", () => {
  beforeEach(() => { __resetErrorReferences(); clearSession(); setSession({ accessToken: futureJwt(), refreshToken: "r", user: { id: 1 } }); });
  afterEach(() => { vi.unstubAllGlobals(); clearSession(); });

  it("keeps the safe message, code, retryable flag and correlation id on the thrown error", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(jsonResponse(409, conflict)));
    const err = await api.post("/billing/invoices/1/finalize", {}).catch((e) => e);
    expect(err.message).toBe(conflict.message);
    expect(err.code).toBe("REVISION_CONFLICT");
    expect(err.retryable).toBe(false);
    expect(err.correlationId).toBe("corr-409");
    expect(errorReference(err)).toBe("corr-409");
    expect(errorReferenceFor(err.message)).toBe("corr-409");
  });

  it("an older body with only request_id still yields a reference", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(jsonResponse(500, { success: false, error: "INTERNAL_SERVER_ERROR", message: "Something went wrong.", request_id: "req-9" })));
    const err = await api.get("/x").catch((e) => e);
    expect(err.correlationId).toBe("req-9");
  });

  it("a 422 envelope shows the field messages, not the generic text", () => {
    const body = { success: false, error: "VALIDATION_ERROR", code: "VALIDATION_ERROR", message: "The request contains invalid or missing fields.", retryable: false,
      detail: [{ loc: ["body", "seller_entity_id"], msg: "Field required", type: "missing" }], correlation_id: "c" };
    expect(userFacingErrorMessage(422, body)).toBe("Seller entity id: Field required");
  });

  it("a plain body with no ids yields no reference", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(jsonResponse(404, { detail: "Not found" })));
    const err = await api.get("/x").catch((e) => e);
    expect(errorReference(err)).toBeNull();
    expect(formatReference(null)).toBe("");
  });
});

describe("error display shows the reference", () => {
  beforeEach(() => __resetErrorReferences());

  it("InlineError (tax screens) shows the message and 'Reference: <id>' via the explicit prop", () => {
    render(<InlineError message="Could not save." reference="corr-1" />);
    expect(screen.getByRole("alert")).toHaveTextContent("Could not save.");
    expect(screen.getByText("Reference: corr-1")).toBeInTheDocument();
  });

  it("InlineError finds the reference remembered by the api client for that message", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(jsonResponse(409, conflict)));
    setSession({ accessToken: futureJwt(), refreshToken: "r", user: { id: 1 } });
    const err = await api.post("/billing/invoices/1/finalize", {}).catch((e) => e);
    vi.unstubAllGlobals();
    render(<InlineError message={err.message} />);
    expect(screen.getByText("Reference: corr-409")).toBeInTheDocument();
  });

  it("no reference line when there is none", () => {
    render(<InlineError message="Plain failure." />);
    expect(screen.queryByTestId("error-reference")).toBeNull();
  });

  it("ErrorState shows the message and reference", () => {
    render(<ErrorState message="Server trouble." reference="corr-7" />);
    expect(screen.getByText("Server trouble.")).toBeInTheDocument();
    expect(screen.getByText("Reference: corr-7")).toBeInTheDocument();
  });
});
