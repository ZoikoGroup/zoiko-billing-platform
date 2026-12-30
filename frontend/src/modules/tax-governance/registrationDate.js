/* Item 324: the start of a registration is the date on the certificate, and is easily mistaken for the day the number was looked up. */

const CERTIFICATE = { GB: "VAT certificate", AU: "GST registration notice" };
const countryOf = (country) => String(country || "").toUpperCase();

export const effectiveDateLabel = (country) => `Effective date of registration (from the ${CERTIFICATE[countryOf(country)] || "registration certificate"})`;
export const EFFECTIVE_DATE_HINT = "The day the registration started, as printed there. Not the day you looked the number up.";
export const CHECK_DAY_WARNING = "This looks like the date you checked the number, not the registration date";

const today = () => new Date().toISOString().slice(0, 10);
const checkedOn = (r) => [r?.number_check?.checked_on, r?.number_check_beside?.checked_on, r?.pending_changes?.verification_response?.checked_on];

/** True when `date` is the day of a recorded number check, or today: a new number is usually looked up the day it is typed. */
export function looksLikeCheckDay(date, registrations = [], now = today()) {
  return Boolean(date) && (date === now || registrations.flatMap(checkedOn).includes(date));
}
