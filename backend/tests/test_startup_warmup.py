"""The first request a worker serves must not pay for building every router (app/core/warmup.py)."""
from fastapi import APIRouter, Depends, FastAPI
from fastapi.testclient import TestClient

from app.core import warmup


def test_app_startup_warms_up_the_routes_and_the_migration_head(monkeypatch):
    import app.main as main
    from app.core import schema_revision

    # Startup runs the production secret guard; CI sets neither ENVIRONMENT nor DEBUG, which counts as production
    # (fail closed) and refuses the default BILLING_SECRET_KEY. That guard has its own tests
    # (test_startup_secret_guard.py); this test is about warm-up only. The answer used to depend on which test file ran
    # first in the shard, so say it explicitly.
    monkeypatch.setenv("ENVIRONMENT", "test")
    warmed = []
    monkeypatch.setattr(schema_revision, "_code_head", None)
    monkeypatch.setattr(warmup, "warm_up_routes", warmed.append)
    with TestClient(main.app):
        assert warmed == [main.app]
        assert schema_revision._code_head


def test_warm_up_visits_every_route_and_runs_no_endpoint_or_dependency():
    ran = []
    router = APIRouter(prefix="/r", dependencies=[Depends(lambda: ran.append("dependency"))])

    @router.get("/{anything:path}")
    def endpoint(anything: str):
        ran.append("endpoint")

    app = FastAPI()
    app.include_router(router)
    warmup.warm_up_routes(app)
    assert ran == []
    assert TestClient(app).get("/r/x").status_code == 200 and ran == ["dependency", "endpoint"]


def test_a_warm_up_problem_never_stops_the_app():
    class Broken:
        class router:
            class _Route:
                @staticmethod
                def matches(scope):
                    raise RuntimeError("boom")
            routes = [_Route]

    warmup.warm_up_routes(Broken)
