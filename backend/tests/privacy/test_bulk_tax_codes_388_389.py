"""Items 388 and 389: Set up a country sends the tax codes as one request, and the Finance Approver decides chosen products.
Local test database, made-up data."""
from app.modules.billing.models import BillingAuditLog
from app.modules.tax import finance_approvals_inbox as inbox, product_tax_codes
from app.modules.tax.enums import TenantApprovalStatus as S
from app.modules.tax.models import ProductTaxClassification as PTC
from tests.privacy.test_less_manual_work_203_235 import WHY
from tests.privacy.test_smart_round2_247_258 import APPROVE, TAX, _codes, build_world_other, shop  # noqa: F401

KEYS = ("saas", "cloud", "voip", "chair")


def _send(client, s, keys=KEYS, **more):
    code = _codes(s["db"])["DIG"]
    return client.post(f"{TAX}/country-setup/products", json={"items": [{"product_id": s[k].id, "tax_code_id": code} for k in keys], **more})


def _card(s):
    return next(i for i in inbox.collect(s["db"], s["org"].id) if i["type"] == "product_tax_codes")


def _logged(s, status):
    return [a for a in s["db"].query(BillingAuditLog).filter(BillingAuditLog.entity_type == "ProductTaxClassification",
                                                             BillingAuditLog.actor_id == s["checker"].id) if (a.new_values or {}).get("status") == status]


def _status(s, key):
    s["db"].expire_all()
    return s["db"].query(PTC).filter(PTC.product_id == s[key].id).order_by(PTC.id.desc()).first()


def test_388_set_up_a_country_sends_one_request_with_the_company_name(shop, client_for):  # noqa: F811
    r = _send(client_for(shop["maker"]), shop, seller_entity_id=shop["uk"].id)
    assert r.status_code == 200, r.text
    assert r.json()["sent"] == 4 and r.json()["batch_id"]
    cards = [i for i in inbox.collect(shop["db"], shop["org"].id) if i["type"] in ("product_tax_codes", "product_classification")]
    assert len(cards) == 1
    name = shop["uk"].display_name or shop["uk"].legal_name
    assert cards[0]["title"] == f"Tax codes for 4 products: {name}" and cards[0]["summary"] == "4 × DIG"
    assert {(x["product"], x["sku"]) for x in cards[0]["lines"]} >= {("SaaS plan", "SAAS"), ("Office chair", "CHAIR")}
    assert "step=6" in cards[0]["next_link"] and f"entity={shop['uk'].id}" in cards[0]["next_link"]


def test_388_another_organizations_company_is_not_found_and_nothing_is_sent(shop, client_for, db_session):  # noqa: F811
    from app.modules.tax.models import SellerLegalEntity

    other = build_world_other(db_session)
    theirs = SellerLegalEntity(organization_id=other["org"].id, entity_code="X1", legal_name="Other Ltd", country_code="GB")
    db_session.add(theirs)
    db_session.commit()
    assert _send(client_for(shop["maker"]), shop, seller_entity_id=theirs.id).status_code == 404
    assert db_session.query(PTC).filter(PTC.status == S.PROPOSED).count() == 0


def test_389_chosen_products_are_decided_and_the_others_keep_waiting(shop, client_for):  # noqa: F811
    batch = _send(client_for(shop["maker"]), shop).json()["batch_id"]
    card = _card(shop)
    line = {x["sku"]: x["id"] for x in card["lines"]}
    checker = client_for(shop["checker"])
    r = checker.post(f"{APPROVE}/{batch}/approve", json={"reason": WHY, "version": card["version"], "lines": [line["SAAS"], line["CLOUD"]]})
    assert r.status_code == 200, r.text
    assert (r.json()["decided"], r.json()["failed"], r.json()["waiting"]) == (2, [], 2)
    for key in ("saas", "cloud"):
        row = _status(shop, key)
        assert (row.status, row.approved_by, row.decision_reason) == (S.APPROVED, shop["checker"].id, WHY)
    logged = [a for a in _logged(shop, "APPROVED") if a.new_values["product_id"] in (shop["saas"].id, shop["cloud"].id)]
    assert len(logged) == 2 and all(a.new_values["reason"] == WHY and a.new_values["tax_code"] == "DIG" and a.old_values == {"tax_code": None} for a in logged)
    left = _card(shop)
    assert left["title"] == "Tax codes for 2 products" and {x["sku"] for x in left["lines"]} == {"VOIP", "CHAIR"}
    # the version the approver first opened is out of date now; the rest is rejected with its own reason
    stale = checker.post(f"{APPROVE}/{batch}/approve", json={"reason": WHY, "version": card["version"], "lines": [line["VOIP"]]})
    assert stale.status_code == 409
    r = checker.post(f"/api/v1/approvals/product_tax_codes/{batch}/reject", json={"reason": "Wrong code for a phone line", "lines": [line["VOIP"]]})
    assert r.status_code == 200 and _status(shop, "voip").status == S.REJECTED and _status(shop, "chair").status == S.PROPOSED
    # and the whole request still works for what is left
    r = checker.post(f"{APPROVE}/{batch}/approve", json={"reason": WHY})
    assert r.status_code == 200 and r.json()["decided"] == 1 and _status(shop, "chair").status == S.APPROVED


def test_389_the_audit_names_the_old_and_the_new_code(shop, client_for):  # noqa: F811
    from app.modules.tax.classification_service import ClassificationService

    db, org, codes = shop["db"], shop["org"].id, _codes(shop["db"])
    old = next(c for c in codes if c != "DIG")
    svc = ClassificationService(db)
    first = svc.propose(org, shop["maker"].id, product_id=shop["saas"].id, tax_code_id=codes[old])
    svc.decide(org, shop["checker"].id, first.id, approve=True, reason=WHY)
    second = svc.propose(org, shop["maker"].id, product_id=shop["saas"].id, tax_code_id=codes["DIG"])
    svc.decide(org, shop["checker"].id, second.id, approve=True, reason=WHY)
    row = next(a for a in _logged(shop, "APPROVED") if a.entity_id == second.id)
    assert (row.old_values["tax_code"], row.new_values["tax_code"]) == (old, "DIG")


def test_389_the_sender_can_not_decide_in_bulk_or_one_line(shop, client_for):  # noqa: F811
    db = shop["db"]
    code = _codes(db)["DIG"]
    batch = product_tax_codes.propose(db, shop["org"].id, shop["checker"].id, [{"product_id": shop[k].id, "tax_code_id": code} for k in KEYS])["batch_id"]
    line = _card(shop)["lines"][0]["id"]
    checker = client_for(shop["checker"])
    for body in ({}, {"lines": [line]}):
        for verb in ("approve", "reject"):
            assert checker.post(f"/api/v1/approvals/product_tax_codes/{batch}/{verb}", json={"reason": WHY, **body}).status_code == 403
    # the person who set the codes, without the Finance Approver role
    assert client_for(shop["maker"]).post(f"{APPROVE}/{batch}/approve", json={"reason": WHY, "lines": [line]}).status_code == 403
    assert db.query(PTC).filter(PTC.status == S.PROPOSED).count() == 4


def test_389_the_maker_is_checked_for_every_line(shop, client_for):  # noqa: F811
    db = shop["db"]
    batch = _send(client_for(shop["maker"]), shop).json()["batch_id"]
    mine = _status(shop, "voip")
    db.query(PTC).filter(PTC.id == mine.id).update({"proposed_by": shop["checker"].id})
    db.commit()
    r = client_for(shop["checker"]).post(f"{APPROVE}/{batch}/approve", json={"reason": WHY})
    assert r.status_code == 200 and r.json()["decided"] == 3
    assert [f["product"] for f in r.json()["failed"]] == ["VoIP phone line"] and "different user" in r.json()["failed"][0]["message"]
    assert _status(shop, "voip").status == S.PROPOSED


def test_389_a_bad_line_fails_alone_and_a_line_of_another_request_is_never_decided(shop, client_for):  # noqa: F811
    maker = client_for(shop["maker"])
    batch = _send(maker, shop, ("saas", "cloud")).json()["batch_id"]
    _send(maker, shop, ("voip", "chair"))
    foreign, good = _status(shop, "voip").id, _status(shop, "saas").id
    checker = client_for(shop["checker"])
    r = checker.post(f"{APPROVE}/{batch}/approve", json={"reason": WHY, "lines": [foreign, good]})
    assert r.status_code == 200 and r.json()["decided"] == 1
    assert r.json()["failed"] == [{"line": foreign, "product": None, "message": "This product is no longer waiting in this request."}]
    assert _status(shop, "voip").status == S.PROPOSED and _status(shop, "saas").status == S.APPROVED
    only_bad = checker.post(f"{APPROVE}/{batch}/approve", json={"reason": WHY, "lines": [foreign]})
    assert only_bad.status_code == 409 and _status(shop, "cloud").status == S.PROPOSED


def test_389_no_reason_no_lines_or_another_kind_of_request_decides_nothing(shop, client_for):  # noqa: F811
    batch = _send(client_for(shop["maker"]), shop).json()["batch_id"]
    line = _card(shop)["lines"][0]["id"]
    checker = client_for(shop["checker"])
    assert checker.post(f"{APPROVE}/{batch}/approve", json={"reason": "x", "lines": [line]}).status_code == 400
    assert checker.post(f"{APPROVE}/{batch}/approve", json={"reason": WHY, "lines": []}).status_code == 422
    assert checker.post(f"/api/v1/approvals/refund/{batch}/approve", json={"reason": WHY, "lines": [line]}).status_code == 400
    assert shop["db"].query(PTC).filter(PTC.status == S.PROPOSED).count() == 4


def test_389_the_suggested_reason_counts_the_chosen_products(shop, client_for):  # noqa: F811
    batch = _send(client_for(shop["maker"]), shop).json()["batch_id"]
    ids = [x["id"] for x in _card(shop)["lines"]]
    checker = client_for(shop["checker"])
    ask = lambda lines: checker.get("/api/v1/reason-help", params={"action": "approve", "type": "product_tax_codes", "id": batch, "line": lines}).json()["suggestion"]  # noqa: E731
    assert "2 of 4 products" in ask(ids[:2]) and "4 products" in ask([])
