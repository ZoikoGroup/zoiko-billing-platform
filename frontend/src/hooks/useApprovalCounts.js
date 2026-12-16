import { useCallback, useEffect, useState } from "react";
import { useLocation } from "react-router-dom";
import { getApprovalCounts } from "../service/approvalsService";

// The number on the sidebar's Approvals item: everything waiting in the organization's inbox. Refreshed when the route
// changes and once a minute. A failed read shows no number (never a wrong one) and is retried on the next refresh.
export default function useApprovalCounts(enabled) {
  const { pathname } = useLocation();
  const [total, setTotal] = useState(null);

  const load = useCallback(() => {
    if (!enabled) return Promise.resolve();
    return Promise.resolve()
      .then(() => getApprovalCounts())
      .then((c) => setTotal(typeof c?.total === "number" ? c.total : null))
      .catch(() => setTotal(null));
  }, [enabled]);

  useEffect(() => { load(); }, [load, pathname]);
  useEffect(() => {
    if (!enabled) return undefined;
    const t = setInterval(load, 60000);
    return () => clearInterval(t);
  }, [enabled, load]);

  return { total, reload: load };
}
