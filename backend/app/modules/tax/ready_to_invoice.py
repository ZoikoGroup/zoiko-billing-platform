"""Can this company send its first invoice? (item 340, 30 Dec 2026). One list per company, read from the records every time it is
opened. It changes nothing and approves nothing: each row says what is missing and where to put it right."""
from __future__ import annotations

from datetime import date
from typing import List, Optional

from sqlalchemy import or_
from sqlalchemy.orm import Session

from app.modules.tax import company_name, country_setup as cs, number_check
from app.modules.tax.enums import EntityTaxRegime, RegistrationStatus, VerificationStatus

ENTITIES, REGISTRATIONS = "/billing/tax/governance/entities", "/billing/tax/governance/registrations"
CERTIFICATE = {"GB": "VAT certificate", "AU": "GST registration notice"}


def _text(value) -> str:
    return (value or "").strip()


def _some(n: int, one: str, many: str) -> str:
    return f"{n} {one if n == 1 else many}"


def _day(iso: Optional[str]) -> str:
    from app.modules.tax.reason_help import _iso_day

    return _iso_day(iso) if iso else ""


def _setup(e, step: int) -> Optional[str]:
    """The step of "Set up a country" for a company in a country it offers."""
    return f"/billing/tax/governance/country-setup?country={e.country_code}&entity={e.id}&step={step}" if e.country_code in cs.COUNTRIES else None


def _registration(db: Session, e):
    """(the one in force or coming, is it approved). One that was turned down does not count."""
    from app.modules.tax.models import EntityTaxRegistration as Reg

    rows = db.query(Reg).filter(Reg.organization_id == e.organization_id, Reg.seller_entity_id == e.id,
                                Reg.status.in_((RegistrationStatus.ACTIVE, RegistrationStatus.PENDING)),
                                or_(Reg.valid_to.is_(None), Reg.valid_to > date.today())).order_by(Reg.id.desc()).all()
    rows = [r for r in rows if not cs._refused(r)]
    home = [r for r in rows if r.country_code == e.country_code] or rows
    return next((r for r in home if r.status == RegistrationStatus.ACTIVE), home[0] if home else None)


def _details(e, automatic: bool, config=None) -> tuple:
    from app.modules.billing.services.issuing_company import placeholder_name

    legal = _text(e.legal_name)                                    # item 366: "NA" or "Test" is not a name
    typed = legal if legal and not company_name.real(legal) else placeholder_name(e, config)
    needed = [("legal name", legal), ("country", e.country_code),
              ("street address", e.address_line1), ("town or city", e.city)] + ([("postcode", e.postal_code)] if automatic else []) \
        + ([("State", e.subdivision_code)] if automatic and (cs.COUNTRIES.get(e.country_code) or {}).get("needs_state") else [])
    missing = [label for label, v in needed if not _text(v)]
    said = ([f'Company name looks like a placeholder ("{typed}").'] if typed else []) + (["Missing: " + ", ".join(missing) + "."] if missing else [])
    return not said, " ".join(said) or "Name and address are complete."


def _number(db: Session, e, reg, automatic: bool) -> tuple:
    """(required, done, detail, button)"""
    if reg is None:
        return (automatic, False, "Add the company's tax registration number." if automatic else
                "No tax registration is recorded. Add it if this company is registered for tax.", "Add the number")
    if reg.status != RegistrationStatus.ACTIVE:
        return True, False, "The number waits for your Finance Approver.", "See the number"
    if reg.valid_from > date.today():
        return True, False, f"The registration starts on {_day(reg.valid_from.isoformat())}.", "See the number"
    place = number_check.SHORT.get(number_check._country(reg))
    if place is None:                                          # no public checker is offered for this country
        return True, True, "The registration is approved.", "See the number"
    said, waits = number_check._by_hand(reg.verification_response), number_check.is_waiting(reg)
    if reg.verification_status == VerificationStatus.VERIFIED:
        return True, True, f"{place} check on {_day(said['checked_on'])}: valid." if said and said.get("checked_on") else "The number is checked and valid.", "See the check"
    if waits:
        return True, False, f"The {place} check waits for your Finance Approver.", "See the check"
    if reg.verification_status == VerificationStatus.NOT_VALID:
        return True, False, f"The last check says the number is not valid. Look it up at {place} again.", "Record a new check"
    if said:
        return True, False, f"The last check was unclear. Look the number up at {place} again.", "Record a new check"
    return True, False, f"Look the number up at {place} and record what you see.", "Record the check"


def _products(db: Session, e, automatic: bool, billed: dict) -> tuple:
    """(done, detail, button)"""
    if not automatic:
        return True, "Not needed while this company enters its tax by hand.", None
    sac = bool((cs.COUNTRIES.get(e.country_code) or {}).get("needs_sac"))         # India: the service code is needed too
    p = cs.unclassified_products(db, e.organization_id, billed["products"], needs_sac=sac)
    if p["total"] + p["others"]["total"] == 0:
        return False, "There is no product yet. Add what you sell.", "Add a product"
    if cs._step_done(p):
        return True, "Every product this company sells has an approved tax code.", None
    todo = p if p["total"] else p["others"]
    waiting = sum(1 for i in todo["items"] if i["state"] == "waiting")
    if waiting == todo["missing"]:
        return False, f"{_some(waiting, 'tax code waits', 'tax codes wait')} for your Finance Approver.", "See the tax codes"
    return False, f"{_some(todo['missing'] - waiting, 'product has', 'products have')} no tax code{' with a SAC' if sac else ''} yet.", "Choose tax codes"


def _tax(db: Session, e, automatic: bool) -> tuple:
    """(done, detail, button, link)"""
    from app.modules.billing.models import TaxRate
    from app.modules.tax import tenant_migration

    review = _setup(e, 7) or "/billing/tax/governance/regime"
    if e.tax_regime == EntityTaxRegime.GOVERNED:
        return True, f"Automatic {(cs.COUNTRIES.get(e.country_code) or {}).get('tax_label', 'tax')} is on.", None, review
    if automatic:
        move = next((m for m in tenant_migration.list_for(db, e.organization_id, e.id) if m["status"] in ("REQUESTED", "APPROVED", "CONFIRMED")), None)
        if move is not None and move["status"] == "CONFIRMED":
            return False, f"Automatic tax starts on {_day(str(move['effective_date']))}.", "See the move", review
        who = ((move or {}).get("waits_for") or {}).get("text") or "Zoiko"
        return False, f"You asked to move to automatic tax. It waits for {who}.", "See the move", review
    today = date.today()
    rate = db.query(TaxRate.id).filter(TaxRate.organization_id == e.organization_id, TaxRate.is_active.is_(True), TaxRate.effective_from <= today,
                                       or_(TaxRate.effective_to.is_(None), TaxRate.effective_to >= today),
                                       or_(TaxRate.country_code.is_(None), TaxRate.country_code == e.country_code)).first()
    if rate is not None:
        return True, "You enter tax by hand, with your own tax rates.", None, "/billing/tax/configuration"
    if e.country_code in cs.COUNTRIES:
        return False, "Automatic tax is off and there is no tax rate of your own. Turn on automatic tax, or add a tax rate.", "Set up tax", review
    return False, "There is no tax rate yet. Add the rate you charge.", "Add a tax rate", "/billing/tax/configuration"


def _customers(db: Session, e, automatic: bool, billed: dict) -> tuple:
    """(done, detail, button, counts). Item 349: the active customers are the ones every other screen counts, and the sentence says
    why some of them can't be billed by this company."""
    from app.modules.billing.models import BillingCustomer as C
    from app.modules.billing.repositories.customer import active_customer_clauses
    from app.modules.tax.models import CustomerTaxAddress as A

    active = [i for (i,) in db.query(C.id).filter(*active_customer_clauses(e.organization_id))]
    ids = [i for i in active if billed["customers"].get(i) != cs.OTHER]
    ready = ids
    if automatic:
        placed = {i for (i,) in db.query(A.customer_id).filter(A.organization_id == e.organization_id, A.superseded_at.is_(None), A.country_code.isnot(None))}
        ready = [i for i in ids if i in placed]
    counts = {"active": len(active), "billable": len(ready), "other_company": len(active) - len(ids), "no_address": len(ids) - len(ready)}
    if not ids:
        return False, "This company has no customer to bill yet.", "Add a customer", counts
    if not ready:
        return False, "No customer has a confirmed tax address, so tax can't be worked out.", "Confirm an address", counts
    if len(ready) == len(active):
        said = f"{_some(len(active), 'active customer', 'active customers')}, ready to be billed."
    else:
        why = [f"{counts['other_company']} billed by another of your companies" if counts["other_company"] else "",
               f"{counts['no_address']} without a confirmed tax address" if counts["no_address"] else ""]
        said = f"{len(ready)} of {len(active)} active customers can be billed by this company ({', '.join(w for w in why if w)})."
    return True, said, None, counts


def _emails(e, config) -> tuple:
    """Item 367: a customer's reply goes to the company's billing email. Without one the company isn't ready to send by email."""
    from app.modules.billing.services.issuing_company import billing_email

    if billing_email(e, config):
        return True, "Customers' replies reach your billing email."
    return False, "No billing email yet. Add it before you send invoices by email, so that customers' replies reach this company."


def _logos(db: Session, organization_id: int, config) -> list:
    """The logo the invoices use. The page itself loads the picture from its public address and says whether it came."""
    from app.core.logo_address import token_of

    url = _text(getattr(config, "invoice_logo_url", None)) or _text(getattr(config, "logo_url", None))
    return [{"url": url, "uploaded": token_of(url) is not None}] if url else []


def _cards(db: Session, organization_id: int) -> tuple:
    """(done, detail, button). Item 354: optional, invoices can also be paid by bank transfer. From our own record, Stripe isn't asked."""
    from app.modules.billing.models import IntegrationConnectionStatus as S, StripeConnectedAccount as A
    from app.modules.billing.services.stripe_connect_service import _resolve_environment

    a = db.query(A).filter(A.organization_id == organization_id, A.environment == _resolve_environment()).first()
    if a is None or a.status == S.DISCONNECTED:
        return False, "Connect Stripe if customers should be able to pay by card.", "Set up card payments"
    if a.status == S.ACTIVE and a.charges_enabled:
        return True, "Customers can pay by card.", None
    if not a.requirements_currently_due and "pending_verification" in (a.disabled_reason or ""):
        return False, "Stripe is checking your company details. Nothing to do now.", "See the status"
    return False, "Stripe still needs something from you before customers can pay by card.", "Finish the Stripe setup"


def _invoiced(db: Session, e) -> bool:
    """Did this company send an invoice already? One without a seller belongs to the default company."""
    from app.modules.billing.models import Invoice as I, InvoiceStatus

    seller = or_(I.seller_entity_id == e.id, I.seller_entity_id.is_(None)) if e.is_default else I.seller_entity_id == e.id
    return db.query(I.id).filter(I.organization_id == e.organization_id, I.deleted_at.is_(None), seller,
                                 I.status.notin_([InvoiceStatus.DRAFT, InvoiceStatus.CANCELLED])).first() is not None


def _company(db: Session, e, config, organization_name=None) -> dict:
    from app.modules.tax.product_tax_info import is_automatic
    from app.modules.tax.registration_date import confirmed_at, same_as_check_day

    automatic, reg = is_automatic(db, e), _registration(db, e)
    billed = cs.billed_by(db, e.organization_id, e)
    paper = CERTIFICATE.get(e.country_code, "registration certificate")
    rows: List[dict] = []

    def add(key, label, required, done, detail, button=None, link=None, **more):
        # waiting: somebody else has it, or a date has to come; there is nothing to do for whoever reads the list.
        waiting = done is False and any(w in detail for w in (" waits for ", " wait for ", " starts on ", "Nothing to do now"))
        rows.append({"key": key, "waiting": waiting, "label": label, "required": required, "done": done, "detail": detail, "link": link,
                     "button": button or "Open", **more})

    done, detail = _details(e, automatic, config)
    in_settings = not done and company_name.real(e.legal_name) and "placeholder" in detail         # the name in Billing Settings is the one to correct
    add("details", "Company details", True, done, detail, "Complete the details", "/billing/settings" if in_settings and e.is_default else ENTITIES)
    required, done, detail, button = _number(db, e, reg, automatic)
    add("registration", "Tax number checked", required, done, detail, button, (_setup(e, 3) if reg is None else None) or REGISTRATIONS)
    done, detail, button = _products(db, e, automatic, billed)
    add("tax_codes", "Tax codes approved", True, done, detail, button,
        "/billing/products" if button == "Add a product" else _setup(e, 5) or "/billing/tax/governance/classification")
    done, detail, button, link = _tax(db, e, automatic)
    add("tax", "Tax is set up", True, done, detail, button, link)
    done, detail, button, counts = _customers(db, e, automatic, billed)
    add("customer", "A customer to bill", True, done, detail, button,
        _setup(e, 6) or "/billing/tax/governance/customers" if button == "Confirm an address" else "/billing/customers")

    add("emails", "Billing email for replies", True, *_emails(e, config), "Add the billing email", "/billing/settings" if e.is_default else ENTITIES)
    filed = reg is not None and reg.evidence_file_id is not None
    add("certificate", f"{paper} uploaded", False, filed, "It is on file." if filed else f"Keep the {paper} with the registration." if reg is not None
        else "Add the tax number first, then upload it.", f"Upload the {paper}", REGISTRATIONS)
    sure = confirmed_at(db, reg) if filed else None
    if sure is not None:
        said = f"It starts on {_day(reg.valid_from.isoformat())}, as the {paper} says."
    elif reg is not None and same_as_check_day(reg):
        said = "It is the same day as the number check, so it may be wrong. Compare it with the certificate."
    else:
        said = f"Compare the start date with the {paper}." if filed else f"Upload the {paper} first, then compare the date with it."
    add("date", "Registration date confirmed", False, sure is not None, said, "Check the date", REGISTRATIONS)
    logos = _logos(db, e.organization_id, config)
    add("logo", "Logo loads", False, None if logos else False, "" if logos else "Your invoices have no logo yet.", "Upload your logo", "/billing/settings", logos=logos)
    add("cards", "Card payments", False, *_cards(db, e.organization_id), "/organization-admin/stripe-onboarding")
    left = sum(1 for r in rows if r["required"] and not r["done"])
    return {"entity_id": e.id, "name": company_name.shown(e, organization_name), "country_code": e.country_code,
            "is_default": bool(e.is_default), "test": company_name.is_test(e), "ready": left == 0, "blockers": left,
            "invoiced": _invoiced(db, e), "customers": counts, "rows": rows}


def build(db: Session, organization_id: int, entity_id: Optional[int] = None) -> dict:
    from app.modules.billing.models import BillingConfiguration
    from app.modules.billing.repositories.customer import CUSTOMER_COUNT_RULES
    from app.modules.organizations.models import Organization
    from app.modules.tax.models import SellerLegalEntity as E

    q = db.query(E).filter(E.organization_id == organization_id, E.is_active.is_(True))
    if entity_id is not None:
        q = q.filter(E.id == entity_id)
    config = db.query(BillingConfiguration).filter(BillingConfiguration.organization_id == organization_id).first()
    org_name = db.query(Organization.organization_name).filter(Organization.id == organization_id).scalar()
    items = [_company(db, e, config, org_name) for e in q.order_by(E.is_default.desc(), E.id)]
    return {"items": items, "customer_count_rules": CUSTOMER_COUNT_RULES}
