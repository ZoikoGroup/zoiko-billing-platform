/**
 * White card with an icon, an <h2> title and an optional action: the look of
 * billing-ui's SectionCard, as a <section> landmark for these pages (whose
 * cards sit directly under the page <h1>). Extra props go on the section.
 */
export default function PanelSection({ title, titleId, titleClassName = "text-slate-800", description, icon: Icon, badge, action, children, className = "", ...rest }) {
  return (
    <section className={`rounded-2xl border border-slate-200 bg-white p-4 shadow-[0_1px_2px_rgba(15,23,42,0.03)] sm:p-6 ${className}`} {...rest}>
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="flex min-w-0 items-start gap-3">
          {Icon && (
            <span aria-hidden="true" className="flex h-9 w-9 shrink-0 items-center justify-center rounded-xl bg-brand-50 text-brand-600">
              <Icon size={16} />
            </span>
          )}
          <div className="min-w-0">
            <div className="flex flex-wrap items-center gap-2">
              <h2 id={titleId} className={`text-sm font-semibold wrap-anywhere ${titleClassName}`}>{title}</h2>
              {badge}
            </div>
            {description && <p className="mt-1 text-sm text-slate-600">{description}</p>}
          </div>
        </div>
        {action}
      </div>
      {children}
    </section>
  );
}
