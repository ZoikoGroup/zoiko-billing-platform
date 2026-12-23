import { describe, it, expect } from "vitest";
import { collect, retryPlan } from "../../e2e/run-e2e.mjs";

const MARK = "E2E-CHUNK-LOAD-ERROR http://127.0.0.1:5183/x";
const t = (title, status, stdout = "") => ({ title, ok: true, tests: [{ status, results: [{ stdout: stdout ? [{ text: stdout }] : [] }] }] });
const report = (specs) => ({ suites: [{ file: "a.spec.js", specs, suites: [] }] });

describe("e2e retry only for chunk-load failures", () => {
  it("collects status and the chunk marker per test", () => {
    const tests = collect(report([t("one", "expected"), t("two", "unexpected", MARK)]));
    expect(tests).toEqual([
      { title: "one", file: "a.spec.js", status: "expected", chunk: false },
      { title: "two", file: "a.spec.js", status: "unexpected", chunk: true },
    ]);
  });
  it("retries the failed test and the ones that did not run after it, when every failure is a chunk-load failure", () => {
    const tests = collect(report([t("one", "expected"), t("two", "unexpected", MARK), t("three", "skipped")]));
    expect(retryPlan(tests)).toEqual(["two", "three"]);
  });
  it("never retries when any failure has another cause, or when nothing failed", () => {
    expect(retryPlan(collect(report([t("two", "unexpected", MARK), t("three", "unexpected")])))).toBeNull();
    expect(retryPlan(collect(report([t("one", "expected")])))).toBeNull();
  });
});
