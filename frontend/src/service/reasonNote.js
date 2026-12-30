/* Item 328: which suggestion was offered for the reason that is being sent, so the audit log can say whether it was used. The note is
 * the server's own signed token; the server compares the text itself. It goes along only with a request that carries exactly the
 * reason in the box, and only when the server offered something, so an older server never sees it. */
export const REASON_HEADER = "X-Reason-Suggestion";
let note = null;

export const rememberReason = (token, picked, text) => { note = token ? { token, picked, text: String(text || "").trim() } : null; };
export const forgetReason = () => { note = null; };

/** The header for this request, or nothing. A second try with an authenticator code sends it again. */
export function reasonHeader(method, body) {
  if (!note || String(method || "GET").toUpperCase() === "GET" || !body || typeof body.reason !== "string") return {};
  return note.text && body.reason.trim() === note.text ? { [REASON_HEADER]: `${note.token}.${note.picked ? 1 : 0}` } : {};
}
