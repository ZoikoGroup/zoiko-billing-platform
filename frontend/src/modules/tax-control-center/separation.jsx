import { useEffect, useState } from "react";
import { AlertTriangle, Users } from "lucide-react";

import { getTenantDeciders } from "./taxRegistryService";
import { stepAccess } from "./guide";
import { DefinitionList, MUTED, STRONG, usePeopleNames, useTaxPeople } from "./shared";

/* Separation of duties, made visible (29 Dec 2026, item 166). Display only: the server refuses what these lines say it will,
 * and nothing here enables or blocks a button. Whoever drafted, submitted, approved or published a market can't decide a
 * company's request to use it. */

/** What GET …/tenant-deciders says about a market version, for the person signed in; null while it loads or when it fails. */
function useDeciders(id, status) {
  const [data, setData] = useState(null);
  useEffect(() => {
    let cancelled = false;
    Promise.resolve(getTenantDeciders(id)).then((d) => { if (!cancelled) setData(d?.people ? d : null); }).catch(() => {});
    return () => { cancelled = true; };
  }, [id, status]);
  return data;
}

function Box({ children, testId }) {
  return (
    <section data-testid={testId} aria-label="Separation of duties" className="space-y-2 rounded-xl border border-slate-200 p-3 text-sm dark:border-slate-700">
      <h3 className={`flex items-center gap-1.5 text-sm font-bold ${STRONG}`}><Users size={16} aria-hidden="true" /> Separation of duties</h3>
      {children}
    </section>
  );
}

function WhoDidWhat({ version }) {
  const nameOf = usePeopleNames(version.people);
  return (
    <DefinitionList rows={[["Drafted by", version.created_by_user_id], ["Submitted by", version.maker_user_id], ["Approved by", version.checker_user_id],
      ["Published by", version.publisher_user_id]].map(([label, id]) => [label, id == null ? (label === "Drafted by" ? "The system" : "Nobody yet") : nameOf(id)])} />
  );
}

const NOBODY = "Nobody. Give the Tenant Tax Approver role to someone who had no part in this market.";

export function MarketDuties({ version }) {
  const data = useDeciders(version.id, version.status);
  return (
    <Box testId="market-duties">
      <WhoDidWhat version={version} />
      {data && (
        <>
          <p className={`break-words ${STRONG}`}>
            <span className="font-semibold">Can decide tenant proposals for this market: </span>
            {data.people.length ? data.people.join(", ") : <span className="text-amber-900 dark:text-amber-200">{NOBODY}</span>}
          </p>
          <p className={STRONG}>{data.you_can ? "You can decide them." : `Not you: ${data.not_you}.`}</p>
        </>
      )}
    </Box>
  );
}

/** In the dialog that approves or publishes a market: what the person gives up, and who is left to do it. */
export function MarketPartWarning({ versionId }) {
  const data = useDeciders(versionId);
  const already = data?.not_you?.endsWith("this market");
  return (
    <div data-testid="market-part-warning" role="note"
      className="flex items-start gap-2 rounded-lg border border-amber-200 bg-amber-50 p-3 text-sm text-amber-900 dark:border-amber-800 dark:bg-amber-950 dark:text-amber-200">
      <AlertTriangle size={16} className="mt-0.5 shrink-0" aria-hidden="true" />
      <div className="min-w-0 break-words">
        <p className="font-semibold">{already ? `You can't approve companies' requests for this market: ${data.not_you}.` : "After this, you can't approve companies' requests for this market."}</p>
        {data && <p>{data.without_you.length ? `Who still can: ${data.without_you.join(", ")}.` : `Who still can: nobody. Give the Tenant Tax Approver role to someone else first, or let another Tax Publisher do this step.`}</p>}
      </div>
    </div>
  );
}

const UNDECIDED = ["PENDING_REVIEW", "VALIDATION_FAILED", "VALIDATED", "IN_APPROVAL", "APPROVED"];

export function PackDuties({ pack, user }) {
  const people = useTaxPeople();
  const a = stepAccess("checker", pack, user, people);
  return (
    <Box testId="pack-duties">
      <WhoDidWhat version={pack} />
      {UNDECIDED.includes(pack.status) && (
        <>
          <p className={`break-words ${STRONG}`}>
            <span className="font-semibold">Can still sign, approve or publish this version: </span>
            {[a.you && "you", ...(a.people || [])].filter(Boolean).join(", ") || a.nobody}
          </p>
          {!a.you && <p className={STRONG}>Not you: {a.blocked.charAt(0).toLowerCase()}{a.blocked.slice(1)}</p>}
        </>
      )}
      <p className={`text-xs ${MUTED}`}>Work on a rule pack doesn&apos;t stop anyone from deciding tenant proposals. Drafting, submitting, approving or publishing a market does.</p>
    </Box>
  );
}
