// Item 110: one Idempotency-Key per press of "Send", "Record payment" or "Create credit note".
// While we do not know what became of a press (a timeout, a lost connection, a server error), the same press again carries
// the same key, so the server answers the first result instead of doing it twice. Once the server has answered, the next
// press is a new one with a new key.
const pending = new Map();
const KEEP_MS = 60 * 60 * 1000;

export function newRequestKey() {
  if (typeof crypto !== "undefined" && crypto.randomUUID) return crypto.randomUUID();
  return `rk-${Date.now()}-${Math.random().toString(36).slice(2)}`;
}

/** True when the request may or may not have been carried out: it must not be reported as "not done". */
export const outcomeUnknown = (err) => {
  const status = Number(err?.status ?? 0);
  return !status || status === 408 || status >= 500 || err?.code === "REQUEST_IN_PROGRESS";
};

/** send(options) makes the call; `what` and the payload say which press this is. */
export async function withRequestKey(what, payload, send) {
  const press = `${what}:${JSON.stringify(payload ?? null)}`;
  let entry = pending.get(press);
  if (!entry || Date.now() - entry.at > KEEP_MS) {
    entry = { key: newRequestKey(), at: Date.now() };
    pending.set(press, entry);
  }
  try {
    const result = await send({ headers: { "Idempotency-Key": entry.key } });
    pending.delete(press);
    return result;
  } catch (err) {
    if (!outcomeUnknown(err)) pending.delete(press);
    throw err;
  }
}
