// Shared layout for the module settings pages (Customers, Products): grouped
// sections, and one row per setting with the label and a plain-language
// instruction on the left and the control on the right, so every control
// lines up in one column. Rows stack on phones.

export function SettingsSection({ icon: Icon, title, description, children, aside }) {
  return (
    <section className="overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-sm transition-shadow hover:shadow-md hover:shadow-slate-200/50">
      <header className="flex items-start gap-3 border-b border-slate-100 bg-slate-50/60 px-6 py-4 max-sm:px-4">
        <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-xl bg-gradient-to-br from-brand to-brand-hover text-white shadow-sm"><Icon size={18} /></span>
        <div className="min-w-0 flex-1">
          <h2 className="text-sm font-semibold text-slate-900">{title}</h2>
          {description && <p className="mt-0.5 text-xs text-slate-500">{description}</p>}
        </div>
        {aside}
      </header>
      <div className="divide-y divide-slate-100">{children}</div>
    </section>
  );
}

export function SettingRow({ label, hint, children, htmlFor, muted = false }) {
  return (
    <div className={`grid gap-3 px-6 py-5 transition-colors hover:bg-slate-50/60 max-sm:px-4 md:grid-cols-[minmax(0,1fr)_minmax(0,20rem)] md:items-start md:gap-8 ${muted ? "opacity-60" : ""}`}>
      <div className="min-w-0">
        <label htmlFor={htmlFor} className="text-sm font-medium text-slate-900">{label}</label>
        {hint && <div className="mt-1 text-xs leading-relaxed text-slate-500">{hint}</div>}
      </div>
      <div className="min-w-0">{children}</div>
    </div>
  );
}

export const settingControlCls = (bad) => `block w-full rounded-xl border bg-white px-3 py-2.5 text-sm text-slate-800 transition-colors hover:border-slate-400 focus:outline-none focus:ring-2 disabled:cursor-not-allowed disabled:bg-slate-50 ${bad ? "border-red-400 focus:ring-red-200" : "border-slate-300 focus:border-brand-300 focus:ring-brand/30"}`;

export function FieldError({ id, children }) {
  if (!children) return null;
  return <p id={id} role="alert" className="mt-1 text-xs text-red-600">{children}</p>;
}
