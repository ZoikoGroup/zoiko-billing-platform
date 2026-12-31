"""Country and state of a registration (UX decision 6, 15 Dec 2026): derived from the jurisdiction, backfilled without
guessing, and never able to change a tax result."""
import json
from datetime import date

import pytest
from sqlalchemy import text

from app.core.exceptions import BadRequestException
from app.modules.tax.models import EntityTaxRegistration
from app.modules.tax.registration_geo import BACKFILL_SQL, REVIEW, geo_of
from app.modules.tax.registry_models import TaxJurisdiction
from app.modules.tax.tenant_tax_service import TenantTaxService, view_registration
from tests.test_tax_phase2_policy import _complete_invoice, registration, w  # noqa: F401
from app.modules.tax.context_builder import build_tax_context


def _add(db, **kw):
    j = TaxJurisdiction(**kw)
    db.add(j)
    db.flush()
    return j


def test_geo_of_splits_country_and_full_iso_3166_2():
    assert geo_of(TaxJurisdiction(code="GB", name="UK", level="country", country_code="GB")) == ("GB", None)
    assert geo_of(TaxJurisdiction(code="CA-ON", name="Ontario", level="country", country_code="ca", subdivision_code="on")) == ("CA", "CA-ON")
    assert geo_of(TaxJurisdiction(code="EU", name="EU", level="country", country_code=None)) == (None, None)


def test_new_registration_records_country_and_state_from_its_jurisdiction(w):
    reg = registration(w)
    assert (reg.country_code, reg.subdivision_code, reg.geo_review) == ("GB", None, None)
    view = view_registration(reg)
    assert (view["country_code"], view["subdivision_code"], view["geo_review"]) == ("GB", None, None)


def test_a_registration_can_be_recorded_by_country_and_state_and_finds_the_same_jurisdiction(w):
    db = w["db"]
    ontario = _add(db, code="CA-ON", name="Ontario", level="country", country_code="CA", subdivision_code="ON")
    svc = TenantTaxService(db)
    by_id = svc.create_registration(w["org"].id, w["proposer"].id, seller_entity_id=w["entity"].id, jurisdiction_id=ontario.id,
                                    tax_type_id=w["vat"].id, registration_number="111", valid_from=date(2020, 1, 1))
    by_geo = svc.create_registration(w["org"].id, w["proposer"].id, seller_entity_id=w["entity"].id, country_code="CA",
                                     subdivision_code="CA-ON", tax_type_id=w["vat"].id, registration_number="111",
                                     valid_from=date(2020, 1, 1))
    assert by_id.jurisdiction_id == by_geo.jurisdiction_id == ontario.id
    assert (by_geo.country_code, by_geo.subdivision_code) == ("CA", "CA-ON")
    country_only = svc.create_registration(w["org"].id, w["proposer"].id, seller_entity_id=w["entity"].id, country_code="GB",
                                           tax_type_id=w["vat"].id, registration_number="GB980780684", valid_from=date(2020, 1, 1))
    assert country_only.jurisdiction_id == w["gb"].id


@pytest.mark.parametrize("kw,fragment", [
    ({"country_code": "FR"}, "not set up in the tax reference data"),
    ({"country_code": "GB", "subdivision_code": "GB-ENG"}, "not set up in the tax reference data"),
    ({"country_code": "GB", "subdivision_code": "FR-75"}, "does not belong"),
    ({}, "Choose a country"),
    ({"jurisdiction_id": 1, "country_code": "FR"}, "do not match"),
])
def test_unknown_or_mismatched_places_are_refused_in_plain_words(w, kw, fragment):
    kw = dict(kw)
    if kw.get("jurisdiction_id") == 1:
        kw["jurisdiction_id"] = w["gb"].id
    with pytest.raises(BadRequestException) as err:
        TenantTaxService(w["db"]).create_registration(
            w["org"].id, w["proposer"].id, seller_entity_id=w["entity"].id, tax_type_id=w["vat"].id,
            registration_number="333", valid_from=date(2020, 1, 1), **kw)
    assert fragment in str(err.value.detail if hasattr(err.value, "detail") else err.value)


def test_backfill_derives_country_and_state_and_lists_the_unmappable_for_review(w):
    db = w["db"]
    ontario = _add(db, code="CA-ON", name="Ontario", level="country", country_code="CA", subdivision_code="ON")
    eu = _add(db, code="EU", name="European Union", level="country", country_code=None)
    svc = TenantTaxService(db)
    for jur in (w["gb"], ontario, eu):
        svc.create_registration(w["org"].id, w["proposer"].id, seller_entity_id=w["entity"].id, jurisdiction_id=jur.id,
                                tax_type_id=w["vat"].id, registration_number="GB980780684", valid_from=date(2020, 1, 1))
    # as they were before the migration: no new columns filled
    db.execute(text("UPDATE entity_tax_registrations SET country_code = NULL, subdivision_code = NULL, geo_review = NULL"))
    for statement in BACKFILL_SQL:
        db.execute(text(statement))
    db.expire_all()
    got = {r.jurisdiction.code: (r.country_code, r.subdivision_code, r.geo_review) for r in db.query(EntityTaxRegistration)}
    assert got == {"GB": ("GB", None, None), "CA-ON": ("CA", "CA-ON", None), "EU": (None, None, REVIEW)}
    again = {r.id: r.country_code for r in db.query(EntityTaxRegistration)}
    for statement in BACKFILL_SQL:                       # running it twice changes nothing
        db.execute(text(statement))
    db.expire_all()
    assert {r.id: r.country_code for r in db.query(EntityTaxRegistration)} == again


def test_tax_context_is_byte_identical_before_and_after_the_backfill(w):
    invoice, *_ = _complete_invoice(w)
    db, org = w["db"], w["org"]
    dump = lambda: json.dumps(build_tax_context(db, org.id, "invoice", invoice.id), sort_keys=True, default=str)  # noqa: E731
    after = dump()
    db.execute(text("UPDATE entity_tax_registrations SET country_code = NULL, subdivision_code = NULL, geo_review = NULL"))
    db.expire_all()
    before = dump()                                                      # the state before the migration
    for statement in BACKFILL_SQL:
        db.execute(text(statement))
    db.expire_all()
    assert dump() == before == after
    db.execute(text("UPDATE entity_tax_registrations SET geo_review = 'needs_review'"))
    db.expire_all()
    assert dump() == before                                              # even a row marked for review calculates the same
