import { useMfaSettings } from "../service/mfaSettings";

/* Amber banner for Super Admins only (never customers): shown while either MFA server setting is false. */
export default function MfaOffBanner({ role }) {
  const { tenantEnabled, staffRequired } = useMfaSettings();
  if (role !== "super_admin" || (tenantEnabled && staffRequired)) return null;
  return (
    <p role="status" data-testid="mfa-off-banner" className="mb-4 rounded-lg border border-amber-300 bg-amber-50 px-3 py-2 text-sm font-medium text-amber-900">
      MFA is turned off on this server. Turn it back on before go-live.
    </p>
  );
}
