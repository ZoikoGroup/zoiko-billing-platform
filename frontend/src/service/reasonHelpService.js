import { api } from "./api";

/** Item 328: { suggestion, token, recent }. Read-only. `staff` asks Zoiko's own route. */
export function getReasonHelp({ staff, action, type, ids = [], lines = [], flag, mode, dryRun, roles = [] }) {
  const q = new URLSearchParams({ action, type });
  ids.filter((i) => i != null).forEach((i) => q.append("id", i));
  (lines || []).forEach((i) => q.append("line", i));
  roles.forEach((r) => q.append("platform_role", r));
  if (flag) q.set("flag", flag);
  if (mode) q.set("mode", mode);
  if (dryRun) q.set("dry_run", "true");
  return api.get(`${staff ? "/api/v1/super-admin" : "/api/v1"}/reason-help?${q}`);
}
