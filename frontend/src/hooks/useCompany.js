import { useEffect, useState } from "react";

import { getMyOrganization } from "../service/orgAdminService";
import { subscribeBillingConfigInvalidation } from "../service/billingConfigCache";

/** Item 356: the signed-in person's own company for the page header: { name, logo, loading }. Every member may read it.
 *  Read again when the settings are saved, because the logo is one of them. */
export default function useCompany(enabled = true) {
  const [state, setState] = useState({ name: "", logo: null, loading: true });
  useEffect(() => {
    if (!enabled) return undefined;
    let on = true;
    const load = () => Promise.resolve().then(() => getMyOrganization())
      .then((o) => { if (on) setState({ name: o?.display_name || o?.organization_name || "", logo: o?.logo_url || null, loading: false }); })
      .catch(() => { if (on) setState((s) => ({ ...s, loading: false })); });
    load();
    const stop = subscribeBillingConfigInvalidation?.(load);
    return () => { on = false; stop?.(); };
  }, [enabled]);
  return state;
}
