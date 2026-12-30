import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { getStoredUser } from "../../api/client";
import { APPROVALS_CHANGED, listApprovals } from "../../service/approvalsService";
import { useLegalEntities } from "./common";
import CompanySetup, { RegimeChip } from "./CompanySetup";
import { entityHeading } from "./EntityScreens";
import { useCompaniesSetup } from "./setupProgress";

/** For a Finance Approver: how many tax requests they can decide, from the live inbox. */
function WaitingForYou() {
  const [n, setN] = useState(null);
  useEffect(() => {
    let live = true;
    const read = () => Promise.resolve().then(() => listApprovals({ tab: "tax" }))
      .then((d) => { if (live) setN((d?.items || []).filter((i) => i.can_decide).length); }).catch(() => { if (live) setN(null); });
    read();
    window.addEventListener(APPROVALS_CHANGED, read);
    return () => { live = false; window.removeEventListener(APPROVALS_CHANGED, read); };
  }, []);
  if (n === null) return null;
  return (
    <p data-testid="tax-waiting-for-you" className={`mt-3 flex flex-wrap items-center justify-between gap-2 rounded-xl p-3 text-sm ${n ? "bg-blue-50 text-blue-950" : "bg-slate-50 text-slate-800"}`}>
      <span><span className="font-semibold">Waiting for you: {n}</span>{n ? ` tax request${n === 1 ? "" : "s"}` : ". The steps below are for others."}</span>
      {n ? <Link to="/billing/approvals?tab=waiting&type=tax" className="inline-flex min-h-11 items-center font-semibold text-blue-800 underline underline-offset-2 md:min-h-8">Review</Link> : null}
    </p>
  );
}

/* The status block of the Tax overview page: per company, how its tax is worked out and where its setup is, in the same steps as
 * Set up a country (item 300). Read-only. Shows nothing when the companies cannot be read (a role without access). */
export default function TaxSetupStatus() {
  const { entities, error } = useLegalEntities();
  const { byId, error: setupError, reload } = useCompaniesSetup();
  const decides = getStoredUser()?.role === "finance_approver";
  if (error || entities.length === 0) return null;
  return (
    <section aria-labelledby="tax-setup-title" data-testid="tax-setup-status"
             className="rounded-2xl border border-slate-200 bg-white p-4 shadow-sm dark:border-slate-700 dark:bg-slate-900 sm:p-6">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 id="tax-setup-title" className="text-base font-bold text-slate-900 dark:text-slate-100">Tax status and setup</h2>
        <Link to="/billing/tax/governance/overview" className="text-sm font-semibold text-blue-800 underline underline-offset-2 dark:text-blue-300">Open Governed tax</Link>
      </div>
      {decides ? <WaitingForYou /> : null}
      {setupError ? (
        <p role="alert" className="mt-3 rounded-xl border border-red-200 bg-red-50 p-3 text-sm text-red-900">
          The setup steps could not be loaded. <button type="button" onClick={reload} className="min-h-9 font-semibold underline">Retry</button>
        </p>
      ) : null}
      <ul className="mt-3 space-y-3">
        {entities.map((e) => {
          const name = entityHeading(e);
          return (
            <li key={e.id} className="rounded-xl border border-slate-200 p-3 dark:border-slate-700 sm:p-4">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <h3 className="min-w-0 wrap-anywhere font-semibold text-slate-900 dark:text-slate-100">{name}</h3>
                <RegimeChip regime={e.tax_regime} />
              </div>
              {setupError ? null : <CompanySetup row={byId?.[e.id]} name={name} />}
            </li>
          );
        })}
      </ul>
    </section>
  );
}
