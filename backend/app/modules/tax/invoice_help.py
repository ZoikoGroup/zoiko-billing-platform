"""Help with an invoice before and after it is made (items 249, 251 and 255, 30 Dec 2026). Read from records; decides nothing."""
from __future__ import annotations

from typing import Optional

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core.exceptions import BadRequestException, NotFoundException
from app.modules.tax.enums import EntityTaxRegime, TenantApprovalStatus

PDF_CHECK = "FirstInvoicePdfCheck"


def _name(e) -> str:
    return e.display_name or e.legal_name


def customer_country(db: Session, organization_id: int, customer) -> Optional[str]:
    from app.modules.tax.enums import AddressRole
    from app.modules.tax.models import CustomerTaxAddress as A

    rows = db.query(A).filter(A.organization_id == organization_id, A.customer_id == customer.id, A.superseded_at.is_(None), A.country_code.isnot(None)).all()
    row = next((a for a in rows if a.role == AddressRole.BILLING), rows[0] if rows else None)
    if row is not None:
        return row.country_code
    from app.modules.auth.country_currency import resolve_country_code

    return resolve_country_code(customer.billing_country) if customer.billing_country else None


def before_lines(db: Session, organization_id: int, customer_id: int, seller_entity_id: Optional[int]) -> dict:
    """Item 249: the series the invoice's number comes from, and a warning when the company has no active sale type in the
    customer's country, before any line is typed. A manual-tax company gets no warning: a person types its tax."""
    from datetime import date

    from app.modules.billing.models import BillingCustomer
    from app.modules.tax import country_setup
    from app.modules.tax.auto_quote import tax_word
    from app.modules.tax.geo_reference import country_name
    from app.modules.tax.legal_entity_service import LegalEntityService
    from app.modules.tax.models import EntityTaxActivation as Act
    from app.modules.tax.tenant_tax_service import TenantTaxService

    customer = db.query(BillingCustomer).filter(BillingCustomer.id == customer_id, BillingCustomer.organization_id == organization_id).first()
    if customer is None:
        raise NotFoundException("Customer", customer_id)
    entities = LegalEntityService(db)
    e = entities.get_entity(seller_entity_id, organization_id) if seller_entity_id else entities.get_default_entity(organization_id)
    out = {"company": _name(e) if e else None, "governed": False, "invoice_series": None, "example": None, "customer_country": None, "warning": None}
    if e is None or e.tax_regime != EntityTaxRegime.GOVERNED:
        return out
    numbers, country, word = country_setup._numbering(db, organization_id, e), customer_country(db, organization_id, customer), tax_word(db, e.id)
    out.update(governed=True, invoice_series=numbers["invoice_series"], example=numbers["example"], customer_country=country)
    if e.country_code not in country_setup.COUNTRIES:
        return out
    if country is None:
        out["warning"] = f"This customer has no country in their address yet, so {word} can't be worked out. Add it on the customer first."
        return out
    svc, today = TenantTaxService(db), date.today()
    acts = db.query(Act).filter(Act.organization_id == organization_id, Act.seller_entity_id == e.id, Act.status == TenantApprovalStatus.APPROVED).all()
    if not any((a.jurisdiction.country_code or a.jurisdiction.code) == country and svc.effective_state(a, today)["effective"] for a in acts):
        out["warning"] = (f"{_name(e)} can't charge {word} to customers in {country_name(country)} in this pilot. The invoice will be "
                          "held when you save.")
    return out


def issuing(db: Session, organization_id: int) -> dict:
    """Item 255: which company new invoices use, and the countries whose customers are still billed by the default company
    although a company there is on automatic tax."""
    from app.modules.auth.country_currency import resolve_country_code
    from app.modules.billing.models import BillingCustomer as C
    from app.modules.tax.geo_reference import country_name
    from app.modules.tax.models import CustomerTaxAddress as A, SellerLegalEntity as E

    companies = db.query(E).filter(E.organization_id == organization_id, E.is_active.is_(True)).order_by(E.id).all()
    default = next((e for e in companies if e.is_default), None)
    out = {"default": None if default is None else {"id": default.id, "name": _name(default), "code": default.entity_code, "country_code": default.country_code},
           "countries": [], "warnings": []}
    governed: dict = {}
    for e in companies:
        if e.tax_regime == EntityTaxRegime.GOVERNED and not e.is_default and e.country_code and (default is None or e.country_code != default.country_code):
            governed.setdefault(e.country_code, e)
    if not governed or default is None:
        return out
    where = {cid: cc for cid, cc in db.query(A.customer_id, A.country_code).filter(A.organization_id == organization_id, A.superseded_at.is_(None), A.country_code.isnot(None))}
    typed: dict = {}
    counts: dict = {cc: 0 for cc in governed}
    for cid, country, billed in db.query(C.id, C.billing_country, C.billed_by_entity_id).filter(
            C.organization_id == organization_id, C.deleted_at.is_(None), C.is_active.is_(True)):
        if billed not in (None, default.id):
            continue
        if cid not in where and country and country not in typed:
            typed[country] = resolve_country_code(country)
        cc = where.get(cid) or typed.get(country)
        if cc in counts:
            counts[cc] += 1
    for cc, e in governed.items():
        n, name = counts[cc], country_name(cc)
        out["countries"].append({"country_code": cc, "country": name, "company": _name(e), "code": e.entity_code, "still_default": n})
        if n:
            out["warnings"].append(f"{n} customer{'' if n == 1 else 's'} in {name} {'is' if n == 1 else 'are'} still billed by {_name(default)}, "
                                   f"although {_name(e)} is on automatic tax there. Choose {_name(e)} as their \"Billed by\" company.")
    return out


# ── item 343: the tax, line by line, before the invoice is issued ───────────────────────────────────────────────

def before_issue(db: Session, organization_id: int, invoice, view: dict) -> list:
    """One entry per line of a draft whose tax is worked out, for a sentence like "£12.00 includes £2.00 VAT (20%). Why: UK seller, UK
    customer, SVC-STD, UK rule pack v3". The figures are the stored result's own; nothing is worked out here."""
    from app.modules.billing.models import BillingCustomer, InvoiceItem
    from app.modules.tax.enums import EngineKind
    from app.modules.tax.estimate import ADJECTIVE, OUTCOME
    from app.modules.tax.geo_reference import country_name
    from app.modules.tax.models import SellerLegalEntity
    from app.modules.tax.rate_format import rate_text

    seller = db.get(SellerLegalEntity, invoice.seller_entity_id) if invoice.seller_entity_id else None
    customer = db.query(BillingCustomer).filter(BillingCustomer.id == invoice.customer_id, BillingCustomer.organization_id == organization_id).first()
    from app.modules.tax.auto_quote import tax_word
    from app.modules.tax.country_setup import COUNTRIES

    here, there = seller.country_code if seller else None, customer_country(db, organization_id, customer) if customer else None

    def who(country, word):
        return None if not country else f"{ADJECTIVE[country]} {word}" if country in ADJECTIVE else f"{word} in {country_name(country)}"

    engine = view["engine"] or {}
    version = str(engine.get("version") or "").lstrip("vV")
    rules = engine.get("name")
    if engine.get("kind") == EngineKind.NATIVE_RULE_PACK.name:
        rules = f"{ADJECTIVE.get(here, 'Zoiko')} rule pack v{version}"
    word = (COUNTRIES.get(here) or {}).get("tax_label") or tax_word(db, invoice.seller_entity_id)
    names = {i.id: i.description for i in db.query(InvoiceItem).filter(InvoiceItem.organization_id == organization_id, InvoiceItem.invoice_id == invoice.id)}
    out = []
    for line in view["lines"]:
        why = [who(here, "seller"), who(there, "customer"), line["tax_code"], rules]
        out.append({"line_number": line["line_number"], "tax_word": word, "item": names.get(line["document_line_id"]) or f"Line {line['line_number']}",
                    "includes_tax": bool(line["is_tax_inclusive"]), "net": line["taxable_base"], "tax": line["tax_amount"], "total": line["line_total"],
                    "rate": rate_text(line["effective_rate"], "0%"), "no_tax": OUTCOME.get(line["outcome"]), "why": ", ".join(w for w in why if w)})
    return out


# ── item 251: the first invoice of a new country ────────────────────────────────────────────────────────────────

def first_invoice(db: Session, organization_id: int) -> list:
    """For each company whose move to automatic tax is confirmed: the steps up to its first credit note, from its records."""
    from app.modules.billing.models import BillingAuditLog, CreditNote, CreditNoteStatus as CS, Invoice, InvoiceStatus as IS
    from app.modules.tax.models import SellerLegalEntity as E
    from app.modules.tax.tenant_migration import TenantRegimeMigration as M

    out = []
    moved = [i for (i,) in db.query(M.seller_entity_id).filter(M.organization_id == organization_id, M.status.in_(("CONFIRMED", "APPLIED"))).distinct()]
    for e in db.query(E).filter(E.organization_id == organization_id, E.id.in_(moved or [0]), E.is_active.is_(True),
                                E.tax_regime == EntityTaxRegime.GOVERNED).order_by(E.id):
        mine = db.query(Invoice).filter(Invoice.organization_id == organization_id, Invoice.seller_entity_id == e.id, Invoice.deleted_at.is_(None))
        issued = mine.filter(Invoice.tax_quote_id.isnot(None), Invoice.status.notin_([IS.DRAFT, IS.CANCELLED])).order_by(Invoice.id).first()
        draft = issued or mine.filter(Invoice.status == IS.DRAFT, Invoice.tax_date.isnot(None)).order_by(Invoice.id.desc()).first()
        checked = issued is not None and db.query(BillingAuditLog.id).join(Invoice, Invoice.id == BillingAuditLog.entity_id).filter(
            BillingAuditLog.organization_id == organization_id, BillingAuditLog.entity_type == PDF_CHECK, Invoice.seller_entity_id == e.id).first() is not None
        note = db.query(CreditNote).join(Invoice, Invoice.id == CreditNote.invoice_id).filter(
            CreditNote.organization_id == organization_id, Invoice.seller_entity_id == e.id, Invoice.tax_quote_id.isnot(None),
            CreditNote.status.notin_([CS.DRAFT, CS.APPROVED, CS.VOIDED])).order_by(CreditNote.id).first()
        open_ = f"/billing/invoices/{(issued or draft).id}" if (issued or draft) else None
        word = "adjustment note" if e.country_code == "AU" else "credit note"
        steps = [("invoice", "Make the first invoice", "New invoice", "/billing/invoices/create", draft is not None),
                 ("finalize", "Finalize the first invoice", "Open the invoice", open_, issued is not None),
                 ("pdf", "Check the PDF of the first invoice", "Open the invoice", open_, checked),
                 ("credit_note", f"Issue the first {word}", "Open the invoice", open_, note is not None)]
        out.append({"entity_id": e.id, "company": _name(e), "country_code": e.country_code, "invoice_id": issued.id if issued else None,
                    "invoice_number": issued.invoice_number if issued else None, "done": all(s[4] for s in steps),
                    "steps": [{"key": k, "label": label, "button": b, "link": link, "done": d} for k, label, b, link, d in steps]})
    return out


def confirm_pdf(db: Session, organization_id: int, actor, invoice_id: int) -> dict:
    """The person looked at the PDF of an issued governed invoice. An audit entry; nothing else changes."""
    from app.modules.billing.models import BillingAuditAction, BillingAuditLog, Invoice, InvoiceStatus
    from app.modules.billing.services.audit_service import BillingAuditService

    inv = db.query(Invoice).filter(Invoice.id == invoice_id, Invoice.organization_id == organization_id, Invoice.deleted_at.is_(None)).first()
    if inv is None:
        raise NotFoundException("Invoice", invoice_id)
    if inv.tax_quote_id is None or inv.status in (InvoiceStatus.DRAFT, InvoiceStatus.CANCELLED):
        raise BadRequestException("Finalize the invoice first, then check its PDF.")
    seen = db.query(func.count(BillingAuditLog.id)).filter(BillingAuditLog.organization_id == organization_id, BillingAuditLog.entity_type == PDF_CHECK,
                                                           BillingAuditLog.entity_id == inv.id).scalar()
    if not seen:
        BillingAuditService(db).log_no_commit(organization_id, actor.id, BillingAuditAction.UPDATE, PDF_CHECK, inv.id, new_values={"checked": True})
        db.commit()
    return {"items": first_invoice(db, organization_id)}
