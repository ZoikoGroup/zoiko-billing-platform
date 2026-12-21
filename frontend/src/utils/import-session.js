// BUG-43: the import wizards still hold the chosen file, so when the server no
// longer has the previewed rows they can preview again instead of failing.

export const isImportSessionExpired = (error) =>
  error?.status === 410 || /import session has expired/i.test(error?.message || "");

// True when a fresh preview says the same about every row, so the import the
// user already agreed to can go on without showing it to them again.
export function sameImportPreview(a, b) {
  const summary = (p) => JSON.stringify((p?.rows || []).map((r) => [r.row_index, r.status, r.matched_existing_id ?? null]));
  return a?.total === b?.total && summary(a) === summary(b);
}

export const PREVIEW_CHANGED_MESSAGE =
  "Your preview had timed out, so we checked the file again and some results changed. Please review them, then import.";

export const IMPORT_INTERRUPTED_MESSAGE = (done, total) =>
  `The import stopped after ${done} of ${total} rows because it was paused for too long. Those rows were processed; check your list before importing the rest.`;
