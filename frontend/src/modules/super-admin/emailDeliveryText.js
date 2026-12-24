// Plain-language wording for the Email Delivery page.
//
// The audit log stores what the mail library raised, e.g.
// "(535, b'5.7.8 Username and Password not accepted...')", and template codes
// like ZB-ONB-001. Operators need to know what went wrong and what to do, so
// each raw error is mapped to a short cause plus a next step. The raw text is
// still shown in the detail view for whoever has to debug it.

const ERROR_RULES = [
  // Our own account hit the provider's sending limit (stored as "sending limit reached: SMTP <code> <message>"). Checked
  // first: these replies often carry 550/421 or the word "quota", which must not read as a bad recipient or a full mailbox.
  {
    test: /^sending limit reached|sending limit|daily (user )?(sending )?limit|sending quota|submission ?quota|submissionquotaexceeded|exceeded its \d+-hour|\b[45]\.4\.5\b/i,
    key: "sending_limit",
    cause: "Email provider daily sending limit reached",
    fix: "Wait for the reset or use a dedicated sending account.",
  },
  {
    test: /\b535\b|\b534\b|authenticat|username and password|bad credentials/i,
    key: "smtp_auth",
    cause: "Email server rejected our login",
    fix: "The SMTP username or password is wrong, expired, or the account was locked. Update the SMTP settings, then use “Send test email” to confirm.",
  },
  {
    test: /connection refused|could not connect|errno 111|errno 113|name or service not known|getaddrinfo|nodename nor servname|network is unreachable|connection unexpectedly closed/i,
    key: "smtp_connect",
    cause: "Couldn't reach the email server",
    fix: "Check the SMTP host and port, and that the server is reachable from the platform.",
  },
  {
    test: /timed? ?out|timeout/i,
    key: "smtp_timeout",
    cause: "Email server didn't respond in time",
    fix: "Usually temporary. If it keeps happening, check the SMTP host and the provider's status page.",
  },
  {
    test: /\b(421|450|451|452)\b|try again later|rate limit|too many/i,
    key: "smtp_busy",
    cause: "Email server asked us to try again later",
    fix: "The provider is busy or rate-limiting. Sending usually recovers on its own.",
  },
  // The server's reply is stored as "<stage> refused: SMTP <code> <message>" (backend describe_smtp_error), so a 550 for our
  // SENDER address is never shown as a missing recipient.
  {
    test: /^sender refused|sender address rejected|send ?as ?denied|not authori[sz]ed to send|5\.7\.60|5\.2\.252/i,
    key: "sender_refused",
    cause: "Email server refused our sender address",
    fix: "The From address in the SMTP settings is not allowed to send through this server (send-as permission, domain or SPF). Check smtp_from_email and the mailbox's send permissions.",
  },
  {
    test: /^recipient refused|user unknown|no such user|mailbox unavailable|does not exist|recipient address rejected|recipient ?not ?found|5\.1\.1\b|5\.1\.10/i,
    key: "bad_recipient",
    cause: "Recipient address doesn't exist",
    fix: "Correct the recipient's email address on their account or organization.",
  },
  {
    test: /\b552\b|mailbox full|quota/i,
    key: "mailbox_full",
    cause: "Recipient's mailbox is full",
    fix: "Nothing to fix on our side; the recipient needs to free up space.",
  },
  {
    test: /\b554\b|spam|blocked|blacklist|blocklist|policy/i,
    key: "rejected",
    cause: "Rejected by the recipient's mail server",
    fix: "The message was treated as spam or blocked by policy. Check the sending domain's SPF/DKIM/DMARC setup.",
  },
  {
    test: /^message refused|\b(550|551|553|554)\b|\bSMTP 5\d\d\b/i,
    key: "smtp_refused",
    cause: "Email server refused the message",
    fix: "See the technical details for the server's reply code and message.",
  },
  {
    test: /template|render|jinja|missing variable|undefined/i,
    key: "template",
    cause: "The email couldn't be built",
    fix: "A template or its data has a problem. Engineering needs to look at the technical details.",
  },
];

const SUPPRESSION_RULES = [
  {
    test: /bounce/i,
    cause: "Address bounced before",
    fix: "An earlier email to this address bounced, so we stopped sending to it. Correct the address, then clear the bounce record.",
  },
  {
    test: /unsubscrib|opt.?out/i,
    cause: "Recipient unsubscribed",
    fix: "The recipient opted out of this kind of email. This is expected; don't resend.",
  },
  { test: /complain|spam/i, cause: "Recipient reported us as spam", fix: "We stop sending to people who report spam. Don't resend." },
  { test: /test|sandbox|non.?prod/i, cause: "Blocked outside production", fix: "Emails to real people are held back in test environments. This is expected." },
];

/** { key, cause, fix } for a failed or suppressed send. */
export function explainFailure(row) {
  if (row?.status === "SUPPRESSED") {
    const reason = row.suppression_reason || "";
    const rule = SUPPRESSION_RULES.find((r) => r.test.test(reason));
    if (rule) return { key: `suppressed:${rule.cause}`, cause: rule.cause, fix: rule.fix };
    return {
      key: `suppressed:${reason}`,
      cause: reason ? `Blocked: ${reason.replace(/[_-]+/g, " ")}` : "Blocked before sending",
      fix: "The platform deliberately didn't send this email. Fix the reason above before resending.",
    };
  }
  const text = row?.error_message || "";
  const rule = ERROR_RULES.find((r) => r.test.test(text));
  if (rule) return { key: rule.key, cause: rule.cause, fix: rule.fix };
  return {
    key: `other:${text.slice(0, 60)}`,
    cause: text ? "Sending failed" : "Sending failed (no error recorded)",
    fix: "See the technical details for the exact error.",
  };
}

const EVENT_LABELS = {
  "platform.smtp_test": "SMTP test email",
};

/** What the email was, in words: the template's registered name, else a tidied event name. */
export function describeEmail(row) {
  if (EVENT_LABELS[row?.event_name]) return EVENT_LABELS[row.event_name];
  if (row?.template_label && !/fallback/i.test(row.template_label)) return row.template_label;
  const event = String(row?.event_name || "").replace(/^email\./, "");
  if (!event) return "Email";
  if (/^zb-[a-z]+-\d+$/i.test(event)) return row?.template_label || "Platform email";
  const words = event.replace(/[._-]+/g, " ").trim();
  return words.charAt(0).toUpperCase() + words.slice(1);
}

/** Why a row can't be resent, in one sentence — the server note is written for engineers. */
export function explainNoResend(row) {
  if (row?.status === "SUPPRESSED") return "Blocked emails can't be resent until the reason they were blocked is fixed.";
  return "This kind of email can't be resent from here. Where it belongs to a record (an invoice, a payment), resend it from that record's page.";
}

// The API serializes naive UTC datetimes (no "Z"); read as-is the browser
// would show them shifted by the viewer's UTC offset.
export function parseServerDate(value) {
  if (!value) return null;
  const text = String(value);
  const date = new Date(/([zZ]|[+-]\d{2}:?\d{2})$/.test(text) || !text.includes("T") ? text : `${text}Z`);
  return Number.isNaN(date.getTime()) ? null : date;
}
