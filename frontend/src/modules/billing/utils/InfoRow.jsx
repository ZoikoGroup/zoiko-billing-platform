// One label/value line in a details card. The label keeps its width and the
// value is always right-aligned, so long values (customer names, date ranges)
// wrap under themselves instead of running into the label.
export const INFO_ROW_CLASS = "flex items-start justify-between gap-4 py-2 border-b border-slate-50 last:border-0";

export default function InfoRow({ label, value }) {
  return (
    <div className={INFO_ROW_CLASS}>
      <span className="shrink-0 text-sm text-slate-500">{label}</span>
      <span className="min-w-0 text-right text-sm font-medium text-slate-800 [overflow-wrap:anywhere]">{value || "—"}</span>
    </div>
  );
}
