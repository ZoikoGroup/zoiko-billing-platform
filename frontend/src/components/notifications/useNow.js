import { useSyncExternalStore } from "react";

// One shared minute clock for every relative timestamp ("5 min ago"), so
// times stay correct without a timer per row.
const TICK_MS = 30000;
let now = Date.now();
let timer = null;
const subs = new Set();

function subscribe(cb) {
  subs.add(cb);
  if (!timer) {
    timer = setInterval(() => { now = Date.now(); subs.forEach((s) => s()); }, TICK_MS);
  }
  return () => {
    subs.delete(cb);
    if (!subs.size && timer) { clearInterval(timer); timer = null; }
  };
}

export default function useNow() {
  return useSyncExternalStore(subscribe, () => now, () => now);
}
