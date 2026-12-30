import { Link } from "react-router-dom";
import { ArrowRight } from "lucide-react";
import { StepTrack } from "../../components/saas-ui";
import { regimeIs } from "./regime";

/* The one setup guide (item 300): the same seven steps, in the same order and with the same "done", as Set up a country. */

/** How a company's tax is worked out, as a plain label: flat, no border and no icon, so it never looks like a control. */
export function RegimeChip({ regime }) {
  const governed = regimeIs(regime, "GOVERNED");
  return <span data-testid="regime-chip" className={`inline-block rounded-md px-2 py-1 text-xs font-semibold ${governed ? "bg-emerald-100 text-emerald-900" : "bg-slate-100 text-slate-800"}`}>{governed ? "Governed" : "Legacy manual"}</span>;
}

/** `row` = one company of GET /country-setup/companies. An Org Admin gets the button of the next step; anybody else reads who has it. */
export default function CompanySetup({ row, name }) {
  if (!row) return <p className="mt-2 text-sm text-slate-700" role="status">Checking setup…</p>;
  if (!row.steps) {
    return <p className="mt-2 text-sm text-slate-700">{row.governed ? "Governed tax is on for this company." : `${row.country_name || "This country"} can't be set up here yet. Your team enters its tax by hand.`}</p>;
  }
  const { next } = row;
  const first = row.steps.find((s) => s.state !== "done");
  // Somebody at Zoiko or in Finance has it: name the step, as the page itself words it as a finished thing.
  const nextStep = next && row.steps[next.step - 1]?.state === "waiting" ? row.steps[next.step - 1].label : next?.label;
  const steps = row.steps.map((s) => ({ ...s, actor: s.who, state: next?.mine && s === first && s.state === "todo" ? "next" : s.state }));
  const label = `Setup steps for ${name}`;
  return (
    <div data-testid={`setup-${row.entity_id}`} className="mt-3 space-y-3">
      <div>
        <div className="h-2 overflow-hidden rounded-full bg-slate-100" role="progressbar" aria-label={`Setup progress for ${name}`} aria-valuemin={0} aria-valuemax={row.total}
          aria-valuenow={row.done} aria-valuetext={`${row.done} of ${row.total} steps done`}>
          <div className="h-full rounded-full bg-emerald-600" style={{ width: `${(row.done / row.total) * 100}%` }} />
        </div>
        <p className="mt-1 text-sm font-medium text-slate-800">{row.done} of {row.total} steps done</p>
      </div>
      {next ? (
        <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl bg-slate-50 p-3">
          <p className="min-w-0 wrap-anywhere text-sm text-slate-800" data-testid={`next-${row.entity_id}`}>
            <span className="font-semibold">Next:</span> {nextStep}.{next.mine ? null : <> <span className="font-medium text-amber-900">Waiting for {next.waits_for}.</span></>}{next.advice ? ` ${next.advice}` : ""}
          </p>
          {next.mine ? (
            <Link to={next.link} className="inline-flex min-h-11 items-center gap-1.5 rounded-lg bg-blue-700 px-4 text-sm font-semibold text-white hover:bg-blue-800 focus:outline-none focus-visible:ring-4 focus-visible:ring-blue-200">
              {next.button} <ArrowRight size={15} aria-hidden="true" />
            </Link>
          ) : null}
        </div>
      ) : <p className="text-sm text-slate-800" data-testid={`next-${row.entity_id}`}>Everything is set up for this company.</p>}
      <details className="text-sm" open={next?.mine || undefined}>
        <summary className="inline-flex min-h-11 cursor-pointer items-center rounded font-semibold text-blue-800 underline underline-offset-2 focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-600">All {row.total} steps</summary>
        <div className="mt-2"><StepTrack steps={steps} orientation="horizontal" label={label} /></div>
      </details>
    </div>
  );
}
