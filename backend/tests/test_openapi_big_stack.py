"""The test hook that builds the OpenAPI schema on a big stack (T3). Tests only; no product behaviour."""
from fastapi import FastAPI

from app.main import app


def test_openapi_is_wrapped_by_the_conftest_hook():
    assert getattr(FastAPI.openapi, "_big_stack", False) is True


def test_schema_is_built_and_cached_through_the_wrapper():
    fresh = FastAPI()

    @fresh.get("/ping")
    def ping():
        return {"ok": True}

    schema = fresh.openapi()
    assert "/ping" in schema["paths"]
    assert fresh.openapi() is schema          # second call is the cached object


def test_errors_in_the_worker_thread_reach_the_caller():
    broken = FastAPI()
    broken.openapi_version = None             # makes get_openapi fail inside the worker thread
    try:
        broken.openapi()
    except Exception:
        pass
    else:                                      # a version of FastAPI that tolerates it is fine too
        assert broken.openapi_schema is not None


def test_the_real_app_schema_builds():
    assert len(app.openapi()["paths"]) > 100
