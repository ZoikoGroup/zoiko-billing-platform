"""P1-9: HMRC VAT and ABN Lookup adapters behind flags (default OFF), fake transports, recorded-shape fixtures."""
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from app.modules.tax import verification_services as vs
from app.modules.tax.enums import VerificationStatus as VS
from app.modules.tax.verification_runner import VerificationAttempt, service_status, verify_tax_id

FX = Path(__file__).parent / "fixtures" / "verification"
VRN, ABN_OK = "123456789", "51824753556"


def fx(name):
    return json.loads((FX / name).read_text(encoding="utf-8"))


class Transport:
    def __init__(self, status=200, body=None, exc=None):
        self.status, self.body, self.exc, self.calls = status, body, exc, []

    def __call__(self, request):
        self.calls.append(request)
        if self.exc:
            raise self.exc
        return {"status": self.status, "json": self.body}


@pytest.fixture(autouse=True)
def clean(monkeypatch):
    for name in ("HMRC_VAT_VERIFY_ENABLED", "ABN_LOOKUP_ENABLED"):
        monkeypatch.delenv(name, raising=False)
    for s in vs.SERVICES:
        vs.unregister_transport(s)
    yield
    for s in vs.SERVICES:
        vs.unregister_transport(s)


def on(monkeypatch, service, transport=None):
    monkeypatch.setenv(vs._FLAGS[service], "true")
    if transport is not None:
        vs.register_transport(service, transport)
    return transport


# ── flags and no live path ───────────────────────────────────────────────

def test_default_off_never_calls_and_is_unavailable_not_verified():
    t = Transport(body=fx("hmrc_found.json"))
    vs.register_transport(vs.HMRC, t)
    r = vs.verify_hmrc_vat(VRN)
    assert r.status == VS.UNAVAILABLE and r.code == "SERVICE_DISABLED" and t.calls == []
    assert vs.verify_abn(ABN_OK).status == VS.UNAVAILABLE


def test_flag_on_without_a_transport_is_still_unavailable(monkeypatch):
    on(monkeypatch, vs.HMRC)
    on(monkeypatch, vs.ABN)
    assert vs.verify_hmrc_vat(VRN).code == "NO_TRANSPORT" and vs.verify_abn(ABN_OK).status == VS.UNAVAILABLE


# ── HMRC ──────────────────────────────────────────────────────────────────

def test_hmrc_found_is_verified_and_gb_prefix_is_stripped(monkeypatch):
    t = on(monkeypatch, vs.HMRC, Transport(body=fx("hmrc_found.json")))
    assert vs.verify_hmrc_vat("GB 123 456 789").status == VS.VERIFIED
    assert t.calls[0]["path"].endswith("/lookup/123456789")


def test_hmrc_not_found_and_invalid_are_not_valid(monkeypatch):
    on(monkeypatch, vs.HMRC, Transport(404, fx("hmrc_not_found.json")))
    assert vs.verify_hmrc_vat(VRN).status == VS.NOT_VALID
    vs.register_transport(vs.HMRC, Transport(400, fx("hmrc_invalid.json")))
    assert vs.verify_hmrc_vat(VRN).status == VS.NOT_VALID


def test_hmrc_bad_format_is_not_valid_without_a_call(monkeypatch):
    t = on(monkeypatch, vs.HMRC, Transport(body=fx("hmrc_found.json")))
    assert vs.verify_hmrc_vat("12345").status == VS.NOT_VALID and t.calls == []


@pytest.mark.parametrize("status,exc", [(429, None), (500, None), (503, None), (None, TimeoutError())])
def test_hmrc_outage_is_unavailable_never_not_valid_or_verified(monkeypatch, status, exc):
    on(monkeypatch, vs.HMRC, Transport(status or 0, {"code": "MESSAGE_THROTTLED_OUT"}, exc))
    assert vs.verify_hmrc_vat(VRN).status == VS.UNAVAILABLE


def test_hmrc_name_mismatch_and_number_mismatch_need_review(monkeypatch):
    on(monkeypatch, vs.HMRC, Transport(body=fx("hmrc_found.json")))
    assert vs.verify_hmrc_vat(VRN, expected_name="Someone Else Ltd").status == VS.REVIEW_REQUIRED
    assert vs.verify_hmrc_vat(VRN, expected_name="example trading ltd").status == VS.VERIFIED
    vs.register_transport(vs.HMRC, Transport(body={"target": {"name": "X", "vatNumber": "999999999"}}))
    assert vs.verify_hmrc_vat(VRN).code == "NUMBER_MISMATCH"


# ── ABN ──────────────────────────────────────────────────────────────────

def test_abn_checksum():
    assert vs.check_abn(ABN_OK) and vs.check_abn("51 824 753 556") and not vs.check_abn("51824753557") and not vs.check_abn("123")


def test_abn_active_with_gst_is_verified(monkeypatch):
    on(monkeypatch, vs.ABN, Transport(body=fx("abn_active_gst.json")))
    assert vs.verify_abn("51 824 753 556").status == VS.VERIFIED


@pytest.mark.parametrize("fixture,code", [("abn_no_gst.json", "NOT_REGISTERED_FOR_GST"), ("abn_cancelled.json", "ABN_NOT_ACTIVE")])
def test_abn_conflicts_need_review(monkeypatch, fixture, code):
    on(monkeypatch, vs.ABN, Transport(body=fx(fixture)))
    r = vs.verify_abn(ABN_OK)
    assert r.status == VS.REVIEW_REQUIRED and r.code == code


def test_abn_unknown_bad_checksum_and_outage(monkeypatch):
    t = on(monkeypatch, vs.ABN, Transport(body=fx("abn_unknown.json")))
    assert vs.verify_abn(ABN_OK).status == VS.NOT_VALID
    assert vs.verify_abn("51824753557").status == VS.NOT_VALID and len(t.calls) == 1
    vs.register_transport(vs.ABN, Transport(503, None))
    assert vs.verify_abn(ABN_OK).status == VS.UNAVAILABLE
    vs.register_transport(vs.ABN, Transport(exc=ConnectionError()))
    assert vs.verify_abn(ABN_OK).status == VS.UNAVAILABLE


def test_expiry_turns_an_old_verified_into_expired():
    old = datetime.now(timezone.utc) - timedelta(days=vs.VALIDITY_DAYS + 1)
    assert vs.effective_status(VS.VERIFIED, old) == VS.EXPIRED
    assert vs.effective_status(VS.VERIFIED, datetime.now(timezone.utc)) == VS.VERIFIED
    assert vs.effective_status(VS.NOT_VALID, old) == VS.NOT_VALID


# ── recording on the tax ID and counts ───────────────────────────────

@pytest.fixture()
def tax_id(db_session):
    from tests.conftest import make_customer, make_organization
    org = make_organization(db_session, code="VER", name="Verify Org")
    cust = make_customer(db_session, org.id, code="V1")
    from app.modules.auth.models import User, UserRole
    u = User(email="v@ver.example", hashed_password="x", role=UserRole.BILLING_ADMIN, organization_id=org.id,
             first_name="V", last_name="V", is_active=True, is_verified=True)
    db_session.add(u)
    db_session.commit()
    return db_session, org, u, cust


def add_id(db, org, u, cust, value, id_type, country):
    from app.modules.tax.buyer_evidence_service import BuyerEvidenceService
    import inspect
    sig = inspect.signature(BuyerEvidenceService.add_tax_id)
    kw = {"value": value} if "value" in sig.parameters else {"value_raw": value}
    row = BuyerEvidenceService(db).add_tax_id(org.id, u.id, cust.id, id_type=id_type, country_code=country, **kw)
    db.commit()
    return row


def test_verify_records_the_outcome_and_never_the_number_in_attempts(monkeypatch, tax_id):
    db, org, u, cust = tax_id
    row = add_id(db, org, u, cust, "GB123456789", "vat", "GB")
    on(monkeypatch, vs.HMRC, Transport(body=fx("hmrc_found.json")))
    out = verify_tax_id(db, org.id, u.id, row.id)
    assert out["status"] == "VERIFIED" and out["recorded"] is True
    db.refresh(row)
    assert row.verification_status == VS.VERIFIED and row.verification_method == "HMRC_VAT"
    a = db.query(VerificationAttempt).one()
    assert "123456789" not in json.dumps([a.service, a.outcome, a.code])


def test_an_outage_never_overwrites_or_creates_a_verification(monkeypatch, tax_id):
    db, org, u, cust = tax_id
    row = add_id(db, org, u, cust, "GB123456789", "vat", "GB")
    on(monkeypatch, vs.HMRC, Transport(503, None))
    out = verify_tax_id(db, org.id, u.id, row.id)
    db.refresh(row)
    assert out["status"] == "UNAVAILABLE" and out["recorded"] is False and row.verification_status == VS.UNVERIFIED
    vs.register_transport(vs.HMRC, Transport(body=fx("hmrc_found.json")))
    verify_tax_id(db, org.id, u.id, row.id)
    vs.register_transport(vs.HMRC, Transport(503, None))
    verify_tax_id(db, org.id, u.id, row.id)
    db.refresh(row)
    assert row.verification_status == VS.VERIFIED                    # the earlier result stands


def test_another_organizations_tax_id_is_not_found(monkeypatch, tax_id):
    from app.core.exceptions import NotFoundException
    from tests.conftest import make_organization
    db, org, u, cust = tax_id
    row = add_id(db, org, u, cust, "GB123456789", "vat", "GB")
    other = make_organization(db, code="VER2", name="Other")
    with pytest.raises(NotFoundException):
        verify_tax_id(db, other.id, u.id, row.id)


def test_status_view_is_counts_only(monkeypatch, tax_id):
    db, org, u, cust = tax_id
    row = add_id(db, org, u, cust, "GB123456789", "vat", "GB")
    on(monkeypatch, vs.HMRC, Transport(404, fx("hmrc_not_found.json")))
    verify_tax_id(db, org.id, u.id, row.id)
    st = service_status(db)
    hm = next(s for s in st["services"] if s["service"] == "hmrc_vat")
    abn = next(s for s in st["services"] if s["service"] == "abn_lookup")
    assert hm["enabled"] is True and hm["transport_configured"] is True and hm["attempts"] == 1
    assert hm["by_outcome"] == {"NOT_VALID": 1} and abn["enabled"] is False and abn["attempts"] == 0
    text = json.dumps(st)
    assert "organization" not in text and "123456789" not in text
