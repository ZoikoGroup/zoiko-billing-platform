"""The downloadable customer CSV template ends with "# Field: note" lines. They
must never become customers, through either import path."""

import io

from app.modules.billing.models import BillingCustomer
from app.modules.billing.services.customer_import_service import CustomerImportService
from app.modules.billing.services.customer_service import CustomerService
from tests.conftest import make_organization


class _Upload(io.BytesIO):
    pass


def test_downloaded_template_round_trips_without_creating_instruction_customers(db_session):
    org = make_organization(db_session, code="IMPT")
    template, _ = CustomerImportService(db_session).generate_template("csv")
    assert b"# Tags: Optional" in template                       # the instruction lines are really in the file
    headers, rows = __import__("app.modules.billing.services.customer_import_service", fromlist=["_parse_csv"])._parse_csv(template)
    assert len(rows) == 3                                        # only the example customers (AU, UK, IN)
    assert not any(str(v).startswith("#") for r in rows for v in r.values())


def test_legacy_file_import_path_skips_instruction_lines(db_session):
    from app.modules.commercial.enums import EntitlementValueType
    from tests.test_commercial_entitlements import _org_with_active_subscription, _plan_with_entitlement

    plan, _ = _plan_with_entitlement(db_session, "IMPLPKG", "billing.customer.max", None,
                                     value_type=EntitlementValueType.INTEGER)
    org, _, _ = _org_with_active_subscription(db_session, "IMPLORG", plan)
    nl = chr(10)
    csv_text = nl.join([
        "customer_code,company_name,email",
        "C1,Acme Corp,billing@acme.test",
        "# Tags: Optional. JSON object,e.g. {\"priority\":\"high\"},",
        "# Tax ID Type: Optional.,,",
    ])
    result = CustomerService(db_session).import_customers(org.id, 1, [io.BytesIO(csv_text.encode("utf-8"))])
    names = [c.company_name for c in db_session.query(BillingCustomer).filter_by(organization_id=org.id).all()]
    assert names == ["Acme Corp"]                      # the two "# ..." lines were not imported
    assert result["imported"] == 1 and result["skipped"] == 0
