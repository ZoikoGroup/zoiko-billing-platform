// Item 386: one length for every reason, on every screen. An optional reason may stay empty; one that is given has the same length.
export const REASON_MIN = 10;
export const reasonReady = (text) => String(text ?? "").trim().length >= REASON_MIN;
export const optionalReasonReady = (text) => !String(text ?? "").trim() || reasonReady(text);
export const REASON_SHORT = `Type a reason of at least ${REASON_MIN} characters.`;
