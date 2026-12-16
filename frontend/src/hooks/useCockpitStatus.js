import { useCallback, useEffect, useState } from "react";
import { getBillingKillSwitch } from "../service/commercialService";
import { getAttentionCounts } from "../service/commandCenterService";
import { useCommandCenter } from "../context/CommandCenterContext";
import { useAuth } from "../context/AuthContext";
import usePolling from "./usePolling";

const POLL_INTERVAL_MS = 60000;
const TRIAGE_PATH = "/super-admin/triage";

// The Triage badge used to show every open incident, so it read "13" before
// and after the operator opened the page — opening it never changed anything,
// and it looked like an unread count that wouldn't clear. It now behaves like
// one: it counts open, un-acknowledged incidents that appeared (or reopened)
// since this admin last had Triage open, and clears when they open it.
// The full open count is still on the Triage page itself.
const seenKey = (userId) => `zb.triage.lastSeenAt.${userId ?? "me"}`;

function readSeen(userId) {
  try {
    return window.localStorage.getItem(seenKey(userId));
  } catch {
    return null;
  }
}

function writeSeen(userId, iso) {
  try {
    window.localStorage.setItem(seenKey(userId), iso);
  } catch {
    // Private mode / storage full: the badge falls back to the open count.
  }
}

// Feeds the pinned cockpit strip so nav items don't each fire their own
// request. The triage summary is NOT fetched here: CommandCenterContext
// already fetches it once per cycle (and exposes it as triageSummary). This
// hook polls the kill switch and the "new since last visit" incident count.
// A failing fetch keeps its last known value (or null on first load) and logs
// to the console.
export default function useCockpitStatus(enabled, pathname = "") {
  const shell = useCommandCenter({ required: false });
  const { user } = useAuth() ?? {};
  const userId = user?.id;
  const triageSummary = shell?.triageSummary ?? null;
  const onTriage = pathname === TRIAGE_PATH || pathname.startsWith(`${TRIAGE_PATH}/`);
  const [state, setState] = useState({
    openIncidents: null,
    killSwitchEnabled: null,
    loading: true,
    error: null,
  });
  const [newSince, setNewSince] = useState(null);
  const [seenAt, setSeenAt] = useState(() => readSeen(userId));

  // Being on the Triage page counts as having seen everything open right now.
  useEffect(() => {
    if (!enabled || !onTriage) return undefined;
    const mark = () => {
      const iso = new Date().toISOString();
      writeSeen(userId, iso);
      setSeenAt(iso);
      setNewSince(0);
    };
    mark();
    const timer = setInterval(mark, POLL_INTERVAL_MS);
    // Leaving the page also marks it, so anything shown while it was open
    // doesn't come back as "new".
    return () => {
      clearInterval(timer);
      mark();
    };
  }, [enabled, onTriage, userId]);

  useEffect(() => {
    setSeenAt(readSeen(userId));
  }, [userId]);

  const loadKillSwitch = useCallback(
    () =>
      getBillingKillSwitch().then(
        (value) => {
          setState((prev) => ({
            ...prev,
            killSwitchEnabled: !!value?.enabled,
            loading: false,
            error: null,
          }));
        },
        (reason) => {
          console.error("Cockpit status: billing-kill-switch fetch failed", reason);
          setState((prev) => ({ ...prev, loading: false, error: reason ?? null }));
        }
      ),
    []
  );

  const loadNewSince = useCallback(() => {
    if (!seenAt) return Promise.resolve();
    return getAttentionCounts(seenAt).then(
      (counts) => setNewSince(typeof counts?.new_since === "number" ? counts.new_since : null),
      () => setNewSince(null)
    );
  }, [seenAt]);

  const load = useCallback(() => {
    loadKillSwitch();
    if (!onTriage) loadNewSince();
  }, [loadKillSwitch, loadNewSince, onTriage]);

  useEffect(() => {
    if (!enabled) return undefined;
    load();
    return undefined;
  }, [enabled, load]);

  usePolling(load, POLL_INTERVAL_MS, { enabled });

  const totalOpen = triageSummary?.incidents?.counts?.total_open ?? state.openIncidents;
  // Never visited (or the count couldn't be read): fall back to everything open.
  const openIncidents = onTriage ? 0 : seenAt && newSince !== null ? newSince : totalOpen;
  return { ...state, openIncidents, totalOpenIncidents: totalOpen };
}
