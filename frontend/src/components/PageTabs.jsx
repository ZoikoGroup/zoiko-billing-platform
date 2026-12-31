import { Navigate, useLocation, useNavigate } from "react-router-dom";

import { getStoredUser } from "../api/client";
import { mayFollowLink } from "../config/roles";
import { HubTabs } from "./billing-ui";

/** Pages that belong together, shown as tabs. Every tab has its own address (`path`), which the sidebar opens too (item 370);
 *  a link of the short time when tabs were ?tab=dashboard on the first address still opens the right one.
 *  tabs: [{ key, label, icon, Page, path }]. */
export default function PageTabs({ label, tabs }) {
  const { pathname, search } = useLocation();
  const navigate = useNavigate();
  const role = getStoredUser()?.role;
  const here = pathname.replace(/\/+$/, "");
  const active = tabs.find((t) => t.path === here) || tabs[0];
  const mine = tabs.filter((t) => t === active || mayFollowLink(role, t.path));

  const params = new URLSearchParams(search);
  const asked = active === tabs[0] ? mine.find((t) => t !== active && t.key === params.get("tab")) : null;
  if (asked) {
    params.delete("tab");
    return <Navigate to={{ pathname: asked.path, search: params.toString() }} replace />;
  }

  const Page = active.Page;
  if (mine.length < 2) return <Page />;
  return (
    <>
      <HubTabs tabs={mine} active={active.key} onChange={(key) => navigate(mine.find((t) => t.key === key).path)} label={label} className="mb-5" />
      <div role="tabpanel" aria-label={active.label}><Page /></div>
    </>
  );
}

/** For a route table: a page component whose tabs can be fetched ahead, like any other page. */
export function tabbedPage(label, tabs) {
  const Tabbed = () => <PageTabs label={label} tabs={tabs} />;
  Tabbed.preload = () => Promise.all(tabs.map((t) => t.Page.preload?.()));
  return Tabbed;
}
