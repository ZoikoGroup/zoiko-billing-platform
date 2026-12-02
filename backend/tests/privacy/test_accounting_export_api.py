"""P1-7: accounting export API (billing admin, own organization only). Lives under privacy/ for its
cross-thread SQLite session."""
from datetime import date, timedelta

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.core.dependencies import get_current_user
from app.database import get_db
from app.modules.billing.routers.accounting_export_router import router as export_router
from tests.conftest import make_organization
from tests.test_accounting_export import START, END, world_with_documents, zs  # noqa: F401  (fixtures)
from tests.test_tax_phase3a_governed import w  # noqa: F401  (fixture)


@pytest.fixture()
def api(w):
    app = FastAPI()
    app.include_router(export_router)
    app.dependency_overrides[get_db] = lambda: w["db"]
    app.dependency_overrides[get_current_user] = lambda: w["maker"]
    return TestClient(app, raise_server_exceptions=False)


def test_api_run_history_and_scoping(w, zs, api):
    from app.modules.auth.models import UserRole
    from tests.test_tax_phase3a_governed import _user
    world_with_documents(w)
    r = api.post("/accounting-export/batches", json={"target": "zoikosuite", "period_start": START.isoformat(), "period_end": END.isoformat()})
    assert r.status_code == 201 and r.json()["status"] == "completed"
    hist = api.get("/accounting-export/batches").json()["items"]
    assert len(hist) == 1 and hist[0]["records_sent"] == r.json()["records_sent"]
    assert api.get(f"/accounting-export/batches/{hist[0]['id']}").status_code == 200
    assert "zoikosuite" in api.get("/accounting-export/targets").json()["items"]
    other = make_organization(w["db"], code="APIOT", name="Other")
    stranger = _user(w["db"], "x@apiot.example", UserRole.BILLING_ADMIN, other.id)
    api.app.dependency_overrides[get_current_user] = lambda: stranger
    assert api.get("/accounting-export/batches").json()["items"] == []
    assert api.get(f"/accounting-export/batches/{hist[0]['id']}").status_code == 404
