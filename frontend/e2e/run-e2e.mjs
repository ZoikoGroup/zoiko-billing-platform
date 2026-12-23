// Runs the local e2e suite and retries, ONCE, only the tests that failed because a lazily loaded page file could not be
// fetched ("Failed to fetch dynamically imported module", seen on low-memory machines). Any other failure is reported as is
// and never re-run. Usage (from frontend/):  node e2e/run-e2e.mjs [playwright test arguments, e.g. a spec name]
// Tests that did not run because an earlier test of the same serial spec failed are re-run together with the failed one.
import { spawnSync } from "node:child_process";
import { readFileSync, existsSync, rmSync } from "node:fs";
import { resolve } from "node:path";

// Relative to frontend/ (run from there): a path with spaces would break the Windows shell call.
const CONFIG = "e2e/playwright.config.js";
const REPORT = resolve(process.cwd(), "test-results/e2e-report.json");   // absolute: Playwright resolves a relative one against the config folder
const MARKER = "E2E-CHUNK-LOAD-ERROR";
const npx = process.platform === "win32" ? "npx.cmd" : "npx";

function run(extra) {
  if (existsSync(REPORT)) rmSync(REPORT);
  const r = spawnSync(npx, ["playwright", "test", "-c", CONFIG, "--reporter=list,json", ...extra], {
    stdio: "inherit", shell: process.platform === "win32", env: { ...process.env, PLAYWRIGHT_JSON_OUTPUT_NAME: REPORT },
  });
  return r.status ?? 1;
}

/** Walks the JSON report: [{ title, file, status, chunk }] for every test, `chunk` = its last attempt printed the marker. */
export function collect(report) {
  const out = [];
  const walk = (suite, file) => {
    for (const spec of suite.specs || []) {
      for (const t of spec.tests || []) {
        const res = t.results?.[t.results.length - 1];
        const text = (res?.stdout || []).map((x) => x.text || "").join("");
        out.push({ title: spec.title, file: spec.file || file, status: t.status, chunk: text.includes(MARKER) });
      }
    }
    for (const s of suite.suites || []) walk(s, s.file || file);
  };
  for (const s of report.suites || []) walk(s, s.file);
  return out;
}

/** The titles to run again, or null when any failure is NOT a chunk-load failure (or nothing failed). */
export function retryPlan(tests) {
  const failed = tests.filter((t) => t.status === "unexpected" || t.status === "flaky");
  if (!failed.length || failed.some((t) => !t.chunk)) return null;
  const files = new Set(failed.map((t) => t.file));
  return tests.filter((t) => files.has(t.file) && (t.status === "unexpected" || t.status === "skipped")).map((t) => t.title);
}

if (typeof process !== "undefined" && /run-e2e\.mjs$/.test(process.argv[1] || "")) {
  const args = process.argv.slice(2);
  let code = run(args);
  if (code !== 0 && existsSync(REPORT)) {
    const titles = retryPlan(collect(JSON.parse(readFileSync(REPORT, "utf8"))));
    if (titles) {
      console.log(`\nRe-running once, only because the page file failed to load (${titles.length} test(s)).`);
      const esc = (s) => s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
      code = run([...args, "--grep", titles.map(esc).join("|")]);
    }
  }
  process.exit(code);
}
