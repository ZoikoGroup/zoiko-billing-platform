// Plain-language wording for the go-live checklist (ZB-COM-BILL-001 §26).
//
// The API returns each criterion verbatim from the standard plus engineering
// evidence, which is accurate but hard to scan. These labels give every item a
// short title and a one-line "why it matters" for operators; the official
// wording and the evidence are still shown underneath, unchanged.

export const RELEASE_AREAS = [
  { prefix: "GO", label: "Final sign-off" },
  { prefix: "COM", label: "Plans & pricing" },
  { prefix: "FIN", label: "Invoices & finance" },
  { prefix: "PAY", label: "Payments" },
  { prefix: "REC", label: "Reconciliation" },
  { prefix: "TAX", label: "Tax" },
  { prefix: "SEC", label: "Security" },
  { prefix: "INT", label: "Integrations" },
  { prefix: "COMMS", label: "Customer emails" },
  { prefix: "QA", label: "Testing" },
  { prefix: "OPS", label: "Operations" },
  { prefix: "LEGAL", label: "Legal" },
];

export const OTHER_AREA = { prefix: "OTHER", label: "Other requirements" };

export function areaFor(id) {
  const prefix = String(id || "").split("-")[0];
  return RELEASE_AREAS.find((a) => a.prefix === prefix) ?? OTHER_AREA;
}

export const CRITERION_LABELS = {
  "COM-01": {
    title: "One approved price list everywhere",
    why: "The website, the app, the payment provider and contracts must all show the same four plans and the same prices.",
  },
  "COM-02": {
    title: "Free trials work as approved",
    why: "No customer should be offered a trial, or moved onto a paid plan, in a way the business has not signed off.",
  },
  "COM-03": {
    title: "Every workspace is classified for billing",
    why: "Each workspace must say whether it is a paying customer; internal or free workspaces must never be charged.",
  },
  "COM-04": {
    title: "Customers can't be charged twice for the same product",
    why: "A bundle (Zoiko One) and a standalone plan must not bill the same product for the same period.",
  },
  "FIN-01": {
    title: "Our own billing is kept separate from customers' billing",
    why: "Zoiko's invoices, numbering, payment accounts and email senders must not mix with those of the businesses using the platform.",
  },
  "FIN-02": {
    title: "Issued invoices can't be edited or deleted",
    why: "Corrections go through credit notes or voids, so the full history of every invoice is kept.",
  },
  "FIN-03": {
    title: "Every payment outcome is handled",
    why: "Partial, failed, reversed, refunded, disputed and unmatched payments must all be recorded and reconciled correctly.",
  },
  "FIN-04": {
    title: "Reports don't overstate revenue",
    why: "Billed or collected amounts must not be labelled as recognised revenue unless Finance has approved that definition.",
  },
  "TAX-01": {
    title: "Tax rates come from settings, not code",
    why: "Tax and e-invoicing rules must be set per market and versioned, so they can change without a software release.",
  },
  "TAX-02": {
    title: "Tax details are recorded on every invoice",
    why: "Seller, customer tax facts, product tax treatment and any exemption evidence must be stored so a tax decision can be explained later.",
  },
  "PAY-01": {
    title: "Payment notifications are verified and never double-counted",
    why: "Messages from the payment provider must be checked as genuine, and a repeated message must not record money twice.",
  },
  "PAY-02": {
    title: "Card details never touch our systems",
    why: "Cards are collected on the payment provider's secure pages; card numbers and CVCs are never logged, stored or emailed.",
  },
  "SEC-01": {
    title: "Admin access controls pass security review",
    why: "Roles, MFA, two-person approval, secret handling and emergency access must all be reviewed and approved by Security.",
  },
  "INT-01": {
    title: "Retries and repeats are safe",
    why: "Repeating a request, a scheduled job, an import or an outgoing webhook must never create duplicates.",
  },
  "INT-02": {
    title: "Integration failures are never silent",
    why: "If a connected system fails, invoices and payments must stay correct and the failure must land in a queue someone can retry.",
  },
  "COMMS-01": {
    title: "Email senders are separated and verified",
    why: "Each type of email comes from its own sender, customer sending domains are verified, and unsubscribes are respected.",
  },
  "QA-01": {
    title: "Test environments use test data only",
    why: "Staging must use made-up data, test payment accounts and isolated email, with no live payment credentials.",
  },
  "QA-02": {
    title: "Tricky cases are covered by automated tests",
    why: "Duplicates, race conditions, retries, reversals, tax failures, partial payments and cross-customer access must all be tested.",
  },
  "REC-01": {
    title: "Our records are checked against the payment provider",
    why: "A regular reconciliation must compare Zoiko's ledger with the payment provider and other systems, with an owner for every mismatch.",
  },
  "OPS-01": {
    title: "Backups, recovery and incident tools are tested",
    why: "Backups, disaster recovery, audit retention, monitoring, incident response and the billing kill switch must have been tried for real.",
  },
  "LEGAL-01": {
    title: "Legal terms and customer wording are approved",
    why: "Terms, privacy policy, DPA, refund and cancellation wording, marketing claims and e-invoice statements must be signed off by Legal.",
  },
  "GO-01": {
    title: "Every team has signed the go-live record",
    why: "Product, Engineering, Finance, Security, Legal, QA and Commercial must each sign off. This is done by people — this page can't mark it complete.",
  },
};

// Plain names for the statuses, with what each one asks of the reader.
export const STATUS_INFO = {
  FAIL: {
    label: "Blocking",
    meaning: "Must be fixed before go-live.",
    badge: "border-red-200 bg-red-50 text-red-700",
    number: "text-red-600",
    dot: "bg-red-500",
  },
  WARNING: {
    label: "Needs review",
    meaning: "Partly in place — read what's missing.",
    badge: "border-amber-200 bg-amber-50 text-amber-800",
    number: "text-amber-600",
    dot: "bg-amber-500",
  },
  NOT_CONFIGURED: {
    label: "Not set up yet",
    meaning: "A required setting or system doesn't exist yet.",
    badge: "border-orange-200 bg-orange-50 text-orange-800",
    number: "text-orange-600",
    dot: "bg-orange-500",
  },
  PASS: {
    label: "Done",
    meaning: "Checked and meets the requirement.",
    badge: "border-emerald-200 bg-emerald-50 text-emerald-700",
    number: "text-emerald-700",
    dot: "bg-emerald-500",
  },
  NOT_APPLICABLE: {
    label: "Not applicable",
    meaning: "Doesn't apply to this platform yet; not counted.",
    badge: "border-slate-200 bg-slate-50 text-slate-600",
    number: "text-slate-500",
    dot: "bg-slate-400",
  },
};
