import { Suspense, useEffect, useRef } from "react";
import { Navigate, useLocation, useNavigate } from "react-router-dom";

import { getStoredUser } from "../api/client";
import { mayFollowLink } from "../config/roles";
import { HubTabs } from "./billing-ui";
import { rememberTab } from "./lastTab";
import { Skeleton } from "./saas-ui";

const Loading = () => (
  <div role="status" aria-label="Loading" className="space-y-5">
    <Skeleton className="h-32 w-full" />
    <div className="grid grid-cols-2 gap-4 lg:grid-cols-4">{[0, 1, 2, 3].map((n) => <Skeleton key={n} className="h-24 w-full" />)}</div>
    <Skeleton className="h-64 w-full" />
  </div>
);

/** Pages that belong together, shown as tabs. Every tab has its own address (`path`), so a bookmark opens it (items 370, 372);
 *  a link of the short time when tabs were ?tab=dashboard on the first address still opens the right one.
 *  tabs: [{ key, label, hint, icon, Page, path }]. `entry`: the sidebar entry that opens the tab used last.
 *  `moved`: { key: path } for a ?tab= that is a page of its own now. */
export default function PageTabs({ label, tabs, entry, moved = {} }) {
  const { pathname, search, state, key } = useLocation();
  const navigate = useNavigate();
  const role = getStoredUser()?.role;
  const here = pathname.replace(/\/+$/, "");
  const active = tabs.find((t) => t.path === here) || tabs[0];
  const mine = tabs.filter((t) => t === active || mayFollowLink(role, t.path));

  const params = new URLSearchParams(search);
  const tab = params.get("tab");
  const asked = tab ? (Object.hasOwn(moved, tab) ? moved[tab] : mine.find((t) => t !== active && t.key === tab)?.path) : null;
  useEffect(() => { if (entry && !asked) rememberTab(entry, active.path); }, [entry, asked, active.path]);

  // A page reads its filter from the address when it opens. A count in the sidebar brings a filter, so it opens the page anew.
  const visit = useRef("");
  if (state?.fromCount) visit.current = key;

  if (asked) {
    params.delete("tab");
    return <Navigate to={{ pathname: asked, search: params.toString() }} replace />;
  }

  const Page = active.Page;
  const page = <Suspense fallback={<Loading />}><Page key={visit.current} /></Suspense>;
  if (mine.length < 2) return page;
  return (
    <>
      <HubTabs tabs={mine} active={active.key} onChange={(k) => navigate(mine.find((t) => t.key === k).path)} label={label} className="mb-5" />
      <div role="tabpanel" aria-label={active.label}>{page}</div>
    </>
  );
}

/** For a route table: a page component whose tabs can be fetched ahead, like any other page. */
export function tabbedPage(label, tabs, options) {
  const Tabbed = () => <PageTabs label={label} tabs={tabs} {...options} />;
  Tabbed.preload = () => Promise.all(tabs.map((t) => t.Page.preload?.()));
  return Tabbed;
}
