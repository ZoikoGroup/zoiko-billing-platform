import { useEffect, useId, useState } from "react";

import { Button } from "./billing-ui";
import { invalidateGlobalBillingConfig } from "../service/billingConfigCache";
import { chooseCompanyDetails, getCompanyDetails } from "../service/companyDetailsService";
import { invalidateOrganizationDetailsCache } from "../service/orgAdminService";

/* Item 382: My Organization, Billing Settings and the company record are saved together. Where they already differ, this box shows each
 * value and where it is, and an Org Admin chooses once. Nothing is chosen in advance and nothing is overwritten without that click.
 * With `entityId` it also says whether that company shares its details with the other two places. */

const list = (names) => (names.length < 2 ? names.join("") : `${names.slice(0, -1).join(", ")} and ${names[names.length - 1]}`);
export const OwnDetails = () => (
  <p data-testid="own-details" className="mb-2 mt-1 text-xs text-slate-600 dark:text-slate-300">This company&apos;s own details. They are not shared with My Organization or Billing Settings.</p>
);

export default function CompanyDetails({ admin, entityId, reload = 0, onDone }) {
  const id = useId();
  const [data, setData] = useState(null);
  const [picked, setPicked] = useState({});
  const [busy, setBusy] = useState(false);
  const [said, setSaid] = useState(null);
  const [again, setAgain] = useState(0);
  useEffect(() => {
    let on = true;
    Promise.resolve().then(() => getCompanyDetails()).then((r) => { if (on) { setData(r); setPicked({}); } }).catch(() => { if (on) setData(null); });
    return () => { on = false; };
  }, [reload, again]);
  if (!Array.isArray(data?.fields)) return null;
  if (entityId !== undefined && data.shared_company_id !== entityId) return <OwnDetails />;

  const count = Object.keys(picked).length;
  const save = async () => {
    setBusy(true); setSaid(null);
    try {
      const after = await chooseCompanyDetails({ version: data.version, choices: picked });
      invalidateGlobalBillingConfig();
      invalidateOrganizationDetailsCache();
      setData(after); setPicked({});
      setSaid({ ok: true, text: after.fields.length ? "Saved in every place. The details below still differ." : "Saved. Your company details are now the same everywhere." });
      onDone?.();
    } catch (e) {
      setSaid({ ok: false, text: e?.message || "The details could not be saved. Try again." });
      if (e?.status === 409) setAgain((n) => n + 1);                         // someone changed them: show what is there now
    } finally { setBusy(false); }
  };
  const message = <p role={said && !said.ok ? "alert" : "status"} className={`font-semibold empty:hidden ${said?.ok ? "text-emerald-800" : "text-red-800"}`}>{said?.text}</p>;
  if (!data.fields.length) {
    if (said) return <div data-testid="company-details" className="my-2 rounded-lg bg-emerald-50 px-3 py-2 text-sm">{message}</div>;
    return entityId === undefined ? null
      : <p data-testid="shared-details" className="mb-2 mt-1 text-xs text-slate-600 dark:text-slate-300">Shared with My Organization and Billing Settings. A change in one place updates all three.</p>;
  }
  return (
    <section data-testid="company-details" aria-labelledby={`${id}-t`} className="my-2 rounded-lg bg-amber-50 px-3 py-3 text-sm text-amber-900">
      <h3 id={`${id}-t`} className="font-semibold">Your company details differ</h3>
      <p>{admin ? "Choose the right value once. It is saved in every place, for new documents only. Issued invoices stay as they are." : "An Organization Admin can choose the right value."}</p>
      <div className="mt-2 divide-y divide-amber-200">
        {data.fields.map((f) => (
          <fieldset key={f.key} data-testid={`differs-${f.key}`} disabled={busy} className="min-w-0 py-2">
            <legend className="float-left mb-1 w-full font-semibold">{f.label}</legend>
            <div className="clear-both space-y-1">
              {f.options.map((o) => {
                const text = <span className="min-w-0 break-words"><span className="font-medium">{o.text}</span> <span className="block text-xs sm:inline">in {list(o.places)}</span></span>;
                return admin ? (
                  <label key={o.option} className={`flex min-h-11 items-center gap-2 rounded-md px-1 sm:min-h-8 ${o.can_choose ? "cursor-pointer" : ""}`}>
                    <input type="radio" name={`${id}-${f.key}`} className="h-4 w-4 shrink-0 accent-amber-700" disabled={!o.can_choose} checked={picked[f.key] === o.option}
                      onChange={() => { setSaid(null); setPicked((p) => ({ ...p, [f.key]: o.option })); }} />{text}
                  </label>
                ) : <p key={o.option}>{text}</p>;
              })}
            </div>
            {f.empty?.length ? <p className="text-xs">{list(f.empty)} {f.empty.length > 1 ? "have" : "has"} none.</p> : null}
            {f.note ? <p className="text-xs">{f.note}</p> : null}
          </fieldset>
        ))}
      </div>
      {message}
      {admin ? <Button size="sm" className="mt-2 min-h-11 sm:min-h-8" loading={busy} disabled={!count || busy} onClick={save}>{count > 1 ? `Save ${count} choices everywhere` : "Save my choice everywhere"}</Button> : null}
    </section>
  );
}
