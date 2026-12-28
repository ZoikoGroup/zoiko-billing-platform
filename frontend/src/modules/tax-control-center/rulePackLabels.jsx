import { useState } from "react";

import { MUTED, countryOfJurisdiction, dateInWords, humanize } from "./shared";

/* Rule-pack panel readability (24 Dec 2026, item 22): required facts in words with the code small after, the
 * in-force range in words, and long market lists collapsed ("27 EU markets") with a Show all toggle. */

/** The routing facts every native pack needs (engines.ROUTING_FACTS), in plain words. Unknown codes are humanized. */
export const FACT_LABELS = {
  TAX_DATE_MISSING: "Tax date is missing",
  CURRENCY_MISSING: "Currency is missing",
  SELLER_ENTITY_MISSING: "Seller entity is missing",
  SELLER_ENTITY_INACTIVE: "Seller entity is inactive",
  NO_LINES: "Invoice has no lines",
  LINE_PRODUCT_MISSING: "A line has no product",
  PRODUCT_CLASSIFICATION_MISSING: "Product has no tax classification",
  CUSTOMER_MISSING: "Customer is missing",
  BUYER_COUNTRY_MISSING: "Buyer country is missing",
  JURISDICTION_NOT_IN_REGISTRY: "Jurisdiction is not in the registry",
  PRICING_MODE_MIXED: "Lines mix tax-inclusive and tax-exclusive prices",
  BUYER_STREET_ADDRESS_MISSING: "Buyer street address is missing",
  ADDRESS_NOT_RESOLVED: "Address could not be resolved",
  ADDRESS_AMBIGUOUS: "Address is ambiguous",
  ADDRESS_RESOLUTION_STALE: "Address check is out of date",
  SHIPPING_ADDRESS_MISSING: "Shipping address is missing",
};

export const factLabel = (code) => FACT_LABELS[code] || humanize(code);

/** "15 required facts" with Show all; then "Address is ambiguous  ADDRESS_AMBIGUOUS", one per line (item 32). */
export function RequiredFacts({ facts }) {
  const [all, setAll] = useState(false);
  if (!facts?.length) return <span className={MUTED}>None declared</span>;
  return (
    <span className="block">
      {facts.length} required fact{facts.length === 1 ? "" : "s"}
      <button type="button" onClick={() => setAll((v) => !v)} aria-expanded={all}
        aria-label={all ? "Show fewer required facts" : "Show all required facts"}
        className="ml-2 text-xs font-semibold text-brand-700 underline dark:text-brand-300">
        {all ? "Show less" : "Show all"}
      </button>
      {all && (
        <ul className="mt-1 space-y-0.5">
          {facts.map((f) => (
            <li key={f}>{factLabel(f)} <code className={`text-[11px] ${MUTED}`}>{f}</code></li>
          ))}
        </ul>
      )}
    </span>
  );
}

/** "2011-01-04" → "4 Jan 2011". */
const shortDate = (v) => dateInWords(v)?.replace(/ ([A-Z][a-z]{2})[a-z]* /, " $1 ") || v;
/** "Always · open-ended", "From 4 Jan 2011 · open-ended", "From 1 Jan 2026 · until 1 Jan 2027 (not included)". */
export const inForceText = (p) =>
  `${p.valid_from ? `From ${shortDate(p.valid_from)}` : p.valid_to ? "From the beginning" : "Always"} · ${p.valid_to ? `until ${shortDate(p.valid_to)} (not included)` : "open-ended"}`;

/** The 27 EU member states (ISO codes; Greece is "GR" in ISO, "EL" in EU usage: both accepted). */
export const EU27 = new Set(["AT", "BE", "BG", "HR", "CY", "CZ", "DK", "EE", "FI", "FR", "DE", "GR", "EL", "HU", "IE", "IT",
  "LV", "LT", "LU", "MT", "NL", "PL", "PT", "RO", "SK", "SI", "ES", "SE"]);

/** The countries a pack covers. */
export const countriesOf = (markets) => [...new Set((markets || []).map((m) => countryOfJurisdiction(m.jurisdiction_code)).filter(Boolean))];
/** The one country (or "EU") a pack belongs to; null when it covers several others. */
export function packCountry(markets) {
  const all = countriesOf(markets);
  if (all.length === 1) return all[0];
  return all.length > 1 && all.every((c) => EU27.has(c)) ? "EU" : null;
}

const marketText = (m) => `${m.jurisdiction_code} ${m.tax_type}`;
const COLLAPSE_AFTER = 6;

/** "27 EU markets" when the list is exactly the EU member states, "12 markets" when long, else the list itself. */
export function marketsSummary(markets) {
  const list = markets || [];
  if (list.length <= COLLAPSE_AFTER) return list.map(marketText).join(", ");
  const countries = new Set(list.map((m) => String(m.jurisdiction_code || "").slice(0, 2).toUpperCase()));
  const allEu = [...countries].every((c) => EU27.has(c));
  return allEu && countries.size >= 27 ? `${countries.size} EU markets` : `${list.length} markets`;
}

/** The summary, with Show all / Show less when the list is long. */
export function MarketList({ markets }) {
  const [all, setAll] = useState(false);
  const list = markets || [];
  if (!list.length) return <span className={MUTED}>None</span>;
  const long = list.length > COLLAPSE_AFTER;
  return (
    <span>
      {long && !all ? marketsSummary(list) : list.map(marketText).join(", ")}
      {long && (
        <button type="button" onClick={() => setAll((v) => !v)} aria-expanded={all}
          className="ml-2 text-xs font-semibold text-brand-700 underline dark:text-brand-300">
          {all ? "Show less" : "Show all"}
        </button>
      )}
    </span>
  );
}
