import { Link } from "react-router-dom";

import { TaxStatusBadge } from "../tax-control-center/shared";
import { useLegalEntities } from "./common";
import { entityHeading, entityIncomplete } from "./EntityScreens";
import { SetupStepper, useSetupProgress } from "./SetupStepper";

/* The status block of the Tax overview page (23 Dec 2026): per seller entity, its tax regime and the setup stepper. The same data
 * and the same stepper as Governed tax > Overview. Read-only. Shows nothing when the entities cannot be read (a role without
 * access), so the rest of the page is never blocked by it. */
export default function TaxSetupStatus() {
  const { entities, error } = useLegalEntities();
  const progress = useSetupProgress(entities);
  if (error || entities.length === 0) return null;
  return (
    <section aria-labelledby="tax-setup-title" data-testid="tax-setup-status"
             className="rounded-2xl border border-slate-200 bg-white p-4 shadow-sm dark:border-slate-700 dark:bg-slate-900 sm:p-6">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 id="tax-setup-title" className="text-base font-bold text-slate-900 dark:text-slate-100">Tax status and setup</h2>
        <Link to="/billing/tax/governance/overview" className="text-sm font-semibold text-blue-800 underline underline-offset-2 dark:text-blue-300">Open Governed tax</Link>
      </div>
      <ul className="mt-3 space-y-3">
        {entities.map((e) => {
          const name = entityHeading(e);
          return (
            <li key={e.id} className="rounded-xl border border-slate-200 p-3 dark:border-slate-700">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <span className="font-semibold text-slate-900 dark:text-slate-100">{name}</span>
                <TaxStatusBadge status={e.tax_regime} />
              </div>
              <SetupStepper entity={e} incomplete={entityIncomplete(e)} progress={progress[e.id]} name={name} />
            </li>
          );
        })}
      </ul>
    </section>
  );
}
