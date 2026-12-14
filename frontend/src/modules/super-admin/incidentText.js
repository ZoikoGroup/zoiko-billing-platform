/**
 * Plain-language helpers for the Incidents & Processing Failures page.
 *
 * Alert descriptions and job errors are usually the raw text of a Python /
 * database exception, often cut off mid-SQL by the server, e.g.
 *   "(psycopg.errors.UndefinedColumn) column stripe_events.next_attempt_at does
 *    not exist LINE 3: ...e_events.status IN ($2::VARCHAR, $..."
 * `describeError` turns that into one readable sentence and keeps the full raw
 * text as optional technical details.
 */

const SUMMARY_MAX = 220;

/** Shorten at a word boundary and always mark the cut with an ellipsis. */
export function truncateWords(text, max = SUMMARY_MAX) {
  const value = String(text || "").trim();
  if (value.length <= max) return value;
  const slice = value.slice(0, max);
  const lastSpace = slice.lastIndexOf(" ");
  const cut = lastSpace > max * 0.5 ? slice.slice(0, lastSpace) : slice;
  return `${cut.replace(/[\s,;:.\-–—(]+$/, "")}…`;
}

// "(psycopg.errors.UndefinedColumn) msg" or "(sqlite3.OperationalError) msg"
const PAREN_PREFIX = /^\s*\(([\w.]+)\)\s*/;
// "psycopg2.errors.UniqueViolation: msg" / "TimeoutError: msg" / "stripe.error.AuthenticationError: msg"
const COLON_PREFIX = /^\s*((?:[A-Za-z_]\w*\.)*[A-Z]\w*(?:Error|Exception|Violation|Column|Table|Timeout|Failure|Detected|Transaction|Privilege)):\s*/;

// Everything from these markers on is SQL / driver noise, not a message.
const NOISE_MARKERS = [
  /\s*\bLINE \d+:/,
  /\s*\[SQL:/,
  /\s*\[parameters:/,
  /\s*\(Background on this error at:/,
  /\s*\bDETAIL:/,
  /\s*\bHINT:/,
  /\s*\bCONTEXT:/,
  /\s*\bTraceback \(most recent call last\)/,
  /\n/,
];

function stripNoise(message) {
  let text = String(message || "");
  for (const marker of NOISE_MARKERS) {
    const match = marker.exec(text);
    if (match) text = text.slice(0, match.index);
  }
  return text.replace(/\s+/g, " ").trim();
}

function parseException(raw) {
  let text = String(raw || "").trim();
  let errorClass = null;
  let module = null;
  const paren = PAREN_PREFIX.exec(text);
  if (paren) {
    const parts = paren[1].split(".");
    errorClass = parts[parts.length - 1];
    module = parts.slice(0, -1).join(".") || null;
    text = text.slice(paren[0].length);
  }
  const colon = COLON_PREFIX.exec(text);
  if (colon) {
    const parts = colon[1].split(".");
    if (!errorClass) {
      errorClass = parts[parts.length - 1];
      module = parts.slice(0, -1).join(".") || null;
    }
    text = text.slice(colon[0].length);
  }
  return { errorClass, module, message: stripNoise(text), fullMessage: text.replace(/\s+/g, " ").trim() };
}

/** Which system a connection / timeout error was talking to. */
function targetOf(raw, module) {
  const text = `${module || ""} ${raw}`.toLowerCase();
  if (/psycopg|sqlalchemy|sqlite/.test(String(module || "").toLowerCase())) return "the database";
  if (/smtp|mail server|email server/.test(text)) return "the email server";
  if (/\bstripe\b/.test(text)) return "Stripe";
  if (/redis/.test(text)) return "the cache server (Redis)";
  if (/psycopg|sqlalchemy|sqlite|postgres|database|server at|port 5432/.test(text)) return "the database";
  if (/https?:\/\/|httpx|requests|urllib/.test(text)) return "an external service";
  return "a service this job depends on";
}

const quoted = (value) => String(value || "").replace(/^["'`]|["'`]$/g, "");

const RULES = [
  {
    test: ({ errorClass, raw }) => errorClass === "UndefinedColumn" || /column "?[\w.]+"? (of relation "?\w+"? )?does not exist|no such column/i.test(raw),
    summary: ({ raw }) => {
      const m = /column "?([\w.]+)"?(?: of relation "?(\w+)"?)? does not exist/i.exec(raw) || /no such column:\s*([\w.]+)/i.exec(raw);
      const name = m ? (m[2] ? `${m[2]}.${quoted(m[1])}` : quoted(m[1])) : null;
      return `The database is missing a column this job needs${name ? ` (${name})` : ""}. A database update (migration) has not been applied on this server.`;
    },
  },
  {
    test: ({ errorClass, raw }) => errorClass === "UndefinedTable" || /relation "?[\w.]+"? does not exist|no such table/i.test(raw),
    summary: ({ raw }) => {
      const m = /relation "?([\w.]+)"? does not exist/i.exec(raw) || /no such table:\s*([\w.]+)/i.exec(raw);
      return `The database is missing a table this job needs${m ? ` (${quoted(m[1])})` : ""}. A database update (migration) has not been applied on this server.`;
    },
  },
  {
    test: ({ errorClass, raw }) => errorClass === "UniqueViolation" || /duplicate key value|unique constraint failed/i.test(raw),
    summary: () => "A record could not be saved because an identical one already exists.",
  },
  {
    test: ({ errorClass, raw }) => errorClass === "ForeignKeyViolation" || /violates foreign key constraint|foreign key constraint failed/i.test(raw),
    summary: () => "A record could not be saved because it refers to something that no longer exists.",
  },
  {
    test: ({ errorClass, raw }) => errorClass === "NotNullViolation" || /violates not-null constraint|not null constraint failed/i.test(raw),
    summary: ({ raw }) => {
      const m = /null value in column "?(\w+)"?/i.exec(raw) || /NOT NULL constraint failed:\s*([\w.]+)/i.exec(raw);
      return `A record could not be saved because a required value was missing${m ? ` (${m[1]})` : ""}.`;
    },
  },
  {
    test: ({ errorClass }) => errorClass === "IntegrityError" || errorClass === "CheckViolation",
    summary: () => "A record could not be saved because it breaks one of the database's data rules.",
  },
  {
    test: ({ errorClass }) => errorClass === "InFailedSqlTransaction" || errorClass === "PendingRollbackError",
    summary: () => "An earlier database error in the same run stopped this step. Check the job's earlier failures for the root cause.",
  },
  {
    test: ({ errorClass, raw }) => ["DeadlockDetected", "SerializationFailure"].includes(errorClass) || /deadlock detected|could not serialize access/i.test(raw),
    summary: () => "Two operations tried to change the same data at the same time. Retrying usually fixes this.",
  },
  {
    test: ({ errorClass, raw }) => errorClass === "InsufficientPrivilege" || /permission denied/i.test(raw),
    summary: ({ raw, module }) => `This server does not have permission to use ${targetOf(raw, module)} for this operation.`,
  },
  {
    test: ({ errorClass, raw }) => /AuthenticationError$/.test(errorClass || "") || /authentication failed|invalid api key|username and password not accepted/i.test(raw),
    summary: ({ raw, module }) => `${capitalize(targetOf(raw, module))} rejected the credentials configured on this server.`,
  },
  {
    test: ({ errorClass, raw }) => /Timeout/i.test(errorClass || "") || /timed? ?out|statement timeout|canceling statement due to/i.test(raw),
    summary: ({ raw, module }) => `A request to ${targetOf(raw, module)} took too long and timed out. This is often temporary; retry, and investigate if it keeps happening.`,
  },
  {
    test: ({ errorClass, raw }) =>
      /connection refused|could not connect|could not translate host name|connection reset|server closed the connection|network is unreachable|name or service not known|failed to establish a new connection|connection to server .* failed/i.test(raw) ||
      ["ConnectionError", "ConnectionRefusedError", "SMTPConnectError", "SMTPServerDisconnected"].includes(errorClass),
    summary: ({ raw, module }) => `Couldn't connect to ${targetOf(raw, module)}. It may be down or unreachable from this server.`,
  },
];

function capitalize(text) {
  const s = String(text || "");
  return s ? s[0].toUpperCase() + s.slice(1) : s;
}

function sentence(text) {
  const s = capitalize(String(text || "").trim());
  if (!s) return s;
  return /[.!?…]$/.test(s) ? s : `${s}.`;
}

/**
 * @returns {{ summary: string, details: string|null }}
 *   summary — one readable sentence (never cut mid-word without "…")
 *   details — the full raw text when it holds more than the summary shows
 */
export function describeError(raw) {
  const text = String(raw ?? "").trim();
  if (!text) return { summary: "", details: null };

  const parsed = parseException(text);
  const ctx = { ...parsed, raw: text };
  const rule = RULES.find((r) => r.test(ctx));
  const looksTechnical = Boolean(parsed.errorClass) || parsed.message !== parsed.fullMessage || text.length > SUMMARY_MAX;

  if (rule) return { summary: rule.summary(ctx), details: text };

  const base = parsed.message || parsed.fullMessage || text;
  const summary = looksTechnical ? sentence(truncateWords(base)) : truncateWords(text);
  return { summary, details: looksTechnical && summary !== text ? text : null };
}

// Spec / plane / implementation tags that mean nothing to an operator.
const TITLE_NOISE = [
  /^Commercial \(Plane-1\)\s*/i,
  /\s*\((?:retries and dead-letter)\)/gi,
  /\s*\((?:[A-Z]{1,4}-?\d+[^)]*|ZB-[^)]*|REC-\d+|AUD-[^)]*|Plane-\d)\)/g,
];

/** "Stripe Webhook Inbox Worker (retries and dead-letter) failing" → "Stripe Webhook Inbox Worker is failing". */
export function incidentTitle(title) {
  let text = String(title || "").trim();
  if (!text) return "Untitled incident";
  for (const pattern of TITLE_NOISE) text = text.replace(pattern, "");
  text = text.replace(/\s{2,}/g, " ").trim();
  return text.replace(/^(.*\S)\s+failing$/i, (_, name) => (/\bis$/i.test(name) ? `${name} failing` : `${name} is failing`));
}

// Audit-log entity types → the names admins see elsewhere in the app.
const ENTITY_LABELS = {
  CommercialSubscription: "Subscription",
  CommercialPlan: "Plan",
  CommercialPlanVersion: "Plan version",
  CommercialOverride: "Feature override",
  CommercialEvaluationProgram: "Trial program",
  CommercialOrganization: "Organization",
  CommercialInvoice: "Zoiko plan invoice",
  Organization: "Organization",
  User: "User",
  BillingKillSwitch: "Safety control",
  AttentionItem: "Incident",
  PlatformRole: "Platform role",
};

/** "CommercialSubscription", 32 → "Subscription #32". */
export function entityLabel(entityType, entityId) {
  const type = String(entityType || "").trim();
  let label = ENTITY_LABELS[type];
  if (!label) {
    const words = type
      .replace(/^Commercial(?=[A-Z])/, "")
      .replace(/[_-]+/g, " ")
      .replace(/([a-z0-9])([A-Z])/g, "$1 $2")
      .trim()
      .toLowerCase();
    label = words ? capitalize(words) : "Record";
  }
  return entityId != null && entityId !== "" ? `${label} #${entityId}` : label;
}

const toMs = (value) => {
  if (!value) return NaN;
  const s = String(value);
  const iso = s.includes("T") && !/([zZ]|[+-]\d{2}:?\d{2})$/.test(s) ? `${s}Z` : s;
  return new Date(iso).getTime();
};

/** Server timestamps are naive UTC; this treats them that way. */
export function isPast(value, now = Date.now()) {
  const t = toMs(value);
  return !Number.isNaN(t) && t < now;
}

/** "5 min ago", "3h ago", "in 2d", "just now"; null for empty / invalid input. */
export function relativeTime(value, now = Date.now()) {
  const t = toMs(value);
  if (Number.isNaN(t)) return null;
  const diff = now - t;
  const minutes = Math.round(Math.abs(diff) / 60000);
  if (minutes < 1) return "just now";
  const unit = minutes < 60 ? `${minutes} min` : minutes < 1440 ? `${Math.round(minutes / 60)}h` : `${Math.round(minutes / 1440)}d`;
  return diff < 0 ? `in ${unit}` : `${unit} ago`;
}
