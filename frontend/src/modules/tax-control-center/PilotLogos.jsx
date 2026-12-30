import { useLogoLoads } from "../../utils/logoLoads";
import { MUTED, PANEL, STRONG, TaxStatusBadge } from "./shared";

/* Item 345: "Logo loads", one row per pilot company. This page loads the uploaded picture from its public address, as a customer's
 * browser would. A link to another website is only named, never opened from here. */

const WORDS = {
  checking: "Checking that the picture loads…",
  yes: "The picture loads from its public address.",
  no: "The logo is saved, but its public address does not show it. Check PUBLIC_API_URL on the server and that the address is reachable.",
  link: "The company uses a link to another website. It is not opened from here; ask them to upload the picture instead.",
  none: "No logo uploaded yet. Invoices show the company's name.",
};

function Row({ logo }) {
  const loads = useLogoLoads(logo.url);
  const state = logo.kind === "uploaded" ? loads || "checking" : logo.kind;
  return (
    <li data-testid={`pilot-logo-${logo.organization_id}`} data-state={state} className="border-t border-slate-200 py-2.5 text-sm first:border-t-0 dark:border-slate-700">
      <p className={`flex flex-wrap items-center gap-2 font-semibold ${STRONG}`}><span className="min-w-0 break-words">Logo loads: {logo.organization_name}</span>
        {state === "checking" ? null : <TaxStatusBadge status={state === "yes" ? "DONE" : "NOT_DONE"} />}</p>
      <p role="status" className={STRONG}>{WORDS[state]}</p>
    </li>
  );
}

export default function PilotLogos({ logos }) {
  if (!logos) return null;
  return (
    <section className={PANEL} aria-label="Logos of the pilot companies" data-testid="pilot-logos">
      <h2 className={`text-base font-semibold ${STRONG}`}>Logos of the pilot companies</h2>
      {logos.length === 0 ? <p className={`mt-1 text-sm ${MUTED}`}>No pilot company is named yet.</p> : <ul className="mt-2">{logos.map((l) => <Row key={l.organization_id} logo={l} />)}</ul>}
    </section>
  );
}
