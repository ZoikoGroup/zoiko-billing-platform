// A pricing plan's real state, from the API's lifecycle_status (backend
// utils/plan_lifecycle.py): live, scheduled (starts later), expired
// (effective_to passed), inactive, archived. is_active alone counted a plan
// that only starts next month as "active".
export const PLAN_STATES = [
  { key: "live", label: "Live", color: "#10b981" },
  { key: "scheduled", label: "Scheduled", color: "#3b82f6" },
  { key: "expired", label: "Expired", color: "#f59e0b" },
  { key: "inactive", label: "Inactive", color: "#6b7280" },
];

export function planState(plan) {
  if (plan?.lifecycle_status) return plan.lifecycle_status;
  return plan?.is_active ? "live" : "inactive";
}

export function planStateCounts(plans) {
  const counts = { live: 0, scheduled: 0, expired: 0, inactive: 0, archived: 0 };
  (plans || []).forEach((p) => { counts[planState(p)] = (counts[planState(p)] || 0) + 1; });
  return counts;
}

export function planStatePieData(plans, valueKey = "value") {
  const counts = planStateCounts(plans);
  return PLAN_STATES.map((s) => ({ name: s.label, [valueKey]: counts[s.key], color: s.color, fill: s.color }))
    .filter((d) => d[valueKey] > 0);
}
