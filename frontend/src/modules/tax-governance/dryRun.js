/** Item 344: a dry run with nothing to compare says why, instead of a bare 0. The server says the same (tenant_migration.py). */
export const NOTHING_TO_COMPARE = "No invoices yet, so there's nothing to compare. Moving now is safe.";
/** The same while other items still stop the move, so the page does not say "safe" and "Fix first" at once. */
export const NOTHING_YET_FIX_FIRST = "No invoices yet, so there's nothing to compare. Fix the items marked \"Fix first\", then moving is safe.";
export const dryRunText = (d, many, blocked = false) => (d.checked ? many : blocked ? NOTHING_YET_FIX_FIRST : NOTHING_TO_COMPARE);
