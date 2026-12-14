/**
 * Human summaries for platform audit records (Audit & Evidence → Platform
 * Events → "Changes" column, and the detail drawer).
 *
 * Mutation records carry old_values / new_values and are summarised by the
 * fields that changed. Event records (attention acknowledged / transitioned /
 * assigned …) carry no old/new state at all — their information lives in
 * `metadata` and `reason` — so a diff-only summary rendered "—" for them. This
 * module derives a readable line from the action, metadata and reason too, and
 * only reports "nothing" when there truly is nothing.
 */

// Field names the raw payload uses that a reader shouldn't have to decode.
const FIELD_LABELS = {
  plan_id: "Plan",
  organization_id: "Organization",
  organization_name: "Organization name",
  organization_code: "Organization code",
  entity_id: "Entity",
  entity_type: "Entity type",
  subscription_id: "Subscription",
  commercial_plan_id: "Plan",
  owner_user_id: "Owner",
  target_user_id: "Target user",
  resolution_code: "Resolution",
  to_status: "New status",
  from_status: "Previous status",
  previous_status: "Previous status",
};

export function humanizeField(key) {
  if (FIELD_LABELS[key]) return FIELD_LABELS[key];
  return String(key)
    .replace(/[_-]+/g, " ")
    .replace(/\s+/g, " ")
    .trim()
    .replace(/\s+id$/i, "")
    .toLowerCase()
    .replace(/^\w/, (c) => c.toUpperCase());
}

// "auto_cleared" → "Auto-cleared"-ish readable value ("Auto cleared").
export function humanizeValue(value) {
  if (value === null || value === undefined || value === "") return "";
  if (typeof value === "boolean") return value ? "Yes" : "No";
  if (typeof value === "number") return String(value);
  if (typeof value === "object") return JSON.stringify(value);
  const text = String(value);
  // Enum-ish identifiers ("auto_cleared", "MONITORING", "open") read better
  // as words; emails, dates, severities (P1) and free text are left alone.
  if (/^[A-Za-z]+(?:_[A-Za-z]+)*$/.test(text) && text.length > 2) {
    const words = text.replace(/_/g, " ").toLowerCase();
    return words.charAt(0).toUpperCase() + words.slice(1);
  }
  return text;
}

function sameValue(a, b) {
  if (a === b) return true;
  if (typeof a === "object" || typeof b === "object") {
    try {
      return JSON.stringify(a) === JSON.stringify(b);
    } catch {
      return false;
    }
  }
  return false;
}

export function buildDiffRows(oldValues, newValues) {
  const oldObj = oldValues && typeof oldValues === "object" ? oldValues : {};
  const newObj = newValues && typeof newValues === "object" ? newValues : {};
  const keys = Array.from(new Set([...Object.keys(oldObj), ...Object.keys(newObj)]));
  return keys.map((key) => {
    const inOld = Object.prototype.hasOwnProperty.call(oldObj, key);
    const inNew = Object.prototype.hasOwnProperty.call(newObj, key);
    const change = !inOld ? "added" : !inNew ? "removed" : sameValue(oldObj[key], newObj[key]) ? "unchanged" : "changed";
    return { key, label: humanizeField(key), change, oldValue: oldObj[key], newValue: newObj[key] };
  });
}

// Metadata keys that are plumbing, not something an operator reads.
const HIDDEN_METADATA_KEY = /(^id$|_id$|_ids$|hash|sha256|^plane$|^correlation)/i;

// What an event-only action means when its metadata says nothing more.
const ACTION_SUMMARIES = {
  attention_opened: "Opened",
  attention_reopened: "Status: Resolved → Open (reopened)",
  attention_acknowledged: "Status: Open → Acknowledged",
  attention_suppressed: "Suppressed",
  attention_resolved: "Resolved",
  attention_escalated: "Severity raised",
  attention_assigned: "Assigned",
};

function truncate(text, max = 80) {
  const s = String(text).trim();
  return s.length > max ? `${s.slice(0, max - 1)}…` : s;
}

/**
 * Summarise the metadata / reason of an event record into short parts.
 * `resolveUser(id)` may map a user id to an email for "Assigned to …".
 */
function eventParts(log, resolveUser) {
  const action = String(log.action || "").toLowerCase();
  const meta = log.metadata && typeof log.metadata === "object" && !Array.isArray(log.metadata) ? { ...log.metadata } : {};
  const parts = [];
  const take = (key) => {
    const v = meta[key];
    delete meta[key];
    return v;
  };

  // Status / severity movement, in the shapes the writers use.
  const fromStatus = take("from_status") ?? take("previous_status");
  const toStatus = take("to_status");
  const transition = take("transition");
  const from = take("from");
  const to = take("to");
  const statusLabel = action.includes("escalat") ? "Severity" : "Status";
  const resolution = take("resolution_code");
  // "Status → Resolved · Resolved (x)" says the same thing twice.
  const resolvedWithCode = resolution && String(toStatus || "").toLowerCase() === "resolved";
  if (typeof transition === "string" && transition.includes("->")) {
    const [a, b] = transition.split("->");
    parts.push(`Status: ${humanizeValue(a)} → ${humanizeValue(b)}`);
  } else if (fromStatus != null && toStatus != null) {
    parts.push(`Status: ${humanizeValue(fromStatus)} → ${humanizeValue(toStatus)}`);
  } else if (toStatus != null && !resolvedWithCode) {
    parts.push(`Status → ${humanizeValue(toStatus)}`);
  }
  if (from != null && to != null) {
    parts.push(`${statusLabel}: ${humanizeValue(from)} → ${humanizeValue(to)}`);
  } else if (to != null) {
    parts.push(`${statusLabel} → ${humanizeValue(to)}`);
  }

  if (resolution) parts.push(`Resolved (${humanizeValue(resolution).toLowerCase()})`);

  // Assignment: prefer an email the record carries, then one we can resolve.
  const assigneeEmail = take("owner_email") ?? take("assignee_email") ?? take("assignee");
  const ownerId = take("owner_user_id");
  if (assigneeEmail) {
    parts.push(`Assigned to ${assigneeEmail}`);
  } else if (ownerId != null) {
    const email = resolveUser?.(ownerId);
    parts.push(email ? `Assigned to ${email}` : "Assigned to another operator");
  }

  const minutes = take("minutes");
  if (minutes != null) parts.push(`Suppressed for ${minutes} min`);

  const targetEmail = take("target_email");
  if (targetEmail) parts.push(`User: ${targetEmail}`);

  // Anything else readable: scalar values under non-internal keys.
  for (const [key, value] of Object.entries(meta)) {
    if (parts.length >= 3) break;
    if (HIDDEN_METADATA_KEY.test(key)) continue;
    if (value === null || value === undefined || value === "" || typeof value === "object") continue;
    if (value === true) {
      parts.push(humanizeField(key));
    } else if (value !== false) {
      parts.push(`${humanizeField(key)}: ${truncate(humanizeValue(value), 40)}`);
    }
  }

  if (parts.length === 0 && ACTION_SUMMARIES[action]) parts.push(ACTION_SUMMARIES[action]);

  if (log.reason && String(log.reason).trim()) parts.push(`Reason: ${truncate(log.reason, 60)}`);
  return parts;
}

/**
 * One line for the "Changes" column.
 * Returns { kind: "fields" | "event", text, title } or null when the record
 * truly carries nothing to show.
 */
export function summarizeAuditChange(log, { resolveUser } = {}) {
  if (!log) return null;
  const changed = buildDiffRows(log.old_values, log.new_values).filter((r) => r.change !== "unchanged");
  if (changed.length > 0) {
    const text = changed.map((r) => r.label).join(", ");
    const extra = log.reason && String(log.reason).trim() ? ` · Reason: ${truncate(log.reason, 60)}` : "";
    return { kind: "fields", text: text + extra, title: changed.map((r) => r.key).join(", ") };
  }
  const parts = eventParts(log, resolveUser);
  if (parts.length === 0) return null;
  const text = parts.join(" · ");
  return { kind: "event", text, title: text };
}

export const NO_CHANGES_TOOLTIP = "No field changes recorded for this event";

/**
 * Readable rows for the detail drawer's "Event details" block: every
 * metadata key humanized, values humanized; nested values stay JSON.
 */
export function metadataRows(metadata) {
  if (!metadata || typeof metadata !== "object" || Array.isArray(metadata)) return [];
  return Object.entries(metadata)
    .filter(([, value]) => value !== null && value !== undefined && value !== "")
    .map(([key, value]) => ({ key, label: humanizeField(key), value: humanizeValue(value) }));
}
