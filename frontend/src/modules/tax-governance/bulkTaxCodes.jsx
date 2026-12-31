import { useEffect, useRef, useState } from "react";

import { Button, Select } from "../../components/billing-ui";

export const SEND_MAX = 200;                          // the server takes at most this many products in one request
const products = (n) => `${n} ${n === 1 ? "product" : "products"}`;
const named = (list) => {
  const first = list.slice(0, 3).map((i) => i.name);
  if (list.length > 3) return `${first.join(", ")} and ${list.length - 3} more`;
  return first.length < 2 ? first.join("") : `${first.slice(0, -1).join(", ")} and ${first[first.length - 1]}`;
};

/** The ticked products of step 5 (item 388). `rows` are the ones that can be ticked, in the order of the table. A Shift+click ticks
 *  every row in between; Space works as on any checkbox. */
export function useTicks(rows) {
  const [ids, setIds] = useState(() => new Set());
  const last = useRef(null);
  const ticked = rows.filter((r) => ids.has(r.product_id));
  const tick = (row, on, range) => {
    const from = range && last.current !== null ? rows.findIndex((r) => r.product_id === last.current) : -1;
    const to = rows.indexOf(row);
    const span = from >= 0 ? rows.slice(Math.min(from, to), Math.max(from, to) + 1) : [row];
    last.current = row.product_id;
    setIds((s) => { const next = new Set(s); span.forEach((r) => (on ? next.add(r.product_id) : next.delete(r.product_id))); return next; });
  };
  const tickAll = (on) => { last.current = null; setIds(new Set(on ? rows.map((r) => r.product_id) : [])); };
  return { ticked, isTicked: (row) => ids.has(row.product_id), tick, tickAll };
}

const BOX = "h-5 w-5 accent-blue-700 focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-600";
export function TickBox({ checked, some = false, label, onChange }) {
  const ref = useRef(null);
  useEffect(() => { if (ref.current) ref.current.indeterminate = some && !checked; }, [some, checked]);
  return (
    <label className="-my-1 flex min-h-11 min-w-11 cursor-pointer items-center justify-center">
      <input ref={ref} type="checkbox" className={BOX} checked={checked} aria-label={label}
        onChange={(e) => onChange(e.target.checked, Boolean(e.nativeEvent.shiftKey))} />
    </label>
  );
}

/** One code for many products: the ticked ones, or every one that has none yet. A code somebody chose by hand is only replaced after a
 *  second, separate click. Nothing is sent from here. */
export function BulkCodeBar({ rows, ticked, codes, chosen, onSet, onClear }) {
  const [picked, setPicked] = useState("");
  const [said, setSaid] = useState(null);             // what the last click did: { text, code, others }
  const [asking, setAsking] = useState(false);
  // The suggestion is already in the box only when it is the same for every product and they share one currency.
  const same = rows.length > 0 && rows.every((r) => r.suggested_code && r.suggested_code.tax_code_id === rows[0].suggested_code?.tax_code_id && r.currency === rows[0].currency);
  const code = picked || (same ? String(rows[0].suggested_code.tax_code_id) : "");
  const word = codes.find((c) => String(c.tax_code_id) === code)?.code || "The tax code";
  const some = ticked.length > 0;
  const apply = () => {
    setAsking(false);
    if (some) {
      onSet(ticked, code);
      setSaid({ text: `${word} is set for ${products(ticked.length)}.` });
      onClear();
      return;
    }
    const empty = rows.filter((r) => !chosen(r));
    const others = rows.filter((r) => chosen(r) && chosen(r) !== code);
    onSet(empty, code);
    setSaid({ text: `${word} is set for ${products(empty.length)}.${others.length ? ` ${products(others.length)} kept the code chosen before: ${named(others)}.` : ""}`, code, others });
  };
  const replace = () => {
    onSet(said.others, said.code);
    setAsking(false);
    setSaid({ text: `${codes.find((c) => String(c.tax_code_id) === said.code)?.code || "The tax code"} is set for all ${products(rows.length)}.` });
  };
  return (
    <div className="space-y-2 rounded-lg border border-slate-200 bg-slate-50 p-3" data-testid="bulk-code-bar">
      <p className="text-sm font-medium text-slate-900" role="status">{some ? `${ticked.length} of ${rows.length} selected` : "One tax code for many products"}</p>
      <div className="flex flex-col gap-2 sm:flex-row sm:items-center">
        <div className="min-w-0 sm:w-80"><Select aria-label={some ? "Tax code for the selected products" : "Tax code for all products"} placeholder="Choose a tax code" value={code}
          onChange={(v) => { setPicked(v); setSaid(null); setAsking(false); }} options={codes.map((c) => ({ value: c.tax_code_id, label: `${c.code}: ${c.name}` }))} /></div>
        <Button size="sm" variant="secondary" disabled={!code} onClick={apply}>{some ? `Apply to ${ticked.length} selected` : `Apply to all ${rows.length}`}</Button>
        {some ? <Button size="sm" variant="ghost" onClick={onClear}>Clear selection</Button> : null}
      </div>
      {said && !some ? (
        <div className="space-y-2 text-sm text-slate-700" role="status">
          <p>{said.text}</p>
          {said.others?.length && !asking ? <Button size="sm" variant="secondary" onClick={() => setAsking(true)}>Replace all</Button> : null}
          {asking ? (
            <div className="space-y-2 rounded-lg bg-amber-50 p-3 text-amber-900">
              <p className="font-medium">Replace the code of {named(said.others)} too?</p>
              <div className="flex flex-wrap gap-2">
                <Button size="sm" variant="secondary" onClick={replace}>Yes, replace {said.others.length}</Button>
                <Button size="sm" variant="ghost" onClick={() => setAsking(false)}>Keep {said.others.length === 1 ? "it" : "them"}</Button>
              </div>
            </div>
          ) : null}
        </div>
      ) : null}
    </div>
  );
}

/** Why the request can't be sent yet, by name; null when it can. */
export function whyNotSend(toSend, isReady, needsSac, ticked) {
  const need = needsSac ? "a tax code and SAC" : "a tax code";
  if (!toSend.length) return needsSac ? "Choose a tax code and type the SAC for at least one product first." : "Choose a tax code for at least one product first.";
  if (toSend.length > SEND_MAX) return `One request holds at most ${SEND_MAX} products. Tick up to ${SEND_MAX} and send the rest after.`;
  const lacking = toSend.filter((i) => !isReady(i));
  if (!lacking.length) return null;
  return `${products(lacking.length)} still ${lacking.length === 1 ? "needs" : "need"} ${need}: ${named(lacking)}.${!ticked && toSend.length > 1 ? " Or tick only the products you want to send." : ""}`;
}
