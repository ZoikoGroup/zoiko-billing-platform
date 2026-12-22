// Shared helpers for the R3-20 specs. Local only: refuses any base URL that is not loopback.
import { readFileSync } from "node:fs";
import { createRequire } from "node:module";
import { fileURLToPath } from "node:url";

export const PASSWORD = "ZoikoLocal#Demo2026";           // the documented local-only demo password (seed_local_demo.py)
export const WEB = process.env.E2E_BASE_URL || "http://127.0.0.1:5183";

if (!/^https?:\/\/(127\.0\.0\.1|localhost|\[::1\])(:\d+)?$/.test(WEB)) {
  throw new Error(`E2E_BASE_URL must be a loopback URL, got ${WEB}`);
}

/** Log in through the API (same-origin proxy) and put the session where the app reads it, before any page script runs. */
const sessions = new Map();                     // one login per account per run: the API rate-limits repeated logins
export async function loginAs(context, email) {
  if (!sessions.has(email)) {
    // Zoiko staff accounts sign in at /api/auth/staff/login (22 Dec 2026), customers at /api/auth/login. Try the customer
    // endpoint first and fall back to the staff one on a 401, so every existing spec keeps working.
    let res;
    for (const path of ["/api/auth/login", "/api/auth/staff/login"]) {
      for (let attempt = 0; attempt < 6; attempt += 1) {
        res = await context.request.post(`${WEB}${path}`, { data: { email, password: PASSWORD } });
        if (res.status() !== 429) break;
        await new Promise((r) => setTimeout(r, 15_000));
      }
      if (res.status() !== 401) break;
    }
    if (!res.ok()) throw new Error(`login failed for ${email}: ${res.status()}`);
    sessions.set(email, await res.json());
  }
  const body = sessions.get(email);
  await context.addInitScript(([a, r, u]) => {
    localStorage.setItem("zoiko_billing_access", a);
    localStorage.setItem("zoiko_billing_refresh", r);
    localStorage.setItem("zoiko_billing_user", JSON.stringify(u));
  }, [body.access_token, body.refresh_token, body.user]);
  return body;
}

/** Authenticated API call (for set-up and MFA enrolment only; the checks themselves go through the UI). */
export async function api(context, token, method, path, data) {
  const res = await context.request.fetch(`${WEB}${path}`, {
    method, data, headers: { authorization: `Bearer ${token}` },
  });
  return { status: res.status(), body: await res.json().catch(() => null) };
}

// ── RFC 6238 TOTP (SHA-1, 6 digits, 30 s) so a real authenticator code can be produced locally ──
import { createHmac } from "node:crypto";
function base32Decode(s) {
  const alphabet = "ABCDEFGHIJKLMNOPQRSTUVWXYZ234567";
  let bits = "";
  for (const ch of s.replace(/=+$/, "").toUpperCase()) bits += alphabet.indexOf(ch).toString(2).padStart(5, "0");
  const bytes = [];
  for (let i = 0; i + 8 <= bits.length; i += 8) bytes.push(parseInt(bits.slice(i, i + 8), 2));
  return Buffer.from(bytes);
}
export function totp(secret, offsetSteps = 0, now = Date.now()) {
  const counter = Math.floor(now / 30000) + offsetSteps;
  const buf = Buffer.alloc(8);
  buf.writeBigUInt64BE(BigInt(counter));
  const h = createHmac("sha1", base32Decode(secret)).update(buf).digest();
  const o = h[h.length - 1] & 0xf;
  const n = ((h[o] & 0x7f) << 24) | (h[o + 1] << 16) | (h[o + 2] << 8) | h[o + 3];
  return String(n % 1_000_000).padStart(6, "0");
}

// ── axe-core, injected from node_modules (the @axe-core/playwright package is not installed) ──
const axeSource = readFileSync(createRequire(fileURLToPath(import.meta.url)).resolve("axe-core/axe.min.js"), "utf8");
export const WCAG_TAGS = ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"];

/** Run axe on the current page (real browser: colour contrast IS measured here, unlike the jsdom tests). */
export async function runAxe(page, { include } = {}) {
  await page.evaluate(axeSource);
  return page.evaluate(async ([tags, scope]) => {
    const r = await window.axe.run(scope ? { include: [[scope]] } : document, { runOnly: { type: "tag", values: tags } });
    return r.violations.map((v) => ({
      id: v.id, impact: v.impact, help: v.help,
      nodes: v.nodes.slice(0, 5).map((n) => ({ target: n.target.join(" "), html: n.html.slice(0, 160), why: n.failureSummary?.split("\n").slice(1).join(" ") })),
      count: v.nodes.length,
    }));
  }, [WCAG_TAGS, include || null]);
}
