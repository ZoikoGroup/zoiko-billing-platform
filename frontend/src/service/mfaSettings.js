import { useEffect, useState } from "react";

import { api } from "./api";

/* The two server MFA switches (TENANT_MFA_ENABLED, SUPER_ADMIN_MFA_REQUIRED), as reported by GET /api/auth/mfa/status.
 * Read-only: the app can never change them. Until the answer arrives (or if it fails) both count as ON, so nothing is hidden by
 * mistake. One request is shared by every component. */
const DEFAULTS = { tenantEnabled: true, staffRequired: true, loaded: false };
let cached = null;

export function loadMfaSettings() {
  if (!cached) {
    cached = (async () => {
      try {
        const s = await api.get("/api/auth/mfa/status");
        return { tenantEnabled: s?.tenant_mfa_enabled !== false, staffRequired: s?.staff_mfa_required !== false, loaded: true };
      } catch {
        return { ...DEFAULTS };
      }
    })();
  }
  return cached;
}

export function resetMfaSettings() { cached = null; }

export function useMfaSettings() {
  const [settings, setSettings] = useState(DEFAULTS);
  useEffect(() => {
    let live = true;
    loadMfaSettings().then((s) => { if (live) setSettings(s); });
    return () => { live = false; };
  }, []);
  return settings;
}
