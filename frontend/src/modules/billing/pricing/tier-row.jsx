import { unitRateInputProps, amountInputProps, unitRateDecimalsError, amountDecimalsError } from "../../../utils/currency";

// The row for typing one pricing tier, shared by both pricing plan pages. It
// applies the server's rules (PlanTierCreate) while the user types, so a
// negative price can never be added.

export const BLANK_TIER_ROW = { from: "", to: "", price: "", flat_fee: "" };

const MAX_AMOUNT = 999999999999;
const blank = (v) => v === "" || v === null || v === undefined;
const isWhole = (v) => /^\d+$/.test(String(v).trim());

function moneyError(value, label) {
  const n = Number(value);
  if (!Number.isFinite(n) || n < 0) return `${label} must be 0 or more.`;
  if (n > MAX_AMOUNT) return `${label} is too large.`;
  return null;
}

// Problems with the filled-in fields, by field. Blank fields are not errors
// here; tierReady() decides whether enough is filled in to add the tier.
// existing: tiers already in the plan, as { from, to } (blank `to` = no limit).
export function tierErrors(tier, currency, existing = []) {
  const errors = {};
  if (!blank(tier.from) && (!isWhole(tier.from) || Number(tier.from) < 1)) {
    errors.from = "From must be a whole number of 1 or more.";
  }
  if (!blank(tier.to)) {
    if (!isWhole(tier.to)) errors.to = "To must be a whole number, or blank for no upper limit.";
    else if (!blank(tier.from) && !errors.from && Number(tier.to) <= Number(tier.from)) errors.to = "To must be greater than From.";
  }
  if (!blank(tier.price)) {
    const problem = moneyError(tier.price, "Tier price") || unitRateDecimalsError(tier.price, "Tier price");
    if (problem) errors.price = problem;
  }
  if (!blank(tier.flat_fee)) {
    const problem = moneyError(tier.flat_fee, "Tier flat fee") || amountDecimalsError(tier.flat_fee, currency, "Tier flat fee");
    if (problem) errors.flat_fee = problem;
  }
  if (!blank(tier.from) && !errors.from && !errors.to) {
    const from = Number(tier.from);
    const to = blank(tier.to) ? Infinity : Number(tier.to);
    const clash = existing.find((t) => from <= (blank(t.to) ? Infinity : Number(t.to)) && Number(t.from) <= to);
    if (clash) errors.from = `This range overlaps the tier ${clash.from} → ${blank(clash.to) ? "∞" : clash.to}.`;
  }
  return errors;
}

export const tierStarted = (tier) => Object.values(tier).some((v) => !blank(v));

export const tierReady = (tier, errors) => !blank(tier.from) && !blank(tier.price) && Object.keys(errors).length === 0;

const FIELDS = [
  ["from", "From", "Tier from quantity"],
  ["to", "To", "Tier to quantity"],
  ["price", "Price", "Tier price"],
  ["flat_fee", "Flat fee", "Tier flat fee"],
];

export default function TierRow({ value, onChange, onAdd, currency, existing = [], busy = false }) {
  const errors = tierErrors(value, currency, existing);
  const inputProps = {
    from: { min: "1", step: "1" },
    to: { min: "1", step: "1" },
    price: unitRateInputProps(),
    flat_fee: amountInputProps(currency),
  };
  return (
    <div className="mb-3 grid grid-cols-2 items-start gap-2 sm:grid-cols-[1fr_1fr_1fr_1fr_auto]">
      {FIELDS.map(([key, placeholder, label]) => (
        <div key={key} className="min-w-0">
          <input type="number" {...inputProps[key]} placeholder={placeholder} aria-label={label} value={value[key]}
            onChange={(e) => onChange({ ...value, [key]: e.target.value })}
            aria-invalid={Boolean(errors[key])} aria-describedby={errors[key] ? `tier-row-${key}-error` : undefined}
            className={`w-full px-3 py-2 border rounded-lg text-sm focus:outline-none focus:ring-2 ${errors[key]
              ? "border-red-400 focus:ring-red-200" : "border-slate-300 focus:ring-brand/30"}`} />
          {errors[key] && <p id={`tier-row-${key}-error`} role="alert" className="mt-1 text-xs text-red-600">{errors[key]}</p>}
        </div>
      ))}
      <button type="button" onClick={onAdd} disabled={busy || !tierReady(value, errors)}
        className="col-span-2 px-4 py-2 bg-brand-600 text-white rounded-lg text-sm font-medium hover:bg-brand-700 disabled:opacity-50 max-sm:min-h-11 sm:col-span-1">
        {busy ? "..." : "Add"}
      </button>
    </div>
  );
}
