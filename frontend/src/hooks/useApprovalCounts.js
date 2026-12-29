import { useCallback, useEffect, useState } from "react";
import { useLocation } from "react-router-dom";
import { getApprovalCounts } from "../service/approvalsService";

// The number on the sidebar's Approvals item: what this person can decide, the same number as the inbox's
// "Waiting for me" tab (item 119). Refreshed when the route
// changes, after a decision, and once a minute. A failed read shows no number (never a wrong one) and is retried on the next refresh.
export default function useApprovalCounts(enabled) {
  const { pathname } = useLocation();
  const [total, setTotal] = useState(null);

  const load = useCallback(() => {
    if (!enabled) return Promise.resolve();
    return Promise.resolve()
      .then(() => getApprovalCounts())
      .then((c) => setTotal(typeof c?.waiting_for_me === "number" ? c.waiting_for_me : typeof c?.total === "number" ? c.total : null))
      .catch(() => setTotal(null));
  }, [enabled]);

  useEffect(() => { load(); }, [load, pathname]);
  useEffect(() => {
    if (!enabled) return undefined;
    const t = setInterval(load, 60000);
    window.addEventListener("zoiko:approvals-changed", load);
    return () => { clearInterval(t); window.removeEventListener("zoiko:approvals-changed", load); };
  }, [enabled, load]);

  return { total, reload: load };
}
