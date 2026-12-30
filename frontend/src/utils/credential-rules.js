// Email and new-password rules for the public auth forms (register, forgot
// password, reset, invite). Mirrors backend/app/core/credential_rules.py.
//
// BUG-17 / BUG-18: an address like s@ggmail.com or x@g.com is well formed, so
// a format check alone accepts it. These also catch misspelled providers and
// domains nobody can own.
const EMAIL_RE = /^[^\s@]+@(?:[a-z0-9](?:[a-z0-9-]*[a-z0-9])?\.)+[a-z][a-z0-9-]*[a-z0-9]$/i;

const PROVIDERS = [
  "gmail.com", "googlemail.com", "yahoo.com", "hotmail.com", "outlook.com",
  "icloud.com", "live.com", "rediffmail.com", "protonmail.com",
];
// Exact misspellings only: real providers sit one letter apart (mail.com,
// ymail.com, email.com), so near matches are not guessed.
const TYPOS = {
  "gmail.com": ["gmial.com", "gmai.com", "gmal.com", "gamil.com", "gmil.com", "gnail.com", "gmaik.com", "gmaio.com", "gimail.com", "gemail.com", "gmali.com", "gmail.co", "gmail.cm", "gmail.om"],
  "yahoo.com": ["yaho.com", "yhoo.com", "yahoo.cm", "yahoo.om", "yaoo.com", "yhaoo.com"],
  "hotmail.com": ["hotmial.com", "hotmai.com", "hotmal.com", "hotmil.com", "hotamil.com", "hotmail.cm"],
  "outlook.com": ["outlok.com", "outloo.com", "outlok.co", "outlook.cm", "oulook.com", "outllok.com"],
  "icloud.com": ["iclod.com", "icoud.com", "icloud.cm"],
};
const DOMAIN_TYPOS = new Map(Object.entries(TYPOS).flatMap(([right, wrong]) => wrong.map((w) => [w, right])));
const TLD_TYPOS = new Map(["con", "cmo", "ocm", "comm", "vom", "xom"].map((t) => [t, "com"]));
// One-letter .com/.net/.org names are reserved by IANA, except these six.
const SINGLE_LETTER_DOMAINS = new Set(["i.net", "q.com", "q.net", "x.com", "x.org", "z.com"]);

// ggmail / gmaill -> gmail: runs of one letter become a single letter.
const collapse = (s) => s.replace(/(.)\1+/g, "$1");

function suggestDomain(domain) {
  if (PROVIDERS.includes(domain)) return null;
  if (DOMAIN_TYPOS.has(domain)) return DOMAIN_TYPOS.get(domain);
  const dot = domain.lastIndexOf(".");
  const fixedTld = TLD_TYPOS.get(domain.slice(dot + 1));
  if (fixedTld) {
    const fixed = `${domain.slice(0, dot)}.${fixedTld}`;
    return suggestDomain(fixed) || fixed;
  }
  return PROVIDERS.find((p) => collapse(p) === collapse(domain)) || null;
}

/** null when fine, else { message, suggestion? } with the corrected address. */
export function checkEmail(value) {
  const email = String(value ?? "").trim();
  if (!email) return { message: "Enter your email address." };
  if (!EMAIL_RE.test(email) || email.includes("..")) {
    return { message: "Enter a valid email address, like name@company.com." };
  }
  const at = email.lastIndexOf("@");
  const domain = email.slice(at + 1).toLowerCase();
  const suggested = suggestDomain(domain);
  if (suggested) {
    return { message: "This email address looks misspelled.", suggestion: `${email.slice(0, at)}@${suggested}` };
  }
  if (/^[a-z0-9]\.(com|net|org)$/.test(domain) && !SINGLE_LETTER_DOMAINS.has(domain)) {
    return { message: `${domain} is not a valid email domain. Check the address and try again.` };
  }
  return null;
}

export const PASSWORD_RULES = [
  { test: (p) => p.length >= 8, label: "At least 8 characters" },
  { test: (p) => /[A-Z]/.test(p), label: "One uppercase letter" },
  { test: (p) => /[a-z]/.test(p), label: "One lowercase letter" },
  { test: (p) => /[0-9]/.test(p), label: "One number" },
  { test: (p) => !/\s/.test(p), label: "No spaces" },
];

/** The first reason a new password is refused, or null. */
export function passwordProblem(password) {
  if (/\s/.test(password)) return "Password can't contain spaces.";
  const missing = PASSWORD_RULES.find((r) => !r.test(password));
  return missing ? `Password needs ${missing.label.charAt(0).toLowerCase()}${missing.label.slice(1)}.` : null;
}

const COMMON = /password|passw0rd|qwerty|letmein|welcome|admin|12345|abc123|iloveyou/i;

/** { score: 0-4, label }. Guidance only; passwordProblem decides what is accepted. */
export function passwordStrength(password) {
  if (!password) return { score: 0, label: "" };
  if (passwordProblem(password) || COMMON.test(password) || new Set(password).size < 5) return { score: 1, label: "Weak" };
  const extra = (password.length >= 12 ? 1 : 0) + (/[^A-Za-z0-9]/.test(password) ? 1 : 0);
  return [{ score: 2, label: "Fair" }, { score: 3, label: "Good" }, { score: 4, label: "Strong" }][extra];
}

// Item 284: letters added, dropped, changed or swapped between two domains ("gorup" for "group" is one swap).
function editDistance(a, b) {
  const d = Array.from({ length: a.length + 1 }, (_, i) => [i, ...Array(b.length).fill(0)]);
  for (let j = 1; j <= b.length; j += 1) d[0][j] = j;
  for (let i = 1; i <= a.length; i += 1) {
    for (let j = 1; j <= b.length; j += 1) {
      d[i][j] = Math.min(d[i - 1][j] + 1, d[i][j - 1] + 1, d[i - 1][j - 1] + (a[i - 1] === b[j - 1] ? 0 : 1));
      if (i > 1 && j > 1 && a[i - 1] === b[j - 2] && a[i - 2] === b[j - 1]) d[i][j] = Math.min(d[i][j], d[i - 2][j - 2] + 1);
    }
  }
  return d[a.length][b.length];
}

/** The organization's own domain an email was probably meant for, or null. A hint only: the person may still use the address. */
export function lookAlikeDomain(email, ownDomains) {
  const domain = String(email ?? "").trim().toLowerCase().split("@")[1] || "";
  const own = (ownDomains || []).map((d) => d.toLowerCase());
  if (!domain.includes(".") || own.includes(domain)) return null;
  const name = (d) => d.slice(0, d.indexOf("."));
  return own.find((d) => {
    if (domain.endsWith(`.${d}`) || d.endsWith(`.${domain}`)) return false;                     // mail.acme.com is Acme's own
    if (name(d) === name(domain)) return true;                                                  // acme.co for acme.com
    return editDistance(domain, d) <= (name(d).length >= 7 ? 2 : name(d).length >= 4 ? 1 : 0);  // short names are close by chance
  }) || null;
}
