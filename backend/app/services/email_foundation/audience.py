"""Who receives each ZB-* email template, and so whose branding it carries (24 Dec 2026).

Rule: a mail a tenant sends to its OWN customers (invoices, receipts, quotes, dunning and collections, statements, contracts,
customer subscriptions, customer portal) carries the tenant's branding. Every other mail is Zoiko Billing writing to a tenant,
a tenant user, a prospect or Zoiko staff about their Zoiko account (security, trial, plan, Zoiko subscription billing,
lifecycle, onboarding, support ...) and carries "Zoiko Billing" platform branding.

The family default comes first, then the templates whose catalogue title shows a different audience (an invoice approval
request goes to the tenant's own team, an issued invoice to the tenant's customer). Used by email_service (branding) and by
the Super Admin Email templates page, so the page always shows what the code does.
"""
STAFF, TENANT, CUSTOMERS, STAFF_AND_TENANT, PROSPECTS = "staff", "tenant", "tenant_customers", "staff_and_tenant", "prospects"
RECIPIENT_LABELS = {
    STAFF: "Zoiko staff",
    TENANT: "Tenant",
    CUSTOMERS: "Tenant's customers",
    STAFF_AND_TENANT: "Staff and tenant users",
    PROSPECTS: "Prospects",
}
_FAMILY_RECIPIENT = {
    "SEC": STAFF_AND_TENANT, "OPS": STAFF, "TAX": STAFF, "ACQ": PROSPECTS,
    "SUB": CUSTOMERS, "CON": CUSTOMERS,
}
_TO_CUSTOMERS = {
    "INV": (6, 11, 12, 13, 14, 15, 16, 17, 18, 19),
    "PAY": (1, 2, 4, 5, 7, 8, 9, 10, 11, 12, 13),
    "CHG": (6,),
    "COL": (1, 3, 4, 5, 6, 7, 8, 11, 12),          # 011: the write-off notice goes to the customer (write_off_service)
    "CUS": (4, 5, 6, 7, 8),
    "GAP": (2,),
}
_TO_TENANT_IN_CUSTOMER_FAMILY = {"SUB": (12, 13, 14)}
_STAFF_AND_TENANT_IDS = {"ZB-GAP-007", "ZB-GAP-008"}        # role / status change: a staff or a tenant account


def family_of(template_id: str) -> str:
    parts = (template_id or "").split("-")
    return parts[1] if len(parts) > 2 else ""


def _number(template_id: str) -> int:
    try:
        return int(template_id.split("-")[2])
    except (AttributeError, IndexError, ValueError):
        return 0


def recipient_type(template_id: str) -> str:
    if template_id in _STAFF_AND_TENANT_IDS:
        return STAFF_AND_TENANT
    fam, num = family_of(template_id), _number(template_id)
    if num in _TO_CUSTOMERS.get(fam, ()):
        return CUSTOMERS
    if num in _TO_TENANT_IN_CUSTOMER_FAMILY.get(fam, ()):
        return TENANT
    return _FAMILY_RECIPIENT.get(fam, TENANT)


def tenant_branded(template_id: str) -> bool:
    """True only for mail a tenant sends to its own customers."""
    return recipient_type(template_id) == CUSTOMERS
