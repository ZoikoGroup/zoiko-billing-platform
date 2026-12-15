// Validation for name-like text fields (company, display, legal and person
// names). BUG-14: these accepted emoji ("Aster Technologies Private Limited"
// followed by a smiley) with no message.
//
// The backend applies the same rule (backend/app/modules/billing/utils/
// validators.py: contains_emoji), so the API and import also reject them.
//
// Only emoji count. Letters of every script (Hindi, Chinese, accented Latin...),
// digits, spaces and business punctuation (& . , - ' ( ) /) are fine. The text
// marks (c) (R) TM are Extended_Pictographic in Unicode but appear in real
// company names, so they pass unless written in emoji style (followed by
// U+FE0F). A zero-width joiner is only part of an emoji when it joins
// pictographs (already caught), and Indic scripts use it on its own, so it is
// not rejected by itself.
const EMOJI_RE = /(?![\u00A9\u00AE\u2122])\p{Extended_Pictographic}|\p{Regional_Indicator}|\p{Emoji_Modifier}|\uFE0F|\u20E3/u;

/** True when the text contains an emoji (pictograph, flag, skin tone, keycap). */
export function containsEmoji(value) {
  if (value == null || value === "") return false;
  return EMOJI_RE.test(String(value));
}

/**
 * The inline error for a name-like field, or "" when the value is fine.
 * `label` is the field's name as shown to the user, e.g. "Company name".
 */
export function nameFieldError(label, value) {
  return containsEmoji(value) ? `${label} can't contain emojis` : "";
}
