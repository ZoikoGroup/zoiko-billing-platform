import { describe, it, expect } from "vitest";
import { plainMessage, plainFieldErrors } from "./geo";

describe("plainMessage (UX-009)", () => {
  it("turns validator wording into plain words", () => {
    expect(plainMessage("Legal name: String should have at most 255 characters, City: String should have at most 100 characters"))
      .toBe("Legal name must be 255 characters or fewer; City must be 100 characters or fewer");
    expect(plainMessage("Email: Field required")).toBe("Email is required");
  });
  it("leaves ordinary messages alone", () => {
    expect(plainMessage("That code is already used.")).toBe("That code is already used.");
  });
  it("plainFieldErrors never shows the validator wording", () => {
    const out = plainFieldErrors(new Error("Legal name: String should have at most 255 characters"));
    expect(out._form).toBe("Legal name must be 255 characters or fewer");
  });
});
