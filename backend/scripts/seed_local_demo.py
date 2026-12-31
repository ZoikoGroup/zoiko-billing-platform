"""
scripts/seed_local_demo.py
--------------------------
R3-9: a LOCAL-ONLY demo seed, so every Org Admin and Super Admin screen has something to show.

REFUSES to run unless the effective database URL is a local SQLite file or a PostgreSQL server on localhost /
127.0.0.1 / ::1. The check runs on the resolved URL (the BILLING_DATABASE_URL environment variable, or the
settings the application loads in the normal way) BEFORE any engine is created and before anything is written.
Nothing here reads backend/.env itself.

Seeds, idempotently (a second run changes nothing and says what exists):
  * one demo organization "Zoiko Local Demo Ltd" with two seller legal entities (GB default, IN);
  * tenant users: an org admin, a billing admin and a finance approver;
  * three demo customers with tax data (billing address, tax ID, one verified-looking GB VAT number);
  * invoices in GBP (with a committed tax quote), INR and KWD (3 decimals), a cleared payment, a credit note and a
    debit note with its tax line;
  * pending tenant proposals: a tax activation, a regime change and a legal basis (waiting for Zoiko's approver);
  * the six tax_cert_enforce_* platform settings (audit for five, enforce for E_INVOICE);
  * one local Super Admin per platform role: tax_reviewer, tax_publisher, tenant_tax_approver, release_signatory
    (gates G1-G8), auditor, reliability_operator, plus a platform_administrator.

Emails are on the valid domain zoikolocal.com (NOT .test). Every account uses the documented local-only password
LOCAL_DEMO_PASSWORD below (see backend/scripts/README_LOCAL_DEMO.md and the root README). The accounts are NOT
enrolled in MFA: set it up in the app before using a step-up action.

Usage (from backend/, venv active):
    BILLING_DATABASE_URL=sqlite:///./local_demo.sqlite3 python -m scripts.seed_local_demo
"""
import os
import sys
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
from urllib.parse import urlparse

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

DEMO_DOMAIN = "zoikolocal.com"
LOCAL_DEMO_PASSWORD = "ZoikoLocal#Demo2026"          # local only: the script refuses every non-local database
ORG_NAME = "Zoiko Local Demo Ltd"
LOCAL_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})
ENFORCEMENT_MODES = {"payments": "audit", "tax_native": "audit", "tax_provider": "audit",
                     "tenant_managed": "audit", "e_invoice": "enforce", "reporting": "audit"}

TENANT_USERS = (        # (local part, first, last, UserRole name)
    ("org-admin", "Olive", "Admin", "ORG_ADMIN"),
    ("billing", "Bo", "Billing", "BILLING_ADMIN"),
    ("finance", "Fay", "Finance", "FINANCE_APPROVER"),
)
PLATFORM_USERS = (      # (local part, first, last, PlatformRole name)
    ("platform-admin", "Pat", "Administrator", "PLATFORM_ADMINISTRATOR"),
    ("tax-reviewer", "Mara", "Reviewer", "TAX_REVIEWER"),
    ("tax-publisher", "Chen", "Publisher", "TAX_PUBLISHER"),
    ("tenant-tax-approver", "Tess", "Approver", "TENANT_TAX_APPROVER"),
    ("release-signatory", "Rob", "Signatory", "RELEASE_SIGNATORY"),
    ("auditor", "Audie", "Auditor", "AUDITOR"),
    ("reliability-operator", "Rae", "Operator", "RELIABILITY_OPERATOR"),
)


class NotLocalDatabase(SystemExit):
    """Raised before anything is written when the database is not a local one."""


def is_local_database_url(url) -> bool:
    """True only for a SQLite URL or a PostgreSQL URL whose host is localhost / 127.0.0.1 / ::1."""
    text = (url or "").strip()
    if not text:
        return False
    parsed = urlparse(text)
    scheme = parsed.scheme.split("+")[0].lower()
    if scheme == "sqlite":
        return True                                    # a file (or memory) database lives on this machine
    if scheme in ("postgresql", "postgres"):
        try:
            host = (parsed.hostname or "").lower()
        except ValueError:
            return False
        return host in LOCAL_HOSTS
    return False


def assert_local_database_url(url) -> str:
    if not is_local_database_url(url):
        shown = urlparse((url or "").strip()).hostname or "(unknown host)"
        raise NotLocalDatabase(
            f"Refusing to seed: the database ({shown}) is not local. This demo seed only runs against a SQLite "
            "file or a PostgreSQL server on localhost / 127.0.0.1. Nothing was written.")
    return url


def effective_database_url() -> str:
    """The URL the application itself would use: BILLING_DATABASE_URL, else the settings (normal loading)."""
    raw = (os.environ.get("BILLING_DATABASE_URL") or "").strip()
    if not raw:
        from app.config import settings

        raw = (settings.BILLING_DATABASE_URL or "").strip()
    if not raw:
        # Empty URL: the application falls back to its development SQLite file, which is local by construction.
        return "sqlite:///" + str((Path(__file__).resolve().parent.parent / "app" / "data" / "billing_dev.sqlite3"))
    return raw


def _now():
    from datetime import datetime, timezone

    return datetime.now(timezone.utc)


# ── seeding ─────────────────────────────────────────────────────────────

def seed(db, *, domain: str = DEMO_DOMAIN, password: str = LOCAL_DEMO_PASSWORD) -> dict:
    """Idempotent. The caller has already checked the database is local (run_seed does)."""
    from app.core.code_generation import generate_organization_code
    from app.core.security import hash_password
    from app.modules.auth.models import PlatformRole, User, UserRole
    from app.modules.billing.debit_note_models import DebitNote, DebitNoteStatus, DebitNoteTaxLine
    from app.modules.billing.models import (
        BillingCustomer, CreditNote, CreditNoteStatus, CreditNoteType, Invoice, InvoiceItem, InvoiceStatus,
        Payment, PaymentStatus, PaymentType,
    )
    from app.modules.organizations.models import Organization
    from app.modules.tax.buyer_evidence_service import BuyerEvidenceService
    from app.modules.tax.certification_models import ReleaseGate, TaxReleaseSignatoryGate
    from app.modules.tax.enums import (
        AddressRole, EntityTaxRegime, TaxOperatingMode, TaxOutcome, RoundingMode, TaxQuoteStatus, TransactionClass,
    )
    from app.modules.tax.legal_entity_service import LegalEntityService
    from app.modules.tax.models import (
        CustomerTaxAddress, CustomerTaxId, EntityTaxActivation, EntityTaxLegalBasis, EntityTaxRegistration,
        SellerLegalEntity, TaxRegimeChange,
    )
    from app.modules.tax.quote_models import TaxQuote, TaxQuoteComponent, TaxQuoteLine
    from app.modules.tax.registry_models import TaxJurisdiction, TaxTypeDefinition
    from app.modules.tax.registry_seed import seed_registry
    from app.modules.tax.tenant_tax_service import TenantTaxService
    from app.modules.super_admin.models import PlatformSetting

    created, existing = [], []

    def note(was_new: bool, label: str):
        (created if was_new else existing).append(label)

    # registry reference data (jurisdictions, tax types): the proposals point at it. Never approves anything.
    seed_registry(db)
    db.commit()

    # organization and seller entities
    org = db.query(Organization).filter(Organization.organization_name == ORG_NAME).first()
    note(org is None, f"organization {ORG_NAME}")
    if org is None:
        org = Organization(organization_name=ORG_NAME, organization_code=generate_organization_code(ORG_NAME, db),
                           is_active=True, country="United Kingdom", currency="GBP", timezone="Europe/London",
                           legal_name=ORG_NAME)
        db.add(org)
        db.flush()
        try:
            from app.modules.commercial.service import CommercialAccountService

            CommercialAccountService(db).ensure_commercial_account(org.id)
        except Exception:                               # the commercial catalog may be unseeded on a fresh database
            pass
    from app.modules.commercial.enums import BillingClassification

    org.billing_classification = BillingClassification.DEMO     # it uses test tax numbers, which a real organization may not (item 381)
    db.flush()
    oid = org.id

    def make_user(local, first, last, role_name=None, platform_role=None):
        email = f"{local}@{domain}"
        row = db.query(User).filter(User.email == email).first()
        note(row is None, f"user {email}")
        if row is None:
            row = User(email=email, hashed_password=hash_password(password), first_name=first, last_name=last,
                       role=UserRole.SUPER_ADMIN if platform_role else UserRole[role_name],
                       platform_role=PlatformRole[platform_role] if platform_role else None,
                       organization_id=None if platform_role else oid, is_active=True, is_verified=True)
            db.add(row)
            db.flush()
        return row

    tenant = {local: make_user(local, f, l, role_name=r) for local, f, l, r in TENANT_USERS}
    platform = {local: make_user(local, f, l, platform_role=r) for local, f, l, r in PLATFORM_USERS}
    maker = tenant["org-admin"]
    db.commit()

    entities = LegalEntityService(db)
    gb = entities.ensure_default_entity(oid, created_by=maker.id)
    if gb.country_code != "GB":
        gb.country_code, gb.timezone = "GB", "Europe/London"
    india = db.query(SellerLegalEntity).filter(SellerLegalEntity.organization_id == oid,
                                               SellerLegalEntity.entity_code == "IN").first()
    note(india is None, "seller entity IN")
    if india is None:
        india = SellerLegalEntity(organization_id=oid, entity_code="IN", legal_name="Zoiko Local Demo India Pvt Ltd",
                                  display_name="Zoiko Local Demo India", country_code="IN", timezone="Asia/Kolkata",
                                  is_default=False, is_active=True, created_by=maker.id)
        db.add(india)
        db.flush()
    db.commit()

    # customers with tax data
    evidence = BuyerEvidenceService(db)
    customers = {}
    for code, name, currency, country, city, postal, id_value, id_type in (
            ("DEMO-GB", "Northwind Trading Ltd", "GBP", "GB", "London", "EC1A 1BB", "GB123456789", "VAT"),
            ("DEMO-IN", "Bharat Software Pvt Ltd", "INR", "IN", "Mumbai", "400001", "27AAPFU0939F1ZV", "GSTIN"),
            ("DEMO-KW", "Gulf Services WLL", "KWD", "KW", "Kuwait City", "13001", None, None)):
        cust = db.query(BillingCustomer).filter(BillingCustomer.organization_id == oid,
                                                BillingCustomer.customer_code == code).first()
        note(cust is None, f"customer {code}")
        if cust is None:
            cust = BillingCustomer(organization_id=oid, customer_code=code, company_name=name, display_name=name,
                                   currency=currency, email=f"{code.lower()}@{domain}", billing_country=country,
                                   billing_address=f"1 Demo Street, {city}", tax_id=id_value, tax_id_type=id_type)
            db.add(cust)
            db.flush()
            db.commit()
        customers[code] = cust
        if not db.query(CustomerTaxAddress).filter(CustomerTaxAddress.organization_id == oid,
                                                   CustomerTaxAddress.customer_id == cust.id).first():
            evidence.record_address(oid, maker.id, cust.id, role=AddressRole.BILLING, country_code=country,
                                    postal_code=postal, city=city, line1="1 Demo Street")
        if id_value and not db.query(CustomerTaxId).filter(CustomerTaxId.organization_id == oid,
                                                           CustomerTaxId.customer_id == cust.id).first():
            evidence.add_tax_id(oid, maker.id, cust.id, value=id_value, id_type=id_type, country_code=country)

    # documents
    today = date.today()

    def invoice(number, cust, seller, currency, subtotal, tax, status, paid="0"):
        row = db.query(Invoice).filter(Invoice.organization_id == oid, Invoice.invoice_number == number).first()
        note(row is None, f"invoice {number} ({currency})")
        if row is not None:
            return row
        total = Decimal(subtotal) + Decimal(tax)
        row = Invoice(organization_id=oid, customer_id=cust.id, seller_entity_id=seller.id, invoice_number=number,
                      status=status, issue_date=today, due_date=today + timedelta(days=30), tax_date=today,
                      subtotal=Decimal(subtotal), tax_amount=Decimal(tax), total_amount=total,
                      paid_amount=Decimal(paid), balance_due=total - Decimal(paid), currency=currency,
                      created_by=maker.id)
        db.add(row)
        db.flush()
        db.add(InvoiceItem(organization_id=oid, invoice_id=row.id, line_number=1, description="Demo subscription",
                           quantity=Decimal("1"), unit_price=Decimal(subtotal), total=Decimal(subtotal),
                           tax_percentage=Decimal("0")))
        db.flush()
        return row

    inv_gb = invoice("DEMO-GBP-0001", customers["DEMO-GB"], gb, "GBP", "100.00", "20.00", InvoiceStatus.SENT)
    inv_in = invoice("DEMO-INR-0001", customers["DEMO-IN"], india, "INR", "10000.00", "1800.00", InvoiceStatus.PAID,
                     paid="11800.00")
    inv_kw = invoice("DEMO-KWD-0001", customers["DEMO-KW"], gb, "KWD", "123.456", "0.000", InvoiceStatus.SENT)
    db.commit()

    # a committed tax quote on the GBP invoice (UK VAT 20%), the base of its debit note's tax line
    if inv_gb.tax_quote_id is None:
        now = _now()
        gb_jur = db.query(TaxJurisdiction).filter(TaxJurisdiction.code == "GB").first()
        vat = db.query(TaxTypeDefinition).filter(TaxTypeDefinition.code == "VAT").first()
        item = db.query(InvoiceItem).filter(InvoiceItem.invoice_id == inv_gb.id).first()
        quote = TaxQuote(organization_id=oid, document_type="invoice", document_id=inv_gb.id, seller_entity_id=gb.id,
                         status=TaxQuoteStatus.COMMITTED, currency="GBP", currency_decimals=2, tax_date=today,
                         pricing_mode="exclusive", context_fingerprint="demo" * 16, document_hash="demo" * 16,
                         request_hash="demo" * 16, subtotal=Decimal("100.00"), discount_amount=Decimal("0"),
                         tax_amount=Decimal("20.00"), total_amount=Decimal("120.00"), created_by=maker.id,
                         rounding_mode=RoundingMode.HALF_UP, created_at=now, committed_at=now)
        db.add(quote)
        db.flush()
        line = TaxQuoteLine(organization_id=oid, tax_quote_id=quote.id, document_line_id=item.id, line_number=1,
                            outcome=TaxOutcome.STANDARD,
                            explanation_code="DEMO_SEED", is_tax_inclusive=False, quantity=Decimal("1"),
                            gross_unrounded=Decimal("100"), line_discount_unrounded=Decimal("0"),
                            document_discount_unrounded=Decimal("0"), taxable_base_unrounded=Decimal("100"),
                            tax_unrounded=Decimal("20"), effective_rate=Decimal("20"),
                            taxable_base=Decimal("100.00"), tax_amount=Decimal("20.00"), line_total=Decimal("120.00"))
        db.add(line)
        db.flush()
        comp = TaxQuoteComponent(organization_id=oid, tax_quote_id=quote.id, tax_quote_line_id=line.id,
                                 component_code="GB-VAT", label="UK VAT", jurisdiction_id=gb_jur.id if gb_jur else None,
                                 tax_type_id=vat.id if vat else None, rate_source="REGISTRY", rate_percent=Decimal("20"),
                                 taxable_unrounded=Decimal("100"), tax_unrounded=Decimal("20"),
                                 tax_amount=Decimal("20.00"), reporting_code="VAT-STD")
        db.add(comp)
        db.flush()
        inv_gb.tax_quote_id = quote.id
        db.commit()
        created.append("tax quote on DEMO-GBP-0001")
    else:
        existing.append("tax quote on DEMO-GBP-0001")
        # R3 follow-up 3: a database seeded before this fix has no rounding mode on the quote, which makes a
        # governed credit or debit note on the invoice refuse. Fill it in (only when it is empty).
        # (a committed quote is frozen against ORM edits, so this one local-demo repair is a Core UPDATE.)
        old_quote = db.get(TaxQuote, inv_gb.tax_quote_id)
        if old_quote is not None and old_quote.rounding_mode is None:
            db.execute(TaxQuote.__table__.update().where(TaxQuote.id == old_quote.id).values(rounding_mode=RoundingMode.HALF_UP))
            db.commit()
            db.expire_all()
            created.append("rounding mode on the DEMO-GBP-0001 tax quote")

    # payment (cleared) against the INR invoice
    pay = db.query(Payment).filter(Payment.organization_id == oid, Payment.payment_number == "DEMO-PAY-0001").first()
    note(pay is None, "payment DEMO-PAY-0001")
    if pay is None:
        db.add(Payment(organization_id=oid, customer_id=customers["DEMO-IN"].id, payment_number="DEMO-PAY-0001",
                       payment_type=PaymentType.MANUAL, status=PaymentStatus.CLEARED, amount=Decimal("11800.00"),
                       currency="INR", payment_date=today))

    # credit note on the GBP invoice
    cn = db.query(CreditNote).filter(CreditNote.organization_id == oid, CreditNote.credit_note_number == "DEMO-CN-0001").first()
    note(cn is None, "credit note DEMO-CN-0001")
    if cn is None:
        db.add(CreditNote(organization_id=oid, customer_id=customers["DEMO-GB"].id, invoice_id=inv_gb.id,
                          credit_note_number="DEMO-CN-0001", credit_note_type=CreditNoteType.PARTIAL_CREDIT,
                          status=CreditNoteStatus.ISSUED, reason="Demo goodwill credit", subtotal=Decimal("10.00"),
                          tax_amount=Decimal("2.00"), total_amount=Decimal("12.00"), remaining_amount=Decimal("12.00"),
                          currency="GBP", issue_date=today, created_by=maker.id))

    # debit note on the GBP invoice, with the tax line from the invoice's committed quote
    dn = db.query(DebitNote).filter(DebitNote.organization_id == oid, DebitNote.debit_note_number == "DEMO-DN-0001").first()
    note(dn is None, "debit note DEMO-DN-0001")
    if dn is None and inv_gb.tax_quote_id is not None:
        comp = db.query(TaxQuoteComponent).filter(TaxQuoteComponent.organization_id == oid,
                                                  TaxQuoteComponent.tax_quote_id == inv_gb.tax_quote_id).first()
        dn = DebitNote(organization_id=oid, seller_entity_id=gb.id, customer_id=customers["DEMO-GB"].id,
                       invoice_id=inv_gb.id, tax_quote_id=inv_gb.tax_quote_id, debit_note_number="DEMO-DN-0001",
                       series_code="DN", period_key=str(today.year), sequence_number=1, status=DebitNoteStatus.ISSUED,
                       reason="Demo extra usage", currency="GBP", subtotal=Decimal("50.00"), tax_amount=Decimal("10.00"),
                       total_amount=Decimal("60.00"), issue_date=today, created_by=maker.id, created_at=_now())
        db.add(dn)
        db.flush()
        db.add(DebitNoteTaxLine(organization_id=oid, debit_note_id=dn.id, invoice_id=inv_gb.id,
                                tax_quote_line_id=comp.tax_quote_line_id, tax_quote_component_id=comp.id,
                                component_code="GB-VAT", rate_percent=Decimal("20"), description="UK VAT on extra usage",
                                taxable_base=Decimal("50.00"), tax_amount=Decimal("10.00"), created_at=_now()))
    db.commit()

    # pending tenant proposals (waiting for the tenant_tax_approver)
    svc = TenantTaxService(db)
    gb_jur = db.query(TaxJurisdiction).filter(TaxJurisdiction.code == "GB").first()
    au_jur = db.query(TaxJurisdiction).filter(TaxJurisdiction.code == "AU").first()
    vat = db.query(TaxTypeDefinition).filter(TaxTypeDefinition.code == "VAT").first()
    gst = db.query(TaxTypeDefinition).filter(TaxTypeDefinition.code == "GST").first()

    reg = db.query(EntityTaxRegistration).filter(EntityTaxRegistration.organization_id == oid,
                                                 EntityTaxRegistration.seller_entity_id == gb.id).first()
    note(reg is None, "GB VAT registration")
    if reg is None:
        reg = svc.create_registration(oid, maker.id, seller_entity_id=gb.id, jurisdiction_id=gb_jur.id,
                                      tax_type_id=vat.id, registration_number="GB987654321",
                                      valid_from=today - timedelta(days=365))

    has_activation = db.query(EntityTaxActivation).filter(EntityTaxActivation.organization_id == oid).first()
    note(has_activation is None, "pending tax activation (GB VAT)")
    if has_activation is None:
        svc.propose_activation(oid, maker.id, seller_entity_id=gb.id, jurisdiction_id=gb_jur.id, tax_type_id=vat.id,
                               transaction_class=TransactionClass.B2B_SERVICES,
                               mode=TaxOperatingMode.NATIVE_RULEPACK_APPROVED, effective_from=today,
                               registration_id=reg.id)

    has_basis = db.query(EntityTaxLegalBasis).filter(EntityTaxLegalBasis.organization_id == oid).first()
    note(has_basis is None, "pending legal basis (AU GST without registration)")
    if has_basis is None:
        svc.propose_legal_basis(oid, maker.id, seller_entity_id=gb.id, jurisdiction_id=au_jur.id, tax_type_id=gst.id,
                                legal_basis="Demo: sells to Australian consumers below the registration threshold.",
                                evidence_ref="DEMO-EVIDENCE-001", valid_from=today)

    has_change = db.query(TaxRegimeChange).filter(TaxRegimeChange.organization_id == oid).first()
    note(has_change is None, "pending regime change (GB to GOVERNED)")
    if has_change is None and gb.tax_regime != EntityTaxRegime.GOVERNED:
        try:
            svc.propose_regime_change(oid, maker.id, gb.id, EntityTaxRegime.GOVERNED, "Demo: move to governed tax")
        except Exception:
            # the entity does not qualify yet: record the proposal with its real eligibility snapshot so the
            # approval screen has a pending item that shows why it cannot be approved yet
            db.rollback()
            eligibility = svc.regime_eligibility(oid, gb.id)
            db.add(TaxRegimeChange(organization_id=oid, seller_entity_id=gb.id, from_regime=gb.tax_regime.name,
                                   to_regime=EntityTaxRegime.GOVERNED.name, reason="Demo: move to governed tax",
                                   eligibility=_jsonable(eligibility), status=_proposed(), proposed_by=maker.id,
                                   created_at=_now()))
            db.commit()

    # certification enforcement settings: audit for five flags, enforce for E_INVOICE
    for flag, mode in ENFORCEMENT_MODES.items():
        key = f"tax_cert_enforce_{flag}"
        row = db.query(PlatformSetting).filter(PlatformSetting.key == key).first()
        note(row is None, f"setting {key}={mode}")
        if row is None:
            db.add(PlatformSetting(key=key, value=mode, category="tax_certification", is_public=False,
                                   description=f"Certification enforcement mode for {flag.upper()} (off | audit | enforce)."))

    # the release signatory may sign every gate G1-G8
    signatory = platform["release-signatory"]
    for gate in ReleaseGate:
        has = db.query(TaxReleaseSignatoryGate).filter(TaxReleaseSignatoryGate.user_id == signatory.id,
                                                       TaxReleaseSignatoryGate.gate == gate).first()
        if has is None:
            db.add(TaxReleaseSignatoryGate(user_id=signatory.id, gate=gate, assigned_by=platform["platform-admin"].id,
                                           assigned_at=_now()))
            created.append(f"signatory gate {gate.name} for {signatory.email}")
    db.commit()
    return {"organization_id": oid, "created": created, "existing": existing, "domain": domain,
            "emails": [u.email for u in list(tenant.values()) + list(platform.values())]}


def _jsonable(value):
    import json

    return json.loads(json.dumps(value, default=str))


def _proposed():
    from app.modules.tax.enums import TenantApprovalStatus

    return TenantApprovalStatus.PROPOSED


def run_seed(url=None, *, domain: str = DEMO_DOMAIN) -> dict:
    """Check the database first, then seed it. `url` defaults to the effective application database URL."""
    url = assert_local_database_url(url if url is not None else effective_database_url())
    os.environ.setdefault("ENVIRONMENT", "development")       # local database only: dev key derivation is acceptable
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    from app.database import Base

    # import every model so the schema is complete
    import app.main  # noqa: F401

    engine = create_engine(url)
    if url.startswith("sqlite"):
        Base.metadata.create_all(engine)                  # SQLite dev schema (PostgreSQL is owned by Alembic)
    Session = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    db = Session()
    try:
        return seed(db, domain=domain)
    finally:
        db.close()
        engine.dispose()


def main() -> None:
    result = run_seed()
    print(f"Organization id: {result['organization_id']}")
    for item in result["created"]:
        print(f"  created  {item}")
    for item in result["existing"]:
        print(f"  exists   {item}")
    print(f"\nLocal-only password for every account below: {LOCAL_DEMO_PASSWORD}")
    for email in result["emails"]:
        print(f"  {email}")
    print("\nThese accounts have no MFA yet: enrol in the app before a step-up action.")


if __name__ == "__main__":
    main()
