import { useEffect, useState } from "react";
import { loadGlobalBillingConfig } from "../../../service/billingConfigCache";

/**
 * UK Part B, B2: whether this tenant's billing.discount_before_tax flag is on (the billing configuration response
 * carries it as discount_before_tax). False until the configuration loads and on any error, which is the server's
 * own default, so a preview never shows less tax than the server would charge by default.
 */
export default function useDiscountBeforeTax() {
  const [on, setOn] = useState(false);
  useEffect(() => {
    let live = true;
    // Started inside a promise so a loader that throws synchronously is caught too.
    Promise.resolve()
      .then(() => loadGlobalBillingConfig())
      .then((config) => { if (live) setOn(Boolean(config && config.discount_before_tax)); })
      .catch(() => {});
    return () => { live = false; };
  }, []);
  return on;
}
