import { api } from "../../service/api";

// Would-have-blocked report (Task 3): read-only counts from audit-mode records.
export const getWouldHaveBlocked = (dateFrom, dateTo, flag) =>
  api.get(`/api/v1/super-admin/tax-certification/would-have-blocked?date_from=${encodeURIComponent(dateFrom)}&date_to=${encodeURIComponent(dateTo)}${flag ? `&flag=${encodeURIComponent(flag)}` : ""}`);
