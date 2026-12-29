"""One action pauses or resumes a country's tax, whichever country it is (item 111 was for the UK only; Tax Lead, 29 Dec 2026).

The Australian pilot world. The UK's own test is test_uk_pilot_gaps_103_114.py, test_111_..."""
import pytest

from app.modules.tax.enums import PlatformVersionStatus, TransactionClass
from app.modules.tax.policy_models import TaxMarketAvailabilityVersion as V
from app.modules.tax.registry_models import TaxJurisdiction, TaxTypeDefinition
from tests.market_gates import draft_market
from tests.privacy.test_au_pilot_evidence import (  # noqa: F401  (fixtures)
    D, IS_PG, INV, SAAS, T, _credit, au, customer, db_session, download, draft, held, ok, refused, sent, snapshot, template)

pytestmark = [pytest.mark.skipif(not IS_PG, reason="needs a local PostgreSQL in BILLING_DATABASE_URL (CI has one)"),
              pytest.mark.usefixtures("fixed_fx_rate")]
PAUSES = "/api/v1/super-admin/tax-registry/market-pause"
WHY = {"reason": "Pilot paused by the Tax Lead"}
BACK = {"reason": "Pilot opened again"}


@pytest.fixture(autouse=True)
def _no_mfa(monkeypatch):
    monkeypatch.setattr("app.modules.tax.registry_router.require_tax_step_up", lambda *a, **k: None)   # MFA: tested on its own


def _open(w, place, tax, sale_type):
    """A market of another country, published with the same evidence as Australia's."""
    like = w.db.query(V).filter_by(status=PlatformVersionStatus.ACTIVE).first()
    w.db.add(V(jurisdiction_id=w.db.query(TaxJurisdiction).filter_by(code=place).one().id,
               tax_type_id=w.db.query(TaxTypeDefinition).filter_by(code=tax).one().id, transaction_class=TransactionClass[sale_type],
               mode=like.mode, tenant_config_permitted=False, gates=like.gates, status=PlatformVersionStatus.ACTIVE,
               created_at=like.created_at, published_at=like.published_at))
    w.db.commit()


def _active(w):
    w.db.expire_all()
    return {(v.jurisdiction.code, v.tax_type.code, v.transaction_class.name): (v.mode.name, v.gates)
            for v in w.db.query(V).filter_by(status=PlatformVersionStatus.ACTIVE)}


def _modes(w, place):
    return {mode for (code, _, _), (mode, _) in _active(w).items() if code.split("-")[0] == place}


def _do(w, country, action, why=WHY):
    ok(w.as_("market.maker").post(f"{PAUSES}/{country}/request", json={"action": action, **why}), 201)
    return ok(w.as_("market.publisher").post(f"{PAUSES}/{country}/decide", json={"approve": True, **why}))


def test_australia_is_paused_and_resumed_in_one_action_and_the_uk_does_not_notice(au):  # noqa: F811
    _open(au, "GB", "VAT", "B2B_SERVICES")
    cust = customer(au)
    issued = sent(au, cust, SAAS)
    before, pdf = snapshot(au, issued), download(au, "invoices", issued)
    ready, _ = draft(au, cust, SAAS)
    was = _active(au)

    listed = ok(au.as_("market.maker").get(PAUSES))["items"]
    assert [(c["country"], c["name"], c["state"]) for c in listed] == [("AU", "Australia GST", "OPEN"), ("GB", "UK VAT", "OPEN")]
    assert au.as_("maker").get(PAUSES).status_code == 403                                                    # a tenant cannot
    assert au.as_("maker").post(f"{PAUSES}/AU/request", json={"action": "pause", **WHY}).status_code == 403

    asked = ok(au.as_("market.maker").post(f"{PAUSES}/au/request", json={"action": "pause", **WHY}), 201)
    assert asked["state"] == "OPEN" and len(asked["waiting"]["versions"]) == 4
    assert au.as_("market.maker").post(f"{PAUSES}/AU/request", json={"action": "pause", **WHY}).status_code == 409
    assert au.as_("market.maker").post(f"{PAUSES}/AU/decide", json={"approve": True, **WHY}).status_code == 403
    ok(au.as_("market.publisher").post(f"{PAUSES}/AU/decide", json={"approve": False, "reason": "Not needed today"}))
    assert _active(au) == was

    done = _do(au, "AU", "pause")
    assert (done["state"], done["waiting"], done["paused_reason"]) == ("PAUSED", None, WHY["reason"])
    assert _modes(au, "AU") == {"SUSPENDED"} and "SUSPENDED" not in _modes(au, "GB")
    refused(au, ready)
    inv_id, q = draft(au, cust, SAAS)
    held(au, inv_id, q)
    assert snapshot(au, issued) == before and download(au, "invoices", issued) == pdf
    assert D(_credit(au, issued, "1")["tax_amount"]) == D("10")

    assert _do(au, "AU", "resume", BACK)["state"] == "OPEN"
    assert _active(au) == was                                                     # same modes, same gates and evidence
    ok(au.as_("maker").post(f"{T}/invoices/{inv_id}/ensure-quote"))
    ok(au.as_("maker").post(f"{INV}/{inv_id}/finalize"))


def _suspend(w, sale_type, place="AU"):
    """The ordinary way: one sale type switched off by a maker and a different publisher."""
    from app.modules.auth.models import User
    from app.modules.tax.enums import TaxOperatingMode
    from app.modules.tax.policy_service import MarketAvailabilityService

    who = lambda name: w.db.query(User).filter_by(email=f"{name}@example.com").one().id  # noqa: E731
    row = next(v for v in w.db.query(V).filter_by(status=PlatformVersionStatus.ACTIVE, transaction_class=TransactionClass[sale_type])
               if v.jurisdiction.code == place)
    s, why = MarketAvailabilityService(w.db), "Switched off on purpose"
    new = draft_market(s, actor_id=who("market.maker"), jurisdiction_id=row.jurisdiction_id, tax_type_id=row.tax_type_id,
                  transaction_class=row.transaction_class, mode=TaxOperatingMode.SUSPENDED, tenant_config_permitted=False, gates=row.gates)
    s.validate(actor_id=who("market.maker"), version_id=new.id)
    s.submit(actor_id=who("market.maker"), version_id=new.id, reason=why)
    s.approve(actor_id=who("market.publisher"), version_id=new.id, reason=why)
    s.publish(actor_id=who("market.publisher"), version_id=new.id, reason=why)
    w.db.commit()


def _suspended(w, place="AU"):
    return {sale_type for (code, _, sale_type), (mode, _) in _active(w).items() if code == place and mode == "SUSPENDED"}


def test_a_sale_type_suspended_before_the_pause_stays_suspended_after_resume(au):  # noqa: F811
    _suspend(au, "B2C_DIGITAL")
    was = _active(au)
    off = [{"jurisdiction": "AU", "tax_type": "GST", "transaction_class": "B2C_DIGITAL"}]
    start = ok(au.as_("market.maker").get(f"{PAUSES}/AU"))
    assert (start["state"], start["suspended_separately"], start["paused_reason"]) == ("OPEN", off, None)
    r = au.as_("market.maker").post(f"{PAUSES}/AU/request", json={"action": "resume", **BACK})
    assert r.status_code == 400 and "nothing to resume" in r.text, r.text                            # not this action's to reopen

    paused = _do(au, "AU", "pause")
    assert (paused["state"], paused["suspended_separately"]) == ("PAUSED", off) and len(_suspended(au)) == 4
    back = _do(au, "AU", "resume", BACK)
    assert (back["state"], back["suspended_separately"]) == ("OPEN", off)
    assert _suspended(au) == {"B2C_DIGITAL"} and _active(au) == was


def test_a_sale_type_suspended_while_a_request_waits_is_not_reopened(au):  # noqa: F811
    ask = lambda action: ok(au.as_("market.maker").post(f"{PAUSES}/AU/request", json={"action": action, **WHY}), 201)  # noqa: E731
    decide = lambda yes: au.as_("market.publisher").post(f"{PAUSES}/AU/decide", json={"approve": yes, **WHY})  # noqa: E731
    for action, sale_type in (("pause", "B2C_DIGITAL"), ("resume", "B2B_DIGITAL")):
        ask(action)
        _suspend(au, sale_type)
        before = _active(au)
        r = decide(True)
        assert r.status_code == 409 and "Reject it and ask again" in r.text, r.text
        assert _active(au) == before
        ok(decide(False))
        _do(au, "AU", action)
    assert _suspended(au) == {"B2C_DIGITAL", "B2B_DIGITAL"}


def test_a_country_whose_sale_types_were_all_suspended_separately_cannot_be_resumed(au):  # noqa: F811
    _open(au, "GB", "VAT", "B2B_SERVICES")
    _suspend(au, "B2B_SERVICES", "GB")
    assert ok(au.as_("market.maker").get(f"{PAUSES}/GB"))["state"] == "SUSPENDED"
    for action in ("pause", "resume"):
        assert au.as_("market.maker").post(f"{PAUSES}/GB/request", json={"action": action, **WHY}).status_code == 400


def test_a_pause_covers_every_province_tax_and_sale_type_of_the_country(au):  # noqa: F811
    for place, tax, sale_type in (("CA", "GST", "B2B_SERVICES"), ("CA", "GST", "B2C_GOODS"), ("CA-QC", "QST", "B2B_SERVICES")):
        _open(au, place, tax, sale_type)
    done = _do(au, "CA", "pause")
    assert (done["name"], done["state"], len(done["sale_types"])) == ("Canada GST, QST", "PAUSED", 3)
    assert _modes(au, "CA") == {"SUSPENDED"} and "SUSPENDED" not in _modes(au, "AU")
    assert [(c["country"], c["state"]) for c in ok(au.as_("market.maker").get(PAUSES))["items"]] == [("AU", "OPEN"), ("CA", "PAUSED")]


def test_a_country_that_is_not_open_or_not_known_is_refused(au):  # noqa: F811
    assert ok(au.as_("market.maker").get(f"{PAUSES}/GB"))["state"] == "NOT_OPEN"
    for country, text in (("GB", "nothing to pause"), ("ZZ", "not set up")):
        r = au.as_("market.maker").post(f"{PAUSES}/{country}/request", json={"action": "pause", **WHY})
        assert r.status_code == 400 and text in r.text, r.text


def test_a_uk_request_made_before_this_change_can_still_be_decided(au, monkeypatch):  # noqa: F811
    _open(au, "GB", "VAT", "B2B_SERVICES")
    with monkeypatch.context() as first_version:
        first_version.setattr("app.modules.tax.market_pause.MarketPauseService._marker", lambda self, action: f"{action.capitalize()} UK VAT")
        ok(au.as_("market.maker").post(f"{PAUSES}/GB/request", json={"action": "pause", **WHY}), 201)
    assert au.db.query(V).filter_by(status=PlatformVersionStatus.IN_APPROVAL).one().notes == "Pause UK VAT"
    assert ok(au.as_("market.publisher").post(f"{PAUSES}/GB/decide", json={"approve": True, **WHY}))["state"] == "PAUSED"
    assert _do(au, "GB", "resume", BACK)["state"] == "OPEN" and _suspended(au, "GB") == set()        # and resumed: the old marker counts
