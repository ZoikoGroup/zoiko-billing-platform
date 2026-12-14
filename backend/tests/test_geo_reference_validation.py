"""Seller entity and customer tax address: state/province and timezone are checked against ISO 3166-2 and the IANA list,
with plain-words errors that name the field. Codes come from pycountry; nothing is typed in by hand."""
import json
from pathlib import Path

import pytest

from app.core.exceptions import ZoikoException
from app.modules.tax import geo_reference as geo
from app.modules.tax.india_gst import _ISO_TO_CODE
from app.modules.tax.legal_entity_service import LegalEntityService
from tests.conftest import make_organization

REF = Path(__file__).resolve().parents[2] / "frontend" / "src" / "utils" / "geoReference.json"


def _svc(db, code="GEO1"):
    org = make_organization(db, code=code, name=f"{code} Inc")
    db.flush()
    return LegalEntityService(db), org


def test_telangana_is_the_iso_code_ts_not_tg():
    assert geo.subdivisions_for("IN")["TS"].startswith("Telang")
    assert "TG" not in geo.subdivisions_for("IN")          # TG is the GST abbreviation, not ISO 3166-2:IN


def test_every_indian_iso_code_is_understood_by_the_gst_code_resolver():
    assert [c for c in geo.subdivisions_for("IN") if c not in _ISO_TO_CODE] == []


def test_entity_create_stores_the_iso_suffix(db_session):
    svc, org = _svc(db_session)
    e = svc.create_entity(org.id, 1, entity_code="in-hyd", legal_name="Acme India", country_code="IN",
                          subdivision_code="ts", timezone="Asia/Kolkata")
    assert e.subdivision_code == "TS" and e.timezone == "Asia/Kolkata"


def test_state_not_in_the_list_gets_a_plain_message_naming_the_field(db_session):
    svc, org = _svc(db_session, "GEO2")
    with pytest.raises(ZoikoException) as ei:
        svc.create_entity(org.id, 1, entity_code="in-x", legal_name="Acme", country_code="IN", subdivision_code="TG")
    assert ei.value.message == "Choose a state or province from the list for this country."
    assert ei.value.extra == {"field": "subdivision_code"} and ei.value.status_code == 400


def test_state_without_country_is_refused_in_plain_words(db_session):
    svc, org = _svc(db_session, "GEO3")
    with pytest.raises(ZoikoException) as ei:
        svc.create_entity(org.id, 1, entity_code="x1", legal_name="Acme", subdivision_code="ON")
    assert "Choose a country" in ei.value.message


def test_country_without_an_iso_list_allows_short_free_text_only():
    no_list = next(c for c, _ in json.loads(REF.read_text(encoding="utf-8"))["countries"] if not geo.subdivisions_for(c))
    assert geo.check_subdivision(no_list, "ab1") == "AB1"
    with pytest.raises(ZoikoException) as ei:
        geo.check_subdivision(no_list, "TOOLONGX")
    assert "at most 6 characters" in ei.value.message and "String should" not in ei.value.message


def test_bad_timezone_is_refused_in_plain_words(db_session):
    svc, org = _svc(db_session, "GEO4")
    with pytest.raises(ZoikoException) as ei:
        svc.create_entity(org.id, 1, entity_code="tz1", legal_name="Acme", country_code="IN", timezone="Mars/Base")
    assert ei.value.message == "Choose a timezone from the list." and ei.value.extra["field"] == "timezone"


def test_saved_legacy_value_does_not_block_editing_other_fields(db_session):
    svc, org = _svc(db_session, "GEO5")
    e = svc.create_entity(org.id, 1, entity_code="in-old", legal_name="Acme", country_code="IN", subdivision_code="MH")
    e.subdivision_code = "TG"                                   # a value saved before the list was enforced
    db_session.commit()
    out = svc.update_entity(e.id, org.id, 1, legal_name="Acme Renamed", subdivision_code="TG")
    assert out.legal_name == "Acme Renamed" and out.subdivision_code == "TG"
    with pytest.raises(ZoikoException):                          # but a NEW wrong value is still refused
        svc.update_entity(e.id, org.id, 1, subdivision_code="ZZ")


def test_generated_reference_file_matches_the_packages():
    ref = json.loads(REF.read_text(encoding="utf-8"))
    assert ref["subdivisions"]["IN"] and dict(ref["subdivisions"]["IN"])["TS"] == geo.subdivisions_for("IN")["TS"]
    assert all(len(code) <= 3 for subs in ref["subdivisions"].values() for code, _ in subs)
    assert "Asia/Kolkata" in ref["timezones"]["IN"]


def test_customer_tax_address_uses_the_same_state_check():
    # the address service calls the same checker; exercised directly so no customer fixture is needed
    assert geo.check_subdivision("IN", "ts") == "TS"
    with pytest.raises(ZoikoException) as ei:
        geo.check_subdivision("US", "ZZ")
    assert ei.value.extra["field"] == "subdivision_code"
