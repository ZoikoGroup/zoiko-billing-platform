import { useEffect, useState } from "react";

import { getStoredUser } from "../api/client";
import { getMyOrganization } from "../service/orgAdminService";
import { subscribeBillingConfigInvalidation } from "../service/billingConfigCache";
import { realName } from "../utils/companyLabel";

// The last answer, for the person it was given to: the name does not blink away on every page, and one failed read does not lose it.
let last = null;
const who = () => { const u = getStoredUser(); return u ? `${u.id ?? u.user_id ?? u.email ?? ""}:${u.organization_id ?? ""}` : ""; };
export function forgetCompany() { last = null; }

// Item 362: a read that fails is tried again, a little later each time. Until there is an answer the header keeps its loading shape.
const RETRY_AFTER = [1000, 3000, 10000, 30000];

/** Items 356 and 362: the signed-in person's own company for the page header: { name, logo, loading }. Every member may read it.
 *  `loading` stays true until the real name is known, so nobody has to write something in its place. Read again when the
 *  settings are saved, because the logo is one of them. */
export default function useCompany(enabled = true) {
  const [state, setState] = useState(() => (last && last.who === who() ? last.company : { name: "", logo: null, loading: true }));
  useEffect(() => {
    if (!enabled) return undefined;
    let on = true, tries = 0, timer = null;
    const load = () => {
      clearTimeout(timer);
      Promise.resolve().then(() => getMyOrganization()).then((o) => {
        const name = realName(o?.display_name) || realName(o?.organization_name) || realName(o?.legal_name);
        if (!name) throw new Error("no name in the answer");
        const company = { name, logo: o.logo_url || null, loading: false };
        last = { who: who(), company };
        tries = 0;
        if (on) setState(company);
      }).catch(() => {
        if (on) timer = setTimeout(load, RETRY_AFTER[Math.min(tries++, RETRY_AFTER.length - 1)]);
      });
    };
    load();
    const stop = subscribeBillingConfigInvalidation?.(load);
    return () => { on = false; clearTimeout(timer); stop?.(); };
  }, [enabled]);
  return state;
}
