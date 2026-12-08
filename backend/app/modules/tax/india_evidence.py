"""
app/modules/tax/india_evidence.py
---------------------------------
Evidence slots for India export, SEZ and OIDAR supplies (Part B, 8 Dec evening). DATA AND VALIDATION ONLY.

The Tax Lead has not approved any treatment for these supplies, so nothing here decides tax. The engine
(rule_packs/in_gst.py) fails closed for them with INDIA_EXPORT_RULES_NOT_APPROVED, INDIA_SEZ_RULES_NOT_APPROVED
and INDIA_OIDAR_RULES_NOT_APPROVED. These records are where signed rules will find their inputs later, and the
engine reads only the PRESENCE of a SEZ or OIDAR record (a buyer the tenant has recorded as SEZ must never get
domestic tax).
"""
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation
from typing import Optional

from sqlalchemy.orm import Session

from app.core.exceptions import BadRequestException
from app.modules.tax.models import IndiaSupplyEvidence

LUT_BOND, FOREIGN_RECEIPT, SEZ_AUTH, OIDAR_STATUS = "LUT_BOND", "FOREIGN_CURRENCY_RECEIPT", "SEZ_AUTHORISATION", "OIDAR_BUYER_STATUS"
SEZ_FLAG = "SEZ_BUYER_FLAG"          # the customer profile field "Buyer is an SEZ unit: Yes / No"; the latest record wins
KINDS = (LUT_BOND, FOREIGN_RECEIPT, SEZ_AUTH, OIDAR_STATUS, SEZ_FLAG)
SEZ_FLAG_VALUES = ("YES", "NO")
OIDAR_BUYER_STATUSES = ("UNREGISTERED", "REGISTERED")

#: subject each kind attaches to, and the fields it needs. Only the shape is checked: no reference format is
#: asserted because none has been approved.
REQUIRES = {
    LUT_BOND: {"subject": "seller_entity_id", "fields": ("reference", "valid_from", "valid_to")},
    FOREIGN_RECEIPT: {"subject": "invoice_id", "fields": ("reference", "currency", "amount")},
    SEZ_AUTH: {"subject": "customer_id", "fields": ("reference",)},
    OIDAR_STATUS: {"subject": "customer_id", "fields": ("buyer_status",)},
    SEZ_FLAG: {"subject": "customer_id", "fields": ("buyer_status",)},
}
FAIL_CLOSED_KINDS = (SEZ_AUTH, OIDAR_STATUS, SEZ_FLAG)


def validate(kind: str, **values) -> dict:
    """Clean values for one evidence record or raise BadRequestException naming the first problem."""
    if kind not in KINDS:
        raise BadRequestException(f"Unknown India evidence kind. Choose one of: {', '.join(KINDS)}.")
    need = REQUIRES[kind]
    if not values.get(need["subject"]):
        raise BadRequestException(f"{kind} must be attached to a {need['subject'].replace('_id', '').replace('_', ' ')}.")
    for other in {r["subject"] for r in REQUIRES.values()} - {need["subject"]}:
        if values.get(other):
            raise BadRequestException(f"{kind} cannot be attached to a {other.replace('_id', '').replace('_', ' ')}.")
    for f in need["fields"]:
        if values.get(f) in (None, ""):
            raise BadRequestException(f"{kind} needs {f.replace('_', ' ')}.")
    out = {k: values.get(k) for k in ("customer_id", "seller_entity_id", "invoice_id", "reference", "buyer_status",
                                       "currency", "amount", "valid_from", "valid_to")}
    ref = out["reference"]
    if ref is not None and not (1 <= len(str(ref).strip()) <= 100):
        raise BadRequestException("The reference must be 1 to 100 characters.")
    if kind == OIDAR_STATUS and out["buyer_status"] not in OIDAR_BUYER_STATUSES:
        raise BadRequestException(f"The OIDAR buyer status must be one of: {', '.join(OIDAR_BUYER_STATUSES)}.")
    if kind == SEZ_FLAG and out["buyer_status"] not in SEZ_FLAG_VALUES:
        raise BadRequestException("The SEZ answer must be YES or NO.")
    if kind == FOREIGN_RECEIPT:
        cur = str(out["currency"] or "").upper()
        if len(cur) != 3 or not cur.isalpha() or cur == "INR":
            raise BadRequestException("The receipt currency must be a three-letter foreign currency code (not INR).")
        out["currency"] = cur
        try:
            if Decimal(str(out["amount"])) <= 0:
                raise InvalidOperation
        except InvalidOperation:
            raise BadRequestException("The receipt amount must be a positive number.") from None
    if kind == LUT_BOND:
        a, b = out["valid_from"], out["valid_to"]
        if not (isinstance(a, date) and isinstance(b, date)) or b < a:
            raise BadRequestException("The LUT/bond validity needs a start date and an end date on or after it.")
    return out


def record(db: Session, organization_id: int, actor_id: Optional[int], kind: str, **values) -> IndiaSupplyEvidence:
    clean = validate(kind, **values)
    row = IndiaSupplyEvidence(organization_id=organization_id, kind=kind, created_by=actor_id,
                              created_at=datetime.now(timezone.utc), **clean)
    db.add(row)
    db.flush()
    return row


def buyer_facts(db: Session, organization_id: int, customer_id: int) -> list:
    """What the engine may see: kind and buyer status only, never the reference value."""
    rows = (db.query(IndiaSupplyEvidence).filter(IndiaSupplyEvidence.organization_id == organization_id,
                                                  IndiaSupplyEvidence.customer_id == customer_id,
                                                  IndiaSupplyEvidence.kind.in_(FAIL_CLOSED_KINDS))
            .order_by(IndiaSupplyEvidence.id).all())
    out, latest_flag = [], None
    for r in rows:
        if r.kind == SEZ_FLAG:
            latest_flag = r                                    # the latest answer wins; a NO clears an earlier YES
        else:
            out.append({"id": r.id, "kind": r.kind, "buyer_status": r.buyer_status})
    if latest_flag is not None and latest_flag.buyer_status == "YES":
        out.append({"id": latest_flag.id, "kind": SEZ_FLAG, "buyer_status": "YES"})
    return out


# ── tenant API support ──────────────────────────────────────────────────

def _check_subjects(db: Session, organization_id: int, clean: dict) -> None:
    """Every subject must belong to THIS organization (a foreign id is reported as not found, never as foreign)."""
    from app.modules.billing.models import BillingCustomer, Invoice
    from app.modules.tax.models import SellerLegalEntity

    for key, model in (("customer_id", BillingCustomer), ("seller_entity_id", SellerLegalEntity), ("invoice_id", Invoice)):
        if clean.get(key) and not db.query(model.id).filter(model.id == clean[key], model.organization_id == organization_id).first():
            from app.core.exceptions import NotFoundException

            raise NotFoundException(f"That {key.replace('_id', '').replace('_', ' ')} was not found.")


def has_indian_address(db: Session, organization_id: int, customer_id: int) -> bool:
    from app.modules.tax.models import CustomerTaxAddress

    return db.query(CustomerTaxAddress.id).filter(
        CustomerTaxAddress.organization_id == organization_id, CustomerTaxAddress.customer_id == customer_id,
        CustomerTaxAddress.country_code == "IN", CustomerTaxAddress.superseded_at.is_(None)).first() is not None


def record_for_tenant(db: Session, organization_id: int, actor_id: int, kind: str, **values) -> IndiaSupplyEvidence:
    clean = validate(kind, **values)
    _check_subjects(db, organization_id, clean)
    if kind in (SEZ_FLAG, SEZ_AUTH, OIDAR_STATUS) and not has_indian_address(db, organization_id, clean["customer_id"]):
        raise BadRequestException("This applies to customers with an Indian address. Record the customer's Indian tax address first.")
    return record(db, organization_id, actor_id, kind, **clean)


def sez_flag(db: Session, organization_id: int, customer_id: int) -> Optional[str]:
    """The latest YES / NO answer, or None when never answered."""
    row = (db.query(IndiaSupplyEvidence).filter(IndiaSupplyEvidence.organization_id == organization_id,
                                                IndiaSupplyEvidence.customer_id == customer_id,
                                                IndiaSupplyEvidence.kind == SEZ_FLAG)
           .order_by(IndiaSupplyEvidence.id.desc()).first())
    return row.buyer_status if row else None


def view(row: IndiaSupplyEvidence) -> dict:
    iso = lambda d: d.isoformat() if d else None                                 # noqa: E731
    return {"id": row.id, "kind": row.kind, "customer_id": row.customer_id, "seller_entity_id": row.seller_entity_id,
            "invoice_id": row.invoice_id, "reference": row.reference, "buyer_status": row.buyer_status,
            "currency": row.currency, "amount": row.amount, "valid_from": iso(row.valid_from), "valid_to": iso(row.valid_to),
            "created_at": iso(row.created_at)}


def list_for_tenant(db: Session, organization_id: int, *, kind: Optional[str] = None, customer_id: Optional[int] = None,
                    limit: int = 200) -> list:
    q = db.query(IndiaSupplyEvidence).filter(IndiaSupplyEvidence.organization_id == organization_id)
    if kind:
        q = q.filter(IndiaSupplyEvidence.kind == kind)
    if customer_id:
        q = q.filter(IndiaSupplyEvidence.customer_id == customer_id)
    return [view(r) for r in q.order_by(IndiaSupplyEvidence.id.desc()).limit(min(max(limit, 1), 500))]
