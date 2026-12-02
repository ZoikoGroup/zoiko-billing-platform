"""P2-6: Super Admin provider status = adapters (live switch) + Stripe Tax comparator counts. Metadata only."""
import pytest

from app.modules.auth.models import PlatformRole
from app.modules.tax import stripe_tax_comparator as cmp
from tests.fixtures.stripe_tax_fake_client import FakeStripeTaxClient
from tests.privacy.conftest import make_super_admin
from tests.test_tax_phase3a_governed import buyer, draft, quote
from tests.test_tax_phase3a_governed import w  # noqa: F401  (fixture)

URL = "/api/v1/super-admin/tax-providers/status"


@pytest.fixture(autouse=True)
def _flag_on(monkeypatch):
    monkeypatch.setenv(cmp.FLAG, "1")


def _quoted(w, code):
    return quote(w, draft(w, [(w["svc_product"], "100", 1, False)], customer=buyer(w, verified=False, code=code)))


def test_super_admin_sees_adapters_and_comparator_counts_without_tenant_data(w, client_for):
    cmp.compare_quote(w["db"], w["org"].id, _quoted(w, code="API1").id, FakeStripeTaxClient(rate="19"))
    cmp.compare_quote(w["db"], w["org"].id, _quoted(w, code="API2").id, FakeStripeTaxClient(rate="20"))
    staff = make_super_admin(w["db"], "rev@prov.example", PlatformRole.TAX_REVIEWER)
    r = client_for(staff).get(URL)
    assert r.status_code == 200
    body = r.json()
    assert [a["provider"] for a in body["adapters"]] == ["avatax", "vertex"]
    assert all(a["live_transport_enabled"] is False and set(a) == {"provider", "label", "environments", "live_transport_enabled", "adapter_version"}
               for a in body["adapters"])
    c = body["comparator"]
    assert c["source_of_truth"] is False and c["compared"] == 2 and c["by_status"]["MATCH"] == 1 and c["by_status"]["DIFFERENT"] == 1
    assert c["by_difference_code"]["TOTAL_TAX_DIFFERS"] == 1
    text = r.text
    for secret in ("organization", "quote_id", "address", "https://", "GB123456789", "Phase 3a Org"):
        assert secret not in text


def test_roles_without_registry_read_are_refused(w, client_for):
    staff = make_super_admin(w["db"], "rs@prov.example", PlatformRole.RELEASE_SIGNATORY)
    assert client_for(staff).get(URL).status_code == 403
