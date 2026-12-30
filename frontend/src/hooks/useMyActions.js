import { useEffect, useSyncExternalStore } from "react";
import { APPROVALS_CHANGED } from "../service/approvalsService";
import { getMyActions, hasMyActions } from "../service/myActionsService";

// One list for the badge, the page and the Next step panel, read once for all of them: when the route changes, after a
// decision, and once a minute. A failed read shows no number (never a wrong one).
const EMPTY = { role: null, data: null, error: null, loading: false };
let state = EMPTY;
let running = null;
let users = 0;
let timer = null;
const listeners = new Set();
const publish = (next) => { state = next; listeners.forEach((l) => l()); };
const subscribe = (l) => { listeners.add(l); return () => listeners.delete(l); };

export function reloadMyActions(role = state.role) {
  if (!hasMyActions(role)) return Promise.resolve();
  if (running?.role === role) return running.promise;
  if (state.role !== role) publish({ ...EMPTY, role, loading: true });
  const promise = Promise.resolve().then(() => getMyActions(role))
    .then((data) => publish({ role, data: Array.isArray(data?.items) ? data : null, error: null, loading: false }))
    .catch((error) => publish({ role, data: null, error, loading: false }))
    .finally(() => { running = null; });
  running = { role, promise };
  return promise;
}
/** Tests start from nothing. */
export const resetMyActions = () => { running = null; publish(EMPTY); };

const again = () => { reloadMyActions(); };

export default function useMyActions(role, refreshKey) {
  const enabled = hasMyActions(role);
  const now = useSyncExternalStore(subscribe, () => state, () => state);
  useEffect(() => { if (enabled) reloadMyActions(role); }, [enabled, role, refreshKey]);
  useEffect(() => {
    if (!enabled) return undefined;
    users += 1;
    if (users === 1) { timer = setInterval(again, 60000); window.addEventListener(APPROVALS_CHANGED, again); }
    return () => {
      users -= 1;
      if (users === 0) { clearInterval(timer); window.removeEventListener(APPROVALS_CHANGED, again); }
    };
  }, [enabled]);
  const own = enabled && now.role === role ? now : EMPTY;
  return { items: own.data?.items || [], mine: own.data ? own.data.counts?.mine ?? null : null, ready: Boolean(own.data), error: own.error,
    reload: () => reloadMyActions(role) };
}
