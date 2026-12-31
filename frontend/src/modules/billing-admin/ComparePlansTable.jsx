import { Check, Minus, FileSignature } from "lucide-react";
import { PLAN_ORDER, PLAN_CATALOG, PLAN_ACCENTS, POPULAR_PLAN, LIMIT_META, FEATURE_META, pricingModelLabels } from "./zoikoPlanCatalog";

const num = (n) => Number(n).toLocaleString("en-US");

/**
 * Side-by-side comparison of the four public Zoiko plans: price, limits and
 * features, with the organization's current plan highlighted. Display values
 * come from the plan catalogue (zoikoPlanCatalog.js mirrors the seeded plans).
 *
 * trialLimits ({ limitKey: number }, only during a free trial) are the live
 * caps the organization has right now. Where one differs from the plan's own
 * figure it is shown under it, so the table never promises more than the
 * trial allows (BUG-32).
 *
 * contractTerms ({ limits, features, pricingModels }, only on a contract) are
 * what this organization's own contract says, so its column agrees with the
 * rest of the page (item 350).
 */
export default function ComparePlansTable({ currentKey = null, trialLimits = null, contractTerms = null }) {
  const trialCap = (planKey, metaKey, planValue) => {
    const cap = planKey === currentKey ? trialLimits?.[metaKey] : null;
    return cap != null && cap !== planValue ? cap : null;
  };
  const hasTrialCaps = Boolean(currentKey) && LIMIT_META.some((m) => {
    const p = PLAN_CATALOG[currentKey];
    return trialCap(currentKey, m.key, m.key === "users" ? p?.maxUsers : p?.limits?.[m.key]) != null;
  });
  const cell = (k) =>
    `px-4 py-3 text-center text-sm ${k === currentKey ? "bg-blue-50/70 font-semibold text-slate-900" : "text-slate-700"}`;

  return (
    <div className="overflow-x-auto rounded-2xl border border-slate-200 bg-white" data-testid="compare-plans">
      <table className="w-full min-w-[760px] border-collapse text-left">
        <thead>
          <tr>
            <th scope="col" className="sticky left-0 z-[1] w-[26%] bg-white px-4 pb-4 pt-5 align-bottom text-xs font-semibold uppercase tracking-wider text-slate-500">
              Compare plans
            </th>
            {PLAN_ORDER.map((k) => {
              const p = PLAN_CATALOG[k];
              const a = PLAN_ACCENTS[k];
              const current = k === currentKey;
              return (
                <th key={k} scope="col" className={`relative px-4 pb-4 pt-5 text-center align-bottom ${current ? "bg-blue-50/70" : ""}`}>
                  <span className="absolute inset-x-3 top-0 h-1 rounded-b-full" style={{ background: `linear-gradient(90deg, ${a.from}, ${a.to})` }} />
                  <div className="flex min-h-[18px] items-center justify-center gap-1">
                    {current ? (
                      <span className="rounded-full border border-blue-200 bg-white px-2 py-0.5 text-[10px] font-bold uppercase tracking-wider text-[#1A56DB]">Your plan</span>
                    ) : k === POPULAR_PLAN ? (
                      <span className="rounded-full px-2 py-0.5 text-[10px] font-bold uppercase tracking-wider text-white" style={{ background: a.from }}>Most popular</span>
                    ) : null}
                  </div>
                  <p className="plan-ink mt-1.5 text-base font-bold" style={{ color: a.ink }}>{p.name}</p>
                  <p className="mt-1 text-2xl font-extrabold tracking-tight text-slate-900">
                    {p.price != null ? `$${p.price}` : "Custom"}
                    {p.price != null && <span className="text-xs font-medium text-slate-500"> / mo</span>}
                  </p>
                  <p className="mt-1 text-[11px] font-normal leading-4 text-slate-600">{p.tagline}</p>
                </th>
              );
            })}
          </tr>
        </thead>
        <tbody>
          <tr>
            <th colSpan={PLAN_ORDER.length + 1} scope="colgroup" className="sticky left-0 bg-slate-50 px-4 py-2 text-[11px] font-bold uppercase tracking-wider text-slate-500">
              Limits
            </th>
          </tr>
          {LIMIT_META.map((m) => (
            <tr key={m.key} className="border-t border-slate-100">
              <th scope="row" className="sticky left-0 z-[1] bg-white px-4 py-3 text-sm font-medium text-slate-700">
                {m.key === "users" ? "Team members" : m.label}
              </th>
              {PLAN_ORDER.map((k) => {
                const p = PLAN_CATALOG[k];
                const v = (k === currentKey ? contractTerms?.limits?.[m.key] : null) ?? (m.key === "users" ? p.maxUsers : p.limits[m.key]);
                const cap = trialCap(k, m.key, v);
                return (
                  <td key={k} className={cell(k)}>
                    {v != null ? (
                      <>{num(v)}{m.key === "audit.search_months" ? " months" : ""}</>
                    ) : (
                      <span className="inline-flex items-center gap-1 text-xs text-slate-600"><FileSignature className="h-3.5 w-3.5" />Per contract</span>
                    )}
                    {cap != null && (
                      <span className="mt-0.5 block text-xs font-medium text-amber-700">{num(cap)} during your trial</span>
                    )}
                  </td>
                );
              })}
            </tr>
          ))}

          <tr>
            <th colSpan={PLAN_ORDER.length + 1} scope="colgroup" className="sticky left-0 bg-slate-50 px-4 py-2 text-[11px] font-bold uppercase tracking-wider text-slate-500">
              Features
            </th>
          </tr>
          {FEATURE_META.map((f) => (
            <tr key={f.key} className="border-t border-slate-100">
              <th scope="row" className="sticky left-0 z-[1] bg-white px-4 py-3 text-sm font-medium text-slate-700">{f.label}</th>
              {PLAN_ORDER.map((k) => {
                const p = PLAN_CATALOG[k];
                const on = k === "enterprise" ? (k === currentKey ? contractTerms?.features?.[f.key] : null) ?? null : Boolean(p.features[f.key]);
                return (
                  <td key={k} className={cell(k)}>
                    {on === null ? (
                      <span className="inline-flex items-center gap-1 text-xs text-slate-600"><FileSignature className="h-3.5 w-3.5" />Per contract</span>
                    ) : on ? (
                      <Check className="mx-auto h-4 w-4 text-emerald-600" aria-label="Included" />
                    ) : (
                      <Minus className="mx-auto h-4 w-4 text-slate-500" aria-label="Not included" />
                    )}
                  </td>
                );
              })}
            </tr>
          ))}
          <tr className="border-t border-slate-100">
            <th scope="row" className="sticky left-0 z-[1] bg-white px-4 py-3 text-sm font-medium text-slate-700">Pricing models</th>
            {PLAN_ORDER.map((k) => {
              const labels = (k === currentKey && contractTerms?.pricingModels) || pricingModelLabels(PLAN_CATALOG[k].pricingModels);
              return (
                <td key={k} className={`${cell(k)} text-xs`}>
                  {labels ? labels.join(" · ") : "Per contract"}
                </td>
              );
            })}
          </tr>
        </tbody>
      </table>
      {hasTrialCaps && (
        <p className="border-t border-amber-100 bg-amber-50 px-4 py-2.5 text-xs text-amber-800">
          You're on a free trial, so the trial limits shown apply for now. The full {PLAN_CATALOG[currentKey].name} limits start when you activate a paid plan.
        </p>
      )}
      <p className="border-t border-slate-100 px-4 py-2.5 text-[11px] text-slate-500">
        These are Zoiko's prices to you, in USD, billed monthly. They are not the currency your customers pay in. Enterprise prices and limits are agreed in a contract.
      </p>
    </div>
  );
}
