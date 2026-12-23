import { Link } from "react-router-dom";
import { KeyRound } from "lucide-react";

import { MUTED, PANEL, STRONG } from "../tax-control-center/shared";

/* Shown at the MFA page's own address while TENANT_MFA_ENABLED is false (no silent redirect). */
export default function MfaOffMessage() {
  return (
    <section aria-labelledby="mfa-off-title" className={`${PANEL} max-w-xl`} data-testid="mfa-off-message">
      <KeyRound className="mb-2 h-6 w-6 text-slate-500" aria-hidden="true" />
      <h2 id="mfa-off-title" className={`text-base font-semibold ${STRONG}`}>MFA is turned off for this platform.</h2>
      <p className={`mt-1 text-sm ${MUTED}`}>Tax approvals do not ask for a code right now. Any MFA you already set up is kept.</p>
      <Link to="/billing/tax/governance/overview" className="mt-3 inline-flex min-h-11 items-center rounded-lg bg-blue-700 px-4 text-sm font-semibold text-white hover:bg-blue-800 focus:outline-none focus-visible:ring-4 focus-visible:ring-blue-200">
        Back to Tax overview
      </Link>
    </section>
  );
}
