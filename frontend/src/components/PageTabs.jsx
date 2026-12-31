import { useSearchParams } from "react-router-dom";

import { getStoredUser } from "../api/client";
import { mayFollowLink } from "../config/roles";
import { HubTabs } from "./billing-ui";

/** Item 352: pages that belong together, on one address with tabs (?tab=dashboard). The first tab is the plain address.
 *  tabs: [{ key, label, icon, Page, was }]; `was` is the address the tab had before, which also says who may open it. */
export default function PageTabs({ label, tabs }) {
  const [params, setParams] = useSearchParams();
  const role = getStoredUser()?.role;
  const mine = tabs.filter((t) => !t.was || mayFollowLink(role, t.was));
  const active = mine.find((t) => t.key === params.get("tab")) || mine[0];
  const open = (key) => setParams(key === mine[0].key ? {} : { tab: key });
  const Page = active.Page;
  if (mine.length < 2) return <Page />;
  return (
    <>
      <HubTabs tabs={mine} active={active.key} onChange={open} label={label} className="mb-5" />
      <div role="tabpanel" aria-label={active.label}><Page /></div>
    </>
  );
}

/** For a route table: a page component whose first tab can be fetched ahead, like any other page. */
export function tabbedPage(label, tabs) {
  const Tabbed = () => <PageTabs label={label} tabs={tabs} />;
  Tabbed.preload = tabs[0].Page.preload;
  return Tabbed;
}
