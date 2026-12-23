// Guard: a time of day from the API ("2026-12-23T06:54:00", no zone) is UTC. `new Date(<that string>)` reads it as the
// viewer's local time, so every page shows the wrong time by the viewer's UTC offset. Use parseInstant / formatDisplayDateTime /
// formatRelativeTime from utils/billing-helpers instead.
//
// This is a ratchet: a file listed in raw-server-dates.baseline.json may never go ABOVE its number, and a file that is not listed
// may have none. The baseline is empty now (all 61 older uses were converted on 23 Dec 2026); keep it that way. When you convert one, lower its number (run
// `UPDATE_RAW_DATES_BASELINE=1 npx vitest run src/utils/no-raw-server-dates` to rewrite the file). A line that is a genuine
// calendar date or a client-made value can carry `// utc-ok` to be skipped.
import { describe, expect, it } from "vitest";
import fs from "node:fs";
import path from "node:path";

// vitest runs from frontend/ (jsdom makes import.meta.url an http address)
const SRC = path.resolve(process.cwd(), "src");
const BASELINE = path.join(SRC, "utils", "raw-server-dates.baseline.json");
const NAMED = /(_at|At|_date|Date|imestamp|_time|Time|_until|_from|_on)$/;
const RAW = /new Date\(\s*([A-Za-z_$][\w$]*(?:\??\.[A-Za-z_$][\w$]*)*)\s*(?:\|\||\?\?|\))/g;

export function rawServerDateCount(source) {
  let n = 0;
  for (const line of source.split("\n")) {
    if (line.includes("utc-ok")) continue;
    for (const m of line.matchAll(RAW)) if (NAMED.test(m[1])) n += 1;
  }
  return n;
}

function walk(dir, out = []) {
  for (const e of fs.readdirSync(dir, { withFileTypes: true })) {
    const p = path.join(dir, e.name);
    if (e.isDirectory()) { if (e.name !== "__tests__" && e.name !== "node_modules") walk(p, out); }
    else if (/\.(js|jsx)$/.test(e.name) && !/\.(test|spec)\.jsx?$/.test(e.name)) out.push(p);
  }
  return out;
}

function scan() {
  const found = {};
  for (const f of walk(SRC)) {
    const n = rawServerDateCount(fs.readFileSync(f, "utf8"));
    if (n) found[path.relative(SRC, f).split(path.sep).join("/")] = n;
  }
  return found;
}

describe("no new raw new Date(<server string>)", () => {
  it("the detector sees raw parses and ignores the safe forms", () => {
    expect(rawServerDateCount("const d = new Date(row.created_at);")).toBe(1);
    expect(rawServerDateCount("const d = new Date(a?.checked_at || 0);")).toBe(1);
    expect(rawServerDateCount("const d = new Date(s.start_date ?? x);")).toBe(1);
    expect(rawServerDateCount("const d = parseInstant(row.created_at);")).toBe(0);
    expect(rawServerDateCount("const d = new Date(Date.now() + 5);")).toBe(0);
    expect(rawServerDateCount("const d = new Date();")).toBe(0);
    expect(rawServerDateCount("const d = new Date(row.created_at); // utc-ok: client value")).toBe(0);
  });

  it("no file has more raw parses than its baseline", () => {
    const found = scan();
    if (process.env.UPDATE_RAW_DATES_BASELINE) {
      fs.writeFileSync(BASELINE, `${JSON.stringify(found, null, 2)}\n`);
      return;
    }
    const base = JSON.parse(fs.readFileSync(BASELINE, "utf8"));
    const worse = Object.entries(found).filter(([f, n]) => n > (base[f] || 0)).map(([f, n]) => `${f}: ${n} (allowed ${base[f] || 0})`);
    expect(worse, `Use parseInstant / formatDisplayDateTime / formatRelativeTime from utils/billing-helpers, not new Date(<server string>):\n${worse.join("\n")}`).toEqual([]);
  }, 60000);   // reads every source file; slow on a busy machine
});
