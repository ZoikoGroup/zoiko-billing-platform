import { getCurrencyDecimals } from "../../utils/currency";

// Allowed ranges for a commercial plan's price and limits. Mirrors
// backend/app/modules/commercial/plan_limits.py (the server enforces the same
// bounds with a 422) — keep the two in step. Blank always stays allowed:
// pricing and limits are left empty until an approved catalogue supplies them.

export const PLAN_PRICE_MIN = 0;
export const PLAN_PRICE_MAX = 1_000_000; // per billing interval
export const PLAN_PRICE_DECIMAL_PLACES = 2;

export const PLAN_MAX_USERS_MIN = 1;
export const PLAN_MAX_USERS_MAX = 100_000;

export const PLAN_MAX_STORAGE_GB_MIN = 1;
export const PLAN_MAX_STORAGE_GB_MAX = 100_000;

// B3: decimals a price may have in `currency`: the currency's own (JPY 0, KWD 3) but never more than the stored column
// holds (2). Mirrors price_decimals_allowed in backend/app/modules/commercial/plan_limits.py. No currency: 2.
export function planPriceDecimals(currency) {
  const code = String(currency || "").trim();
  if (!code) return PLAN_PRICE_DECIMAL_PLACES;
  return Math.min(getCurrencyDecimals(code), PLAN_PRICE_DECIMAL_PLACES);
}

export function planPriceStep(currency) {
  const places = planPriceDecimals(currency);
  return places === 0 ? "1" : `0.${"0".repeat(places - 1)}1`;
}

const fmt = (n) => n.toLocaleString("en-US");

export const PLAN_LIMIT_HINTS = {
  price_amount: `${fmt(PLAN_PRICE_MIN)} to ${fmt(PLAN_PRICE_MAX)}, up to ${PLAN_PRICE_DECIMAL_PLACES} decimal places. Leave blank until an approved catalogue supplies a price.`,
  max_users: `Whole number from ${fmt(PLAN_MAX_USERS_MIN)} to ${fmt(PLAN_MAX_USERS_MAX)}. Leave blank for no limit set.`,
  max_storage_gb: `Whole number from ${fmt(PLAN_MAX_STORAGE_GB_MIN)} to ${fmt(PLAN_MAX_STORAGE_GB_MAX)} GB. Leave blank for no limit set.`,
};

const isBlank = (v) => v === "" || v === null || v === undefined || String(v).trim() === "";

export function validatePlanPrice(value, currency) {
  if (isBlank(value)) return null;
  const text = String(value).trim();
  const n = Number(text);
  if (!Number.isFinite(n) || n < PLAN_PRICE_MIN || n > PLAN_PRICE_MAX) {
    return `Price must be between ${fmt(PLAN_PRICE_MIN)} and ${fmt(PLAN_PRICE_MAX)}.`;
  }
  // Count decimals on the typed text (not the float), so 50 decimal places
  // are caught exactly. Trailing zeros don't change the value and are fine.
  const places = planPriceDecimals(currency);
  const fraction = /^\d*\.(\d+)$/.exec(text);
  const tooPrecise = /e/i.test(text)
    ? !Number.isInteger(Math.round(n * 10 ** places * 1e6) / 1e6)
    : Boolean(fraction && fraction[1].replace(/0+$/, "").length > places);
  if (tooPrecise) {
    const cur = String(currency || "").trim().toUpperCase();
    const where = cur ? ` for ${cur}` : "";
    return places === 0
      ? `Price must be a whole number${where}.`
      : `Price can have at most ${places} decimal place${places === 1 ? "" : "s"}${where}.`;
  }
  return null;
}

function validateWholeNumber(value, label, min, max) {
  if (isBlank(value)) return null;
  const n = Number(String(value).trim());
  if (!Number.isFinite(n) || !Number.isInteger(n) || n < min || n > max) {
    return `${label} must be a whole number between ${fmt(min)} and ${fmt(max)}.`;
  }
  return null;
}

// Plans saved before these limits existed may hold 0. Enforcement reads 0 as
// "nobody allowed", so it is never silently turned into "no limit": the form
// says what 0 does and asks for a real value or a blank.
const isZero = (v) => !isBlank(v) && Number(String(v).trim()) === 0;

export const validatePlanMaxUsers = (value) =>
  isZero(value)
    ? "0 users would stop every organization on this plan from adding users. Enter at least 1, or leave blank for no limit."
    : validateWholeNumber(value, "Max users", PLAN_MAX_USERS_MIN, PLAN_MAX_USERS_MAX);

export const validatePlanMaxStorageGb = (value) =>
  isZero(value)
    ? "0 GB would leave organizations on this plan no storage. Enter at least 1, or leave blank for no limit."
    : validateWholeNumber(value, "Max storage (GB)", PLAN_MAX_STORAGE_GB_MIN, PLAN_MAX_STORAGE_GB_MAX);

/** Per-field error messages ({} when everything is valid or blank). */
export function planLimitErrors(form) {
  const errors = {};
  const price = validatePlanPrice(form?.price_amount, form?.currency);
  const users = validatePlanMaxUsers(form?.max_users);
  const storage = validatePlanMaxStorageGb(form?.max_storage_gb);
  if (price) errors.price_amount = price;
  if (users) errors.max_users = users;
  if (storage) errors.max_storage_gb = storage;
  return errors;
}

/** Input attributes matching the limits, for <input type="number">. */
export const PLAN_LIMIT_INPUT_PROPS = {
  price_amount: { min: PLAN_PRICE_MIN, max: PLAN_PRICE_MAX, step: "0.01", inputMode: "decimal" },
  max_users: { min: PLAN_MAX_USERS_MIN, max: PLAN_MAX_USERS_MAX, step: 1, inputMode: "numeric" },
  max_storage_gb: { min: PLAN_MAX_STORAGE_GB_MIN, max: PLAN_MAX_STORAGE_GB_MAX, step: 1, inputMode: "numeric" },
};
