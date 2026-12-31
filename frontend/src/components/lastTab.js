import { getStoredUser } from "../api/client";

/* Item 372: which tab of a page with tabs this person had open last. Kept in this browser only, for each person. */
const keyOf = (entry) => `zoiko.tab:${entry}:${getStoredUser()?.id ?? ""}`;

export function rememberTab(entry, path) {
  try { window.localStorage.setItem(keyOf(entry), path); } catch { /* not remembered */ }
}

/** The address an entry of the menu opens: the tab used last if it is (still) one of `paths`, else the first. */
export function lastTabOf(entry, paths) {
  try {
    const kept = window.localStorage.getItem(keyOf(entry));
    return paths.includes(kept) ? kept : paths[0];
  } catch { return paths[0]; }
}
