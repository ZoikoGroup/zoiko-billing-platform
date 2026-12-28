"""UK pilot: a tax code goes from the staff Tax codes tab to a 20% UK SaaS invoice line, through the real endpoints.

Staff: draft a set -> add a code -> validate -> submit -> inbox -> a different Tax Publisher approves and publishes.
Tenant: only published codes are listed; a product is mapped to the code (two people); UK rule pack v3 charges 20%.
"""
from decimal import Decimal

import pytest

from app.config import settings
from app.modules.billing.models import Product
from app.modules.tax.enums import TaxQuoteStatus
from tests.test_uk_b5_digital_pack import q, v3, w  # noqa: F401 (fixtures)

BASE = "/api/v1/super-admin/tax-registry"
TENANT = "/api/v1/tax"
WHY = "Checked against VAT Notice 741A"
#: The values the pilot enters (docs and the report quote these).
PILOT = {"code": "DIG-STD", "name": "Digital services (SaaS), standard rate", "supply_category": "digital",
         "registry_product_scope": "GENERAL"}


def _codes(body):
    return {c["code"] for c in body["items"]}


def test_a_pilot_code_from_the_staff_tab_charges_20_percent_on_a_uk_saas_line(v3, client_for, monkeypatch):  # noqa: F811
    monkeypatch.setattr(settings, "TAX_REGISTRY_STEP_UP_REQUIRED", False)
    world, db = v3, v3["db"]
    reviewer, publisher = world["reviewer"], world["publisher"]

    # The reviewer drafts: the published codes are copied, the version is the next number.
    c = client_for(reviewer)
    res = c.post(f"{BASE}/tax-code-sets", json={"code": "ZB-TC", "notes": "UK pilot"})
    assert res.status_code == 201, res.text
    draft = res.json()
    assert draft["status"] == "PENDING_REVIEW" and draft["created_by_user_id"] == reviewer.id
    assert "DIG" in {x["code"] for x in draft["codes"]}
    url = f"{BASE}/tax-code-sets/{draft['id']}"
    res = c.put(f"{url}/codes", json=PILOT)
    assert res.status_code == 200, res.text
    row = next(x for x in res.json()["codes"] if x["code"] == "DIG-STD")
    assert (row["supply_category"], row["registry_product_scope"]) == ("DIGITAL", "GENERAL")
    assert c.post(f"{url}/validate").json()["status"] == "VALIDATED"
    assert c.post(f"{url}/submit", json={}).status_code == 400                         # a reason is required
    sent = c.post(f"{url}/submit", json={"reason": "UK pilot code"}).json()
    assert sent["status"] == "IN_APPROVAL" and sent["maker_user_id"] == reviewer.id and sent["submitted_at"]
    assert c.put(f"{url}/codes", json=PILOT).status_code >= 400                        # frozen once submitted
    assert c.post(f"{url}/approve", json={"reason": WHY}).status_code == 403           # the maker's role can't approve

    # Not published yet: tenants do not see it.
    assert "DIG-STD" not in _codes(client_for(world["maker"]).get(f"{TENANT}/tax-codes").json())

    c = client_for(publisher)
    item = next(i for i in c.get(f"{BASE}/approvals-inbox", params={"kind": "tax_code_set"}).json()["items"]
                if i["id"] == draft["id"])
    assert item["can_approve"] is True and item["submitted_by"] == reviewer.id
    done = c.post(f"{url}/approve", json={"reason": WHY}).json()
    assert done["status"] == "APPROVED" and done["checker_user_id"] == publisher.id and done["approved_at"]
    assert c.post(f"{url}/publish", json={"reason": WHY}).json()["status"] == "ACTIVE"

    # The tenant maps a SaaS product; a different person approves it.
    c = client_for(world["maker"])
    listed = c.get(f"{TENANT}/tax-codes").json()
    assert "DIG-STD" in _codes(listed)
    assert _codes(c.get(f"{TENANT}/country-setup/tax-codes").json()) == _codes(listed)
    saas = Product(organization_id=world["org"].id, name="SaaS plan", code="SAAS1", default_price=Decimal("100"))
    db.add(saas)
    db.commit()
    code_id = next(x["id"] for x in listed["items"] if x["code"] == "DIG-STD")
    res = c.post(f"{TENANT}/product-classifications", json={"product_id": saas.id, "tax_code_id": code_id})
    assert res.status_code == 201, res.text
    res = client_for(world["checker"]).post(f"{TENANT}/product-classifications/{res.json()['id']}/approve", json={"reason": "checked and agreed"})
    assert res.status_code == 200, res.text

    quoted = q(world, saas, buyer_=world["gb_business"])
    assert quoted.status == TaxQuoteStatus.QUOTED, (quoted.refusal_code, quoted.refusal_reason)
    assert quoted.engine_version == "3" and quoted.tax_amount == Decimal("20.00")
    assert quoted.lines[0].components[0].rate_percent == Decimal("20")
    # Products mapped to the previous published set keep working.
    assert q(world, world["DIG"], buyer_=world["gb_business"]).tax_amount == Decimal("20.00")


def test_a_publisher_who_drafted_the_set_cannot_approve_it(w, client_for, monkeypatch):  # noqa: F811
    monkeypatch.setattr(settings, "TAX_REGISTRY_STEP_UP_REQUIRED", False)
    from app.modules.tax.policy_service import TaxCodeSetService

    svc = TaxCodeSetService(w["db"])
    row = svc.draft(actor_id=w["publisher"].id)
    svc.validate(actor_id=w["reviewer"].id, version_id=row.id)
    svc.submit(actor_id=w["reviewer"].id, version_id=row.id, reason="drafted by the publisher")
    w["db"].commit()
    res = client_for(w["publisher"]).post(f"{BASE}/tax-code-sets/{row.id}/approve", json={"reason": WHY})
    assert res.status_code >= 400 and "different person" in res.json()["message"]
