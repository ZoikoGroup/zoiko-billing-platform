import { useEffect } from "react";

/** The browser tab says what waits: "(3) Approvals" on the Approvals page, "(3) My work" at home, "(3) Zoiko Billing" elsewhere
 *  (item 301). The number is the sidebar's own, so the two never differ. Without a number (not read yet) there is none. */
export const waitingTitle = (count, pathname) => {
  const page = pathname === "/billing/approvals" ? "Approvals" : pathname === "/billing/my-work" ? "My work" : "Zoiko Billing";
  return count > 0 ? `(${count}) ${page}` : page;
};

export default function useWaitingTitle(enabled, count, pathname) {
  useEffect(() => {
    if (!enabled) return undefined;
    const before = document.title;
    return () => { document.title = before; };
  }, [enabled]);
  useEffect(() => { if (enabled) document.title = waitingTitle(count, pathname); }, [enabled, count, pathname]);
}
