/**
 * Plain-language presentation for the Configuration Governance inventory
 * (GET /api/super-admin/configuration). The backend reports raw keys,
 * JSON-encoded values and audit codes; this module turns them into words a
 * non-engineer Super Admin can read. Nothing here changes what a value IS —
 * every raw key, value and code is still shown, as secondary text or in the
 * row's technical-details tooltip.
 */

// ── Sections ───────────────────────────────────────────────────────────────

export const SECTION_COPY = {
  platform_setting: {
    title: "Platform settings",
    tagline: "Switches an admin can change",
    explainer:
      "Settings stored by the platform that a Super Admin can change from the relevant admin screen — for example, how strictly tax certification is enforced in each area. Every change is recorded with who made it and when.",
    noun: ["setting", "settings"],
  },
  operational_threshold: {
    title: "Operational thresholds",
    tagline: "Built-in limits",
    explainer:
      "Limits and timings built into the platform's code — for example, how quickly an alert must be acknowledged, by urgency. They are shown exactly as the platform applies them. Changing one needs a code release.",
    noun: ["limit", "limits"],
  },
  environment_capability: {
    title: "Environment capabilities",
    tagline: "Connected services",
    explainer:
      "Outside services this server relies on — the database, email, Stripe and so on — and whether each one is set up on this server. Passwords, keys and other secret values are never shown.",
    noun: ["service", "services"],
  },
};

// The three choices a tax-certification enforcement setting can take.
export const ENFORCEMENT_MODES = {
  off: {
    label: "Off",
    help: "Not checked.",
    pill: "bg-slate-100 text-slate-700 ring-slate-200",
  },
  audit: {
    label: "Audit",
    help: "Checked and logged, but not blocked.",
    pill: "bg-amber-50 text-amber-800 ring-amber-200",
  },
  enforce: {
    label: "Enforce",
    help: "Blocked if not certified.",
    pill: "bg-emerald-50 text-emerald-800 ring-emerald-200",
  },
};

// ── Known keys ─────────────────────────────────────────────────────────────

const TAX_CERT_PREFIX = "tax_cert_enforce_";

const TAX_CERT_AREAS = {
  payments: { area: "Online payments", what: "online card payments for a seller" },
  tax_native: { area: "Built-in tax rules", what: "tax calculated with the platform's own tax rules" },
  tax_provider: { area: "External tax provider", what: "tax calculated by an external tax provider" },
  tenant_managed: { area: "Organization-managed tax", what: "tax rates an organization configures itself" },
  e_invoice: { area: "E-invoicing", what: "registering invoices with a government e-invoicing system" },
  reporting: { area: "Tax reporting exports", what: "tax reporting exports" },
};

const SEVERITY_LABELS = { p0: "Critical", p1: "High", p2: "Medium", p3: "Low" };

// title / description / unit / optional value formatter override.
export const KNOWN_KEYS = {
  // Operational thresholds
  "attention.sla_ack_target_minutes": {
    title: "Alert acknowledgement targets",
    description: "How quickly an alert must be acknowledged, by urgency.",
    unit: "minutes",
  },
  "attention.sla_mitigate_target_minutes": {
    title: "Alert resolution targets",
    description: "How quickly an alert must be brought under control, by urgency.",
    unit: "minutes",
  },
  "circuit_breaker.default_auto_expire_minutes": {
    title: "Emergency pause — default length",
    description: "How long an emergency pause stays on before it lifts by itself, unless a different length is chosen.",
    unit: "minutes",
  },
  "circuit_breaker.auto_expire_bounds_minutes": {
    title: "Emergency pause — allowed length",
    description: "The shortest and longest time an emergency pause can be set for. Permanent pauses are not allowed.",
    unit: "minutes",
  },
  "privileged_access.max_grant_minutes": {
    title: "Temporary customer access — maximum length",
    description: "The longest a Super Admin can be given temporary access to a customer's account, whatever is requested.",
    unit: "minutes",
  },
  "privileged_access.step_up_window_minutes": {
    title: "Identity re-check window",
    description: "How recent a two-factor (MFA) check must be before temporary customer access is switched on.",
    unit: "minutes",
  },
  "freshness.stale_multiplier": {
    title: "Data freshness — when data counts as out of date",
    description: "Data is marked out of date once it is this many times older than its normal refresh interval.",
    unit: "multiplier",
  },
  "freshness.unknown_multiplier": {
    title: "Data freshness — when data counts as unknown",
    description: "Past this many times its normal refresh interval, data is shown as unknown — never as healthy.",
    unit: "multiplier",
  },
  "api.p95_latency_budget_ms": {
    title: "Admin response-time target",
    description: "95% of Super Admin requests should be handled within this time.",
    unit: "ms",
  },
  "api.metrics_window_seconds": {
    title: "Performance measurement period",
    description: "Response times and error rates are measured over this rolling period.",
    unit: "seconds",
  },
  "search.max_results_per_type": {
    title: "Global search — results per record type",
    description: "The most results global search shows for each kind of record.",
    unit: "results",
  },
  "auth.access_token_expire_minutes": {
    title: "Sign-in token lifetime",
    description: "How long a Super Admin sign-in token stays valid.",
    unit: "minutes",
  },
  "mfa.max_failed_attempts": {
    title: "Two-factor sign-in — attempts before lockout",
    description: "Wrong two-factor (MFA) codes allowed before the account is temporarily locked.",
    unit: "attempts",
  },
  "mfa.lockout_minutes": {
    title: "Two-factor sign-in — lockout length",
    description: "How long an account stays locked after too many wrong two-factor codes.",
    unit: "minutes",
  },
  "scheduler.recurring_billing_interval_minutes": {
    title: "Recurring billing — how often it runs",
    description: "How often the automatic billing job runs, when background jobs are switched on.",
    unit: "interval",
  },
  "scheduler.financial_consistency_interval_minutes": {
    title: "Financial integrity check — how often it runs",
    description: "How often the platform checks its financial records for inconsistencies.",
    unit: "interval",
  },

  // Environment capabilities
  "database.url": {
    title: "Database",
    description: "The platform's main database connection. Its address and password are never shown.",
  },
  "smtp.provider": {
    title: "Email delivery",
    description: "The outgoing email service used to send invoices, reminders and notifications.",
  },
  "stripe.gateway": {
    title: "Stripe card payments",
    description: "Lets customers pay invoices by card through Stripe.",
  },
  "stripe.connect": {
    title: "Stripe Connect",
    description: "Lets each organization link its own Stripe account. Without it, the “Connect Stripe” button stays disabled.",
  },
  "stripe.platform_checkout": {
    title: "Zoiko subscription payments",
    description:
      "Zoiko's own Stripe account, used to charge organizations for their Zoiko subscription. Without it, “Pay now” shows “Online payment is not available yet”.",
  },
  "stripe.platform_webhook": {
    title: "Zoiko subscription payment confirmations",
    description:
      "Lets Stripe confirm Zoiko subscription payments. Without it, a completed payment is not recorded and the invoice stays unpaid.",
  },
  "stripe.webhook_secret": {
    title: "Stripe payment confirmations",
    description: "Verifies that payment notifications really come from Stripe.",
  },
  "mfa.encryption_key": {
    title: "Two-factor secret protection",
    description: "Encrypts users' two-factor (MFA) secrets stored in the database.",
  },
  "scheduler.enabled": {
    title: "Background jobs",
    description: "Automatic billing, payment reminders and integrity checks that run on a schedule.",
    status: { on: "Switched on", off: "Switched off" },
  },
};

// ── Titles ─────────────────────────────────────────────────────────────────

const ACRONYMS = new Set(["api", "mfa", "sla", "smtp", "url", "jwt", "id", "ip", "p95", "vat", "gst", "ui", "sso", "jit", "csv", "pdf"]);

function humanizeSegment(segment) {
  const words = String(segment)
    .replace(/([a-z0-9])([A-Z])/g, "$1 $2")
    .split(/[_\-\s]+/)
    .filter(Boolean)
    .map((w) => (ACRONYMS.has(w.toLowerCase()) ? w.toUpperCase() : w.toLowerCase()));
  if (words.length === 0) return "";
  const [first, ...rest] = words;
  const head = ACRONYMS.has(first.toLowerCase()) ? first : first.charAt(0).toUpperCase() + first.slice(1);
  return [head, ...rest].join(" ");
}

/** Fallback for keys we have no label for: "foo.bar_baz" -> "Foo — Bar baz". */
export function humanizeKey(key) {
  if (!key) return "Unnamed setting";
  const parts = String(key).split(".").map(humanizeSegment).filter(Boolean);
  return parts.length ? parts.join(" — ") : String(key);
}

function taxCertArea(key) {
  if (!key?.startsWith(TAX_CERT_PREFIX)) return null;
  const flag = key.slice(TAX_CERT_PREFIX.length).toLowerCase();
  return TAX_CERT_AREAS[flag] || { area: humanizeSegment(flag), what: humanizeSegment(flag).toLowerCase() };
}

/** { title, description } for an inventory entry, in plain words. */
export function describeEntry(entry) {
  const known = KNOWN_KEYS[entry.name];
  if (known) return { title: known.title, description: known.description };
  const tax = taxCertArea(entry.name);
  if (tax) {
    return {
      title: `Tax certification enforcement — ${tax.area}`,
      description: `How strictly the platform checks tax certification before allowing ${tax.what}.`,
    };
  }
  return { title: humanizeKey(entry.name), description: entry.description || "" };
}

// ── Values ─────────────────────────────────────────────────────────────────

/** 5 -> "5 min", 240 -> "4 h", 1440 -> "24 h", 2880 -> "2 days", 90 -> "1 h 30 min". */
export function formatMinutes(total) {
  const m = Number(total);
  if (!Number.isFinite(m)) return String(total);
  if (m < 60) return `${m} min`;
  if (m <= 1440 && m % 60 === 0) return `${m / 60} h`;
  if (m % 1440 === 0) return `${m / 1440} day${m / 1440 === 1 ? "" : "s"}`;
  const h = Math.floor(m / 60);
  const rest = m % 60;
  return rest ? `${h} h ${rest} min` : `${h} h`;
}

function formatSeconds(total) {
  const s = Number(total);
  if (!Number.isFinite(s)) return String(total);
  if (s < 60) return `${s} s`;
  if (s % 60 === 0) return formatMinutes(s / 60);
  return `${s} s`;
}

function parseRaw(value) {
  if (typeof value !== "string") return value;
  const trimmed = value.trim();
  if (trimmed === "") return value;
  try {
    return JSON.parse(trimmed);
  } catch {
    return value;
  }
}

function unitFromKey(key) {
  if (/_minutes$/.test(key)) return "minutes";
  if (/_ms$/.test(key)) return "ms";
  if (/_seconds$/.test(key)) return "seconds";
  if (/_multiplier$/.test(key)) return "multiplier";
  return null;
}

function formatScalar(n, unit) {
  switch (unit) {
    case "minutes":
      return formatMinutes(n);
    case "interval":
      return `Every ${formatMinutes(n)}`;
    case "seconds":
      return formatSeconds(n);
    case "ms":
      return `${n} ms`;
    case "multiplier":
      return `${n}× the normal interval`;
    case "attempts":
      return `${n} attempt${Number(n) === 1 ? "" : "s"}`;
    case "results":
      return `${n} result${Number(n) === 1 ? "" : "s"}`;
    default:
      return String(n);
  }
}

/**
 * A display model for an entry's value:
 *   { kind: "mode" | "status" | "masked" | "missing" | "text", text, tone?, help? }
 * `text` is the plain-words version (also what search matches on).
 */
export function formatEntryValue(entry) {
  if (entry.value_kind === "masked") {
    return { kind: "masked", text: "Hidden — sensitive value" };
  }
  if (entry.value_kind === "status") {
    const configured = entry.value === "CONFIGURED";
    const custom = KNOWN_KEYS[entry.name]?.status;
    return {
      kind: "status",
      configured,
      text: custom ? (configured ? custom.on : custom.off) : configured ? "Connected" : "Not set up",
    };
  }
  if (entry.value == null || entry.value === "") {
    return { kind: "missing", text: "Not recorded" };
  }

  const rawString = typeof entry.value === "string" ? entry.value.trim().toLowerCase() : null;
  if (rawString && ENFORCEMENT_MODES[rawString] && taxCertArea(entry.name)) {
    const mode = ENFORCEMENT_MODES[rawString];
    return { kind: "mode", mode: rawString, text: mode.label, help: mode.help };
  }
  if (rawString && ENFORCEMENT_MODES[rawString]) {
    const mode = ENFORCEMENT_MODES[rawString];
    return { kind: "mode", mode: rawString, text: mode.label, help: mode.help };
  }

  const unit = KNOWN_KEYS[entry.name]?.unit || unitFromKey(entry.name);
  const parsed = parseRaw(entry.value);

  if (parsed && typeof parsed === "object" && !Array.isArray(parsed)) {
    const keys = Object.keys(parsed);
    if (keys.length && keys.every((k) => SEVERITY_LABELS[k])) {
      const ordered = Object.keys(SEVERITY_LABELS).filter((k) => k in parsed);
      return {
        kind: "text",
        text: ordered.map((k) => `${SEVERITY_LABELS[k]} ${formatScalar(parsed[k], unit)}`).join(" · "),
      };
    }
    if ("min" in parsed && "max" in parsed && keys.length === 2) {
      return { kind: "text", text: `${formatScalar(parsed.min, unit)} to ${formatScalar(parsed.max, unit)}` };
    }
    return {
      kind: "text",
      text: keys.map((k) => `${humanizeSegment(k)}: ${formatScalar(parsed[k], unit)}`).join(" · "),
    };
  }
  if (Array.isArray(parsed)) {
    return { kind: "text", text: parsed.map((v) => String(v)).join(", ") };
  }
  if (typeof parsed === "boolean") {
    return { kind: "text", text: parsed ? "On" : "Off" };
  }
  if (typeof parsed === "number") {
    return { kind: "text", text: formatScalar(parsed, unit) };
  }
  return { kind: "text", text: String(entry.value) };
}

/** The raw value exactly as the server sent it, for the technical tooltip. */
export function rawValueText(entry) {
  if (entry.value == null) return "none";
  return typeof entry.value === "string" ? entry.value : JSON.stringify(entry.value);
}

// ── Provenance ─────────────────────────────────────────────────────────────

const AUDIT_STATUS_WORDS = {
  AUDITED_SINCE_PHASE_4: "Change tracking on — every change is recorded.",
  PRE_PHASE_4_LAST_CHANGE_UNAUDITED: "Last changed before change tracking began, so who changed it is not recorded.",
  READ_ONLY_CODE_BASELINE: "Built into the code; it cannot be changed from the admin screens.",
  PRESENCE_ONLY_NEVER_VALUE: "Only whether it is set up is reported; the value itself is never shown.",
};

export function auditStatusWords(code) {
  return AUDIT_STATUS_WORDS[code] || null;
}

/** Where the value comes from, in words: "Set in code", "Read from server environment", … */
export function originWords(entry) {
  if (entry.category === "environment_capability") return "Read from server environment";
  if (entry.category === "operational_threshold") {
    return String(entry.source || "").startsWith("code:app.config.settings")
      ? "Set in server configuration"
      : "Set in code";
  }
  return null;
}

/** Everything the search box matches against — all of it visible on the row. */
export function searchText(entry, display, valueModel) {
  const section = SECTION_COPY[entry.category];
  return [
    display.title,
    entry.name,
    display.description,
    valueModel.text,
    rawValueText(entry),
    section?.title,
    section?.tagline,
  ]
    .filter(Boolean)
    .join(" \u0000 ")
    .toLowerCase();
}
