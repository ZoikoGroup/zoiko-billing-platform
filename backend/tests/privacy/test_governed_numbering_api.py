"""E02-MODEL numbering API: org admin only, audited, tenant-scoped (decided 9 Dec)."""
from app.modules.billing.services import document_numbering as dn
from tests.conftest import make_organization
from tests.test_tax_phase3a_governed import build_world


def test_numbering_api_is_org_admin_only_audited_and_tenant_scoped(db_session, client_for):
    w = build_world(db_session, org_code="GNMA")
    from app.modules.auth.models import UserRole
    from tests.test_tax_phase3a_governed import _user

    admin = _user(db_session, "admin@gnum.example", UserRole.ORG_ADMIN, w["org"].id)
    other_org = make_organization(db_session, code="GNUMO", name="Other")
    stranger = _user(db_session, "admin@gnumo.example", UserRole.ORG_ADMIN, other_org.id)
    url = f"/api/v1/tax/legal-entities/{w['entity'].id}/numbering"
    assert client_for(w["maker"]).get(url).status_code == 403                      # billing admin may not
    assert client_for(stranger).get(url).status_code == 404
    assert client_for(stranger).put(url, json={"invoice_series_code": "ZZ"}).status_code == 404
    r = client_for(admin).put(url, json={"invoice_series_code": "ab", "numbering_period": dn.PERIOD_CALENDAR_YEAR})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["invoice_series_code"] == "AB" and body["confirmation"] == "PENDING_TAX_LEAD_CONFIRMATION"
    assert client_for(admin).put(url, json={"numbering_period": "WEEKLY"}).status_code == 400
    from app.modules.billing.models import BillingAuditLog
    assert db_session.query(BillingAuditLog).filter(BillingAuditLog.entity_type == "SellerLegalEntity",
                                                    BillingAuditLog.entity_id == w["entity"].id).count() >= 1
