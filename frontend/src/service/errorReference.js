// R3-15: the correlation id of a failed request (the backend's shared error envelope: {code, message,
// correlation_id, retryable}) so a user-facing error can say "Reference: <id>" and support can find the log line.
// Error display components receive plain message strings from dozens of call sites, so api.js remembers the
// id by message text (bounded, most recent wins) and the shared display components look it up.

const MAX = 50;
const byMessage = new Map();

export function rememberErrorReference(message, correlationId) {
  if (typeof message !== "string" || !message || typeof correlationId !== "string" || !correlationId) return;
  byMessage.delete(message);
  byMessage.set(message, correlationId);
  if (byMessage.size > MAX) byMessage.delete(byMessage.keys().next().value);
}

export function errorReferenceFor(message) {
  return typeof message === "string" ? byMessage.get(message) || null : null;
}

// The id on a thrown api error (correlationId from the envelope; requestId on older bodies).
export function errorReference(err) {
  return err?.correlationId || err?.requestId || null;
}

export function formatReference(id) {
  return id ? `Reference: ${id}` : "";
}

export function __resetErrorReferences() {
  byMessage.clear();
}
