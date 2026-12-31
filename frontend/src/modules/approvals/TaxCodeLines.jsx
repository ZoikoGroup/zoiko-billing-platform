import { useEffect, useRef } from "react";

const BOX = "h-5 w-5 accent-blue-700 focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-600";
const TARGET = "flex min-h-11 min-w-11 cursor-pointer items-center justify-center";

/** Item 389: the products of one tax code request, to tick the ones this decision is for. A Shift+click ticks every row in between.
 *  Nothing is ticked at first, and the server checks each product again. */
export default function TaxCodeLines({ lines, chosen, onChange, readOnly }) {
  const all = useRef(null), last = useRef(null);
  const everyOne = chosen.length === lines.length;
  useEffect(() => { if (all.current) all.current.indeterminate = chosen.length > 0 && !everyOne; }, [chosen, everyOne]);
  const tick = (index, on, range) => {
    const from = range && last.current !== null ? last.current : index;
    const span = lines.slice(Math.min(from, index), Math.max(from, index) + 1).map((l) => l.id);
    last.current = index;
    onChange(lines.map((l) => l.id).filter((id) => (span.includes(id) ? on : chosen.includes(id))));
  };
  return (
    <table className="w-full text-left text-sm" data-testid="tax-code-lines">
      <caption className="sr-only">The products of this request</caption>
      <thead><tr className="text-xs text-slate-600">
        {!readOnly && <th scope="col" className="w-11"><label className={TARGET}><input ref={all} type="checkbox" className={BOX} checked={everyOne} aria-label="Select all products"
          onChange={(e) => { last.current = null; onChange(e.target.checked ? lines.map((l) => l.id) : []); }} /></label></th>}
        <th scope="col" className="py-2 pr-3 font-semibold">Product</th><th scope="col" className="py-2 pr-3 font-semibold">Now</th><th scope="col" className="py-2 font-semibold">Proposed</th>
      </tr></thead>
      <tbody>
        {lines.map((l, i) => (
          <tr key={l.id} className="border-t border-slate-100">
            {!readOnly && <td><label className={TARGET}><input type="checkbox" className={BOX} checked={chosen.includes(l.id)} aria-label={`Select ${l.product}`}
              onChange={(e) => tick(i, e.target.checked, Boolean(e.nativeEvent.shiftKey))} /></label></td>}
            <th scope="row" className="py-2 pr-3 font-medium text-slate-900 wrap-anywhere">{l.product}{l.sku ? <span className="block text-xs font-normal text-slate-600">{l.sku}</span> : null}
              {l.warning ? <span className="mt-1 block rounded bg-amber-50 p-1.5 text-xs font-medium text-amber-900">{l.warning}</span> : null}</th>
            <td className="py-2 pr-3 text-slate-600">{l.old || "None"}</td>
            <td className="py-2 font-medium text-slate-900">{l.new}{l.hsn_sac ? <span className="block text-xs font-normal text-slate-600">SAC {l.hsn_sac}</span> : null}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}
