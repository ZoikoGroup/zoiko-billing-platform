import { resolveDateRange, toIso } from "../modules/billing/utils/DateRangeContext";
// ZB-SA-CMD-003 Domain B containment: while a privileged tenant-access
// session is active, ALL data exports are suppressed app-wide. The flag is
// owned by CommandCenterContext (the single source of privileged-session
// truth) and enforced here at the shared download choke point. Page-local
// ad-hoc blob downloads that bypass these helpers are a known residual gap
// tracked for the follow-up sweep.
let _suppressionReason = null;

export function setExportSuppressed(reason) {
  _suppressionReason = reason || null;
}

export function getExportSuppression() {
  return _suppressionReason;
}

export function assertExportsAllowed() {
  if (_suppressionReason) {
    throw new Error(`Exports disabled: ${_suppressionReason}`);
  }
}

// Save a Blob as a file. The link must be in the document when clicked, and
// the object URL must outlive the click: Chromium starts the download
// asynchronously, so revoking the URL in the same tick (as this used to) can
// silently drop the download even though the page reports success.
export function triggerDownload(blob, filename) {
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  a.rel = "noopener";
  a.style.display = "none";
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 60_000);
}

export function downloadJSON(data, filename) {
  assertExportsAllowed();
  triggerDownload(new Blob([JSON.stringify(data, null, 2)], { type: "application/json" }), filename);
}

export function downloadCSV(rows, headers, filename) {
  assertExportsAllowed();
  const csv = [
    headers.join(","),
    ...rows.map((r) => r.map((v) => `"${String(v == null ? "" : v).replace(/"/g, '""')}"`).join(",")),
  ].join("\r\n");
  // UTF-8 BOM so Excel reads non-ASCII names and currency symbols correctly.
  triggerDownload(new Blob(["﻿", csv], { type: "text/csv;charset=utf-8" }), filename);
}

// `rows`/`headers` here are always data this app already fetched from its
// own API (report/export flows) — this function never parses a user-
// uploaded file, so it's not on the untrusted-input path. The `xlsx`
// dependency is installed from SheetJS's own CDN tarball (package.json),
// not the stale/vulnerable npm-registry release, so no extra guard is
// needed here beyond that. Untrusted spreadsheet parsing (product/customer
// import) happens server-side via openpyxl — see product_import_service.py
// / customer_import_service.py for the size/row-count limits guarding that.
export async function downloadExcel(rows, headers, filename, sheetName = "Sheet1") {
  assertExportsAllowed();
  const XLSX = await import("xlsx");
  const ws = XLSX.utils.aoa_to_sheet([headers, ...rows]);
  const wb = XLSX.utils.book_new();
  XLSX.utils.book_append_sheet(wb, ws, sheetName);
  XLSX.writeFile(wb, filename);
}

// Report pages filter their rows with the SAME range definition the headline
// totals send to the server (resolveDateRange): local calendar days, ends
// inclusive. The old copy here made "Last 7 days" 8 days long, cut "Last
// month" off at midnight before its last day, and read date-only values as
// UTC midnight (a day early west of UTC).
export function filterByDateRange(items, dateField, range, customStart, customEnd) {
  if (!range || range === "all_time") return items;
  const { date_from: from, date_to: to } = resolveDateRange(range, customStart, customEnd);
  if (!from && !to) return items;
  return items.filter((item) => {
    const day = localDay(item?.[dateField]);
    if (!day) return false;
    if (from && day < from) return false;
    if (to && day > to) return false;
    return true;
  });
}

// YYYY-MM-DD of a value in local time; a date-only string is already a day.
function localDay(val) {
  if (!val) return null;
  if (typeof val === "string" && /^\d{4}-\d{2}-\d{2}$/.test(val)) return val;
  const d = new Date(val);
  return Number.isNaN(d.getTime()) ? null : toIso(d);
}

