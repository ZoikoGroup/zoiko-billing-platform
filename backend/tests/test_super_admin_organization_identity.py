"""Super-admin Organization Identity card: GET /organizations/{id}.

Tenants usually enter their company identity in Billing Settings (the
BillingConfiguration row) or on the default tax legal entity, never on the
Organization row -- so the super-admin card showed "—" for display name, legal
name, postal code, registration number and tax number. The read now falls
back to those stores, keeps the Organization column authoritative when set,
and never returns a full tax / encrypted registration identifier.
"""
from types import SimpleNamespace

from app.modules.billing.models import BillingConfiguration
from app.modules.organizations.router import get_organization
from app.modules.tax.models import SellerLegalEntity
from tests.conftest import make_organization

SUPER = SimpleNamespace(id=1, role="super_admin")


def _org(db, code, country="India"):
    org = make_organization(db, code=code, name=f"{code} Org")
    org.country = country
    org.currency = "INR"
    db.flush()
    return org


def test_empty_org_columns_fall_back_to_billing_configuration(db_session):
    org = _org(db_session, "TCS")
    db_session.add(BillingConfiguration(
        organization_id=org.id,
        company_name="Tata Consultancy Services",
        postal_code="400001",
        address_line1="Nirmal Building",
        city="Mumbai",
        business_registration_number="L22210MH1995PLC084781",
        gst_number="27AAACT2727Q1ZW",
        pan_number="AAACT2727Q",
    ))
    db_session.commit()

    out = get_organization(organization_id=org.id, current_user=SUPER, db=db_session)

    assert out.display_name == "Tata Consultancy Services"
    assert out.legal_name == "Tata Consultancy Services"
    assert out.postal_code == "400001"
    assert out.address == "Nirmal Building"
    assert out.city == "Mumbai"
    # Encrypted identifiers come back masked (last 4 only), never in full.
    assert out.registration_number == "••••4781"
    assert out.tax_no == "••••Q1ZW"          # India: GSTIN preferred over PAN
    assert out.tax_no_label == "GSTIN"
    dumped = out.model_dump_json()
    assert "27AAACT2727Q1ZW" not in dumped
    assert "L22210MH1995PLC084781" not in dumped
    assert "AAACT2727Q" not in dumped


def test_organization_columns_win_over_fallbacks(db_session):
    org = _org(db_session, "OWN")
    org.display_name = "Own Display"
    org.legal_name = "Own Legal Ltd"
    org.postal_code = "110001"
    org.registration_number = "REG-OWN-1"
    org.tax_no = "07AAAAA0000A1Z5"
    db_session.add(BillingConfiguration(
        organization_id=org.id, company_name="Billing Name", postal_code="999999",
        business_registration_number="REG-BILLING", tax_number="GENERIC-TAX-9999",
        tax_id_label="GSTIN",
    ))
    db_session.commit()

    out = get_organization(organization_id=org.id, current_user=SUPER, db=db_session)

    assert out.display_name == "Own Display"
    assert out.legal_name == "Own Legal Ltd"
    assert out.postal_code == "110001"
    assert out.registration_number == "REG-OWN-1"
    assert out.tax_no == "••••A1Z5"
    assert out.tax_no_label == "GSTIN"


def test_legal_entity_supplies_legal_name_and_vat_country_label(db_session):
    org = _org(db_session, "UKCO", country="United Kingdom")
    db_session.add(SellerLegalEntity(
        organization_id=org.id, entity_code="PRIMARY", legal_name="UK Co Limited",
        display_name="UK Co", is_default=True, is_active=True,
    ))
    db_session.add(BillingConfiguration(
        organization_id=org.id, company_name="UK Co Trading", vat_number="GB123456789",
        tin_number="TIN-0000",
    ))
    db_session.commit()

    out = get_organization(organization_id=org.id, current_user=SUPER, db=db_session)

    assert out.legal_name == "UK Co Limited"
    assert out.display_name == "UK Co"
    assert out.tax_no == "••••6789"          # VAT country: VAT number preferred
    assert out.tax_no_label == "VAT number"


def test_nothing_anywhere_stays_empty_and_read_writes_nothing(db_session):
    org = _org(db_session, "BARE", country="Atlantis")
    db_session.commit()

    out = get_organization(organization_id=org.id, current_user=SUPER, db=db_session)

    assert out.display_name is None and out.legal_name is None
    assert out.postal_code is None and out.registration_number is None
    assert out.tax_no is None and out.tax_no_label is None
    # A read must not seed a billing configuration or legal entity.
    assert db_session.query(BillingConfiguration).filter_by(organization_id=org.id).count() == 0
    assert db_session.query(SellerLegalEntity).filter_by(organization_id=org.id).count() == 0
