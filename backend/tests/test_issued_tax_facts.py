"""Part 3 (14 Dec): issued_tax_facts(document) returns the stored, immutable tax facts for downstream accounting
export. It never recomputes: the output is byte-identical before and after a rate or rule-pack change, a legacy
document returns what it has and marks the rest NOT_RECORDED, and every amount is an exact decimal string."""
import json
from datetime import date
from decimal import Decimal

from app.modules.billing.models import InvoiceStatus
from app.modules.tax.governed_credit_service import GovernedCreditService
from app.modules.tax.governed_debit_service import GovernedDebitService
from app.modules.tax.issued_tax_facts import NOT_RECORDED, SCHEMA, issued_tax_facts
from tests.conftest import make_customer, make_invoice, make_organization
from tests.test_tax_phase3a_governed import (  # noqa: F401  (fixture and helpers)
    NOW, buyer, draft, finalize, quote, registry_rate, w,
)
import pytest

pytestmark = pytest.mark.usefixtures("fixed_fx_rate")


def _canon(facts):
    return json.dumps(facts, sort_keys=True, separators=(",", ":"))


def _issued(w, code="ITF"):
    inv = draft(w, [(w["svc_product"], 100, 1, False)], customer=buyer(w, verified=False, code=code))
    quote(w, inv)
    return finalize(w, inv)


def _walk(value):
    if isinstance(value, dict):
        for v in value.values():
            yield from _walk(v)
    elif isinstance(value, list):
        for v in value:
            yield from _walk(v)
    else:
        yield value


def test_an_issued_invoice_exposes_every_required_fact_per_line_and_component(w):
    inv = _issued(w)
    facts = issued_tax_facts(inv)
    assert facts["schema"] == SCHEMA
    head = facts["document"]
    assert head["type"] == "invoice" and head["number"] == inv.invoice_number and head["currency"] == "GBP"
    assert head["seller_entity_id"] == w["entity"].id and head["original_document"] is None
    assert head["tax_point_date"] != NOT_RECORDED and head["service_period"] == NOT_RECORDED
    assert facts["rounding"]["rule"] != NOT_RECORDED and facts["rounding"]["mode"] != NOT_RECORDED
    assert facts["totals"] == {"net": "100.00", "tax": "20.00", "gross": "120.00"}
    (line,) = facts["lines"]
    assert line["taxable_base"] == "100.00" and line["tax_amount"] == "20.00"
    assert line["treatment"]["outcome"] and line["treatment"]["explanation_code"]
    (comp,) = line["components"]
    assert comp["component_id"].startswith("tqc_") and comp["component_code"] and comp["jurisdiction"] != NOT_RECORDED
    assert comp["rate"] == "0.2" and comp["amount"] == "20.00" and comp["taxable_base"] is not None
    assert comp["treatment"]["reverse_charge"] is False
    assert comp["statutory_fx"]["status"] in ("NOT_REQUIRED", "RECORDED", NOT_RECORDED)
    assert not any(isinstance(v, float) for v in _walk(facts))


def test_the_output_is_byte_identical_after_a_rate_change(w):
    inv = _issued(w, "ITFR")
    before = _canon(issued_tax_facts(inv))
    w["rate"].status = "SUPERSEDED"
    w["rate"].superseded_at = NOW
    registry_rate(w["db"], w["component"], "25", date(2011, 1, 4))
    w["db"].commit()
    w["db"].expire_all()
    assert _canon(issued_tax_facts(inv)) == before


def test_the_output_is_byte_identical_after_the_rule_pack_is_retired(w):
    from app.modules.tax.policy_models import TaxRulePackVersion

    inv = _issued(w, "ITFP")
    before = _canon(issued_tax_facts(inv))
    for row in w["db"].query(TaxRulePackVersion).all():
        row.notes = "changed after issue"
    w["db"].commit()
    w["db"].expire_all()
    assert _canon(issued_tax_facts(inv)) == before


def test_a_credit_note_references_the_original_and_carries_its_own_component_amounts(w):
    inv = _issued(w, "ITFC")
    note = GovernedCreditService(w["db"]).create(w["org"].id, w["maker"].id, inv.id,
                                                 lines=[{"invoice_item_id": inv.items[0].id}])
    facts = issued_tax_facts(note)
    assert facts["document"]["type"] == "credit_note"
    assert facts["document"]["original_document"] == {"type": "invoice", "id": f"inv_{inv.id}", "number": inv.invoice_number}
    (comp,) = facts["lines"][0]["components"]
    assert comp["direction"] == "CREDIT" and comp["amount"] == "-20.00" and comp["taxable_base"] == "-100.00"  # signed reversal, as stored
    original = issued_tax_facts(inv)["lines"][0]["components"][0]
    assert comp["original_component_id"] == original["component_id"]


def test_a_debit_note_references_the_original(w):
    inv = _issued(w, "ITFD")
    note = GovernedDebitService(w["db"]).create(
        w["org"].id, w["maker"].id, inv.id, lines=[{"invoice_item_id": inv.items[0].id, "net_amount": Decimal("50.00")}],
        reason="Extra usage", issue_date=date.today())
    facts = issued_tax_facts(note)
    assert facts["document"]["type"] == "debit_note" and facts["document"]["original_document"]["number"] == inv.invoice_number
    (comp,) = facts["lines"][0]["components"]
    assert comp["direction"] == "DEBIT" and comp["amount"] == "10.00" and comp["taxable_base"] == "50.00"


def test_a_legacy_document_returns_what_it_has_and_marks_the_rest_not_recorded(db_session):
    org = make_organization(db_session, code="ITFL", name="Legacy")
    customer = make_customer(db_session, org.id)
    inv = make_invoice(db_session, org.id, customer.id, status=InvoiceStatus.SENT, currency="USD", invoice_number="L-1")
    db_session.commit()
    facts = issued_tax_facts(inv)
    assert facts["snapshot"] == {"tax_quote_id": NOT_RECORDED}
    assert facts["rounding"] == {"rule": NOT_RECORDED, "mode": NOT_RECORDED, "currency_decimals": NOT_RECORDED}
    assert facts["document"]["seller_entity_id"] == NOT_RECORDED and facts["document"]["tax_point_date"] == NOT_RECORDED
    assert facts["document"]["number"] == "L-1" and facts["lines"] == []


def test_a_foreign_object_is_refused():
    import pytest

    with pytest.raises(TypeError):
        issued_tax_facts(object())
