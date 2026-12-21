// Title card + content, used by list, detail and report pages. The app shell
// already supplies the page's gutter and its one <main> landmark.
export default function HRPage({ title, subtitle, children, actions }) {
  return (
    <div className="min-h-[60vh]">
      <header className="page-hero card-shadow rounded-3xl border border-slate-200 bg-white px-4 py-5 sm:px-6">
        <div className="flex flex-wrap items-center justify-between gap-4">
          <div className="flex min-w-0 items-stretch gap-3.5">
            <span aria-hidden="true" className="w-1 shrink-0 rounded-full bg-linear-to-b from-brand-400 to-brand-700" />
            <div className="min-w-0">
              <h1 className="wrap-break-word text-xl font-extrabold tracking-tight text-slate-900 sm:text-2xl">{title}</h1>
              {subtitle && <p className="mt-1 text-sm text-slate-500">{subtitle}</p>}
            </div>
          </div>
          {actions && <div className="max-w-full shrink-0">{actions}</div>}
        </div>
      </header>
      <div className="pt-5 sm:pt-6">{children}</div>
    </div>
  );
}
