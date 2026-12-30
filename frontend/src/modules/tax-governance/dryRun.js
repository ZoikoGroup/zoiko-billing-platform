/** Item 344: a dry run with nothing to compare says why, instead of a bare 0. The server says the same (tenant_migration.py). */
export const NOTHING_TO_COMPARE = "No invoices yet, so there's nothing to compare. Moving now is safe.";
export const dryRunText = (d, many) => (d.checked ? many : NOTHING_TO_COMPARE);
