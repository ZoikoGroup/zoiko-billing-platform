import { describe, expect, it } from "vitest";
import cases from "./numberMatch.cases.json";
import { sameAddress, sameName } from "./numberMatch";

describe("numberMatch (item 341), the same cases as the server", () => {
  it.each(cases.map((c) => [c.field, c.shown, c.same, c.known]))("%s %s -> %s", (field, shown, same, known) => {
    expect((field === "name" ? sameName : sameAddress)(shown, known)).toBe(same);
  });
});
