import { useEffect, useState } from "react";

import { Button } from "../../components/billing-ui";
import { invalidateGlobalBillingConfig } from "../../service/billingConfigCache";
import { copyCompanyAddress, getAddressCopies } from "./governanceService";

/* Item 346: the company's address and the one in My Organization or Billing Settings differ. Shown on both pages. One click copies the
 * company's address to one place; the server checks that both addresses are still the ones shown here and writes an audit row. */

export default function AddressCopies({ admin, entityId, reload = 0, onDone }) {
  const [data, setData] = useState(null);
  const [busy, setBusy] = useState(null);
  const [said, setSaid] = useState(null);
  useEffect(() => {
    let on = true;
    Promise.resolve().then(() => getAddressCopies()).then((r) => { if (on) setData(r); }).catch(() => { if (on) setData(null); });
    return () => { on = false; };
  }, [reload]);
  if (!data || (entityId !== undefined && data.entity_id !== entityId)) return null;
  const copy = async (p) => {
    setBusy(p.place); setSaid(null);
    try {
      setData(await copyCompanyAddress({ place: p.place, shown: data.address, current: p.address }));
      if (p.place === "billing_settings") invalidateGlobalBillingConfig();
      setSaid({ ok: true, text: `${p.label} now has this address.` });
      onDone?.(p.place);
    } catch (e) { setSaid({ ok: false, text: e?.message || "The address could not be saved. Try again." }); } finally { setBusy(null); }
  };
  if (!data.places?.length && !said) return null;
  return (
    <div data-testid="address-copies" className="mt-2 rounded-lg bg-amber-50 px-3 py-2 text-sm text-amber-950">
      {data.places?.length ? <>
        <p className="font-semibold">Your addresses differ</p>
        <p className="break-words">The company record of {data.company} says “{data.address}”.</p>
        <ul className="mt-1 divide-y divide-amber-200">
          {data.places.map((p) => (
            <li key={p.place} data-testid={`address-copy-${p.place}`} className="flex flex-wrap items-center justify-between gap-x-3 gap-y-2 py-2">
              <span className="min-w-0 basis-full break-words sm:flex-1 sm:basis-0"><span className="font-semibold">{p.label}</span> {p.address ? <>says “{p.address}”.</> : "has no address."} {p.used}
                {p.can_copy ? admin ? "" : " An Org Admin can update it." : " It is in another country, so change it there with Edit."}</span>
              {admin && p.can_copy ? <Button size="sm" className="min-h-11 sm:min-h-8" loading={busy === p.place} disabled={Boolean(busy)} onClick={() => copy(p)}>Update {p.label}</Button> : null}
            </li>
          ))}
        </ul>
      </> : null}
      <p role={said && !said.ok ? "alert" : "status"} className={`font-semibold ${said?.ok ? "text-emerald-900" : "text-red-800"}`}>{said?.text}</p>
    </div>
  );
}
