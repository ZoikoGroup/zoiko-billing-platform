/* An aborted fetch (navigation, sign-out, a newer request) is expected, not an error. Anything that still reaches
 * "unhandledrejection" as an AbortError is dropped quietly so it never shows as "Uncaught (in promise) AbortError". Only abort
 * errors are dropped: every other unhandled rejection is left alone. */
export function isAbortLike(reason) {
  return Boolean(reason) && (reason.name === "AbortError" || reason.aborted === true);
}

export function installAbortRejectionGuard(target = typeof window !== "undefined" ? window : null) {
  if (!target) return () => {};
  const handler = (event) => { if (isAbortLike(event.reason)) event.preventDefault(); };
  target.addEventListener("unhandledrejection", handler);
  return () => target.removeEventListener("unhandledrejection", handler);
}
