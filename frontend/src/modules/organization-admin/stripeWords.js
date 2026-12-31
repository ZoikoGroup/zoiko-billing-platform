/* Item 354: what Stripe tells us, in plain words. Its codes are never shown; a code we don't know becomes a general sentence, because
 * Stripe's own form always says exactly what it needs. */

const PEOPLE = "(?:individual|representative|owners|directors|executives|person_[^.]+)";
const NEEDS = [
  [/^external_account/, "The bank account your money is paid into"],
  [/^tos_acceptance/, "Your agreement to Stripe's terms"],
  [/^business_profile\.(url|product_description)/, "Your website, or a short description of what you sell"],
  [/^business_profile\.mcc/, "The kind of business you run"],
  [/^business_profile\.support/, "A phone number or email your customers can use"],
  [/^business_type/, "Whether you are a company or a person"],
  [/^company\.(name|name_\w+)/, "Your company's legal name"],
  [/^company\.(tax_id|vat_id|registration_number)/, "Your company's tax or registration number"],
  [/^company\.address/, "Your company's address"],
  [/^company\.phone/, "Your company's phone number"],
  [/^company\.verification/, "A document that proves your company exists"],
  [/^company\.(directors|owners|executives)_provided/, "Who owns and runs your company"],
  [new RegExp(`^${PEOPLE}\\.verification`), "A photo of an identity document"],
  [new RegExp(`^${PEOPLE}\\.(id_number|ssn_last_4)`), "The identity number of the person responsible"],
  [new RegExp(`^${PEOPLE}\\.dob`), "The date of birth of the person responsible"],
  [new RegExp(`^${PEOPLE}\\.address`), "The home address of the person responsible"],
  [new RegExp(`^${PEOPLE}\\.(email|phone)`), "The email or phone number of the person responsible"],
  [new RegExp(`^${PEOPLE}\\.`), "The name and role of the person responsible"],
];
const OTHER = "Another detail. Stripe's form shows you which one.";

/** Stripe's list of codes as sentences, each once. */
export function needsInWords(codes = []) {
  const words = (codes || []).map((c) => (NEEDS.find(([pattern]) => pattern.test(String(c))) || [null, OTHER])[1]);
  return [...new Set(words)];
}

const CHECKING = { title: "Stripe is checking your details", tone: "blue", chip: "Being checked", help: "Stripe is checking your company details. This usually takes 1–2 business days. Nothing to do now." };
const STATES = {
  NOT_CONNECTED: { title: "Not connected", tone: "neutral", chip: "Not connected", help: "Connect a Stripe account if customers should be able to pay by card. It is optional: bank transfers work without it." },
  ONBOARDING_INCOMPLETE: { title: "Not finished yet", tone: "amber", chip: "Finish the setup", help: "Stripe still needs a few details from you. Continue on Stripe's form to finish." },
  ACTION_REQUIRED: { title: "Stripe needs something from you", tone: "amber", chip: "Action needed", help: "Send the details below on Stripe's form, so card payments keep working." },
  RESTRICTED: { title: "Card payments are stopped", tone: "red", chip: "Stopped", help: "Stripe has stopped card payments on this account. Send the details below on Stripe's form." },
  COMPLETE: { title: "Connected", tone: "green", chip: "Ready", help: "Customers can pay by card, and Stripe pays the money into your bank account." },
  DISCONNECTED: { title: "Disconnected", tone: "neutral", chip: "Disconnected", help: "This Stripe account was disconnected. Connect again whenever you like." },
};
const REASONS = [
  [/pending_verification/, CHECKING.help],
  [/past_due/, "A detail Stripe asked for is late. Send it on Stripe's form and card payments start again."],
  [/^under_review|^listed/, "Stripe is reviewing your account. This can take a few days. Nothing to do now; Stripe emails you if it needs something."],
  [/^action_required/, "Stripe needs one more step from you. Continue on Stripe's form."],
  [/^rejected/, "Stripe has closed this account and will not take card payments for it. Contact Stripe support, or connect another Stripe account."],
  [/platform_paused/, "Card payments are paused for this account. Contact Zoiko support."],
];

/** What the page says about an account: { title, tone, chip, help }. */
export function stateInWords(status) {
  const reason = String(status?.disabled_reason || "");
  const owed = (status?.missing?.length || 0) + (status?.past_due?.length || 0);
  const live = !["NOT_CONNECTED", "DISCONNECTED", "COMPLETE"].includes(status?.state);
  if (live && !owed && (/pending_verification/.test(reason) || (!reason && status?.pending_verification?.length))) return CHECKING;
  const words = STATES[status?.state] || STATES.NOT_CONNECTED;
  if (!live || !reason) return words;
  const known = REASONS.find(([pattern]) => pattern.test(reason));
  return { ...words, help: known ? known[1] : "Stripe has limited this account. Open your Stripe Dashboard to see why." };
}
