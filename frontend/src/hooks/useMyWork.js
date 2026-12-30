import { useCallback, useEffect, useState } from "react";
import { APPROVALS_CHANGED } from "../service/approvalsService";
import { getMyWork } from "../service/myWorkService";

/** My work, live (item 301): read when the page opens, after every decision and once a minute. A failed refresh keeps what is on
 *  the screen; only a failed first read is an error. */
export default function useMyWork(enabled = true) {
  const [state, setState] = useState({ data: null, error: null });
  const reload = useCallback(() => {
    if (!enabled) return Promise.resolve();
    return Promise.resolve().then(getMyWork)
      .then((data) => setState({ data, error: null }))
      .catch((err) => setState((s) => (s.data ? s : { data: null, error: err?.message || "Try again." })));
  }, [enabled]);
  useEffect(() => { reload(); }, [reload]);
  useEffect(() => {
    if (!enabled) return undefined;
    const t = setInterval(reload, 60000);
    window.addEventListener(APPROVALS_CHANGED, reload);
    return () => { clearInterval(t); window.removeEventListener(APPROVALS_CHANGED, reload); };
  }, [enabled, reload]);
  return { ...state, reload };
}
