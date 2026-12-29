"""Items 148 and 150 (29 Dec 2026): retire a source without evidence, and compare a captured file's SHA-256.
Both are audit entries only: no migration, the source row never changes, and maker is still not checker."""
import hashlib

import pytest

from app.modules.super_admin.models import PlatformAuditLog
from app.modules.tax.registry_models import TaxLegalSourceRevision
from tests.test_tax_enum_case_and_upload_limit import B, _no_code_needed, as_user, db, world  # noqa: F401

FILE = b"<html>made-up legal text</html>"
SHA = hashlib.sha256(FILE).hexdigest()


def _register(client, world, ref="ZQ-10"):  # noqa: F811
    r = client.post(f"{B}/source-revisions", json={
        "authority_id": world["authority"].id, "source_tier": "official_guidance", "acquisition_method": "official_publication",
        "permanent_url": "https://example.com/act", "title": "Made-up Act", "citation": "Made-up Act s 1", "language": "en",
        "handoff_ref": ref})
    assert r.status_code == 201, r.text
    return r.json()


def _capture(client, source_id):
    return client.post(f"{B}/source-revisions/{source_id}/evidence", data={"redistribution_permission": "permitted"},
                       files={"file": ("ZQ-10-act.html", FILE, "text/html")})


def _audit(db, source_id, flag):  # noqa: F811
    return [e for e in db.query(PlatformAuditLog).filter(
        PlatformAuditLog.entity_type == "TaxLegalSourceRevision", PlatformAuditLog.entity_id == source_id)
        if (e.metadata_ or {}).get(flag)]


def test_retire_keeps_the_row_and_records_who_when_and_why(db, world, as_user):  # noqa: F811
    client = as_user(world["reviewer"])
    source = _register(client, world)
    assert source["retirement"] is None
    r = client.post(f"{B}/source-revisions/{source['id']}/retire", json={"reason": "Registered with the wrong tier"})
    assert r.status_code == 200, r.text
    assert r.json()["retirement"]["reason"] == "Registered with the wrong tier"
    assert "rev@enumcase.example" in r.json()["retirement"]["by"]
    row = db.get(TaxLegalSourceRevision, source["id"])
    assert row is not None and row.evidence_status.name == "NOT_CAPTURED"
    entry, = _audit(db, source["id"], "source_retired")
    assert entry.actor_id == world["reviewer"].id and entry.reason == "Registered with the wrong tier"
    listed = next(s for s in client.get(f"{B}/source-revisions").json()["items"] if s["id"] == source["id"])
    assert listed["retirement"]["at"]
    # A retired source stays retired, and evidence can't be captured for it afterwards.
    assert client.post(f"{B}/source-revisions/{source['id']}/retire", json={"reason": "A second time, please"}).status_code == 409
    refused = _capture(client, source["id"])
    assert refused.status_code == 409 and "retired" in refused.json()["message"]


@pytest.mark.parametrize("reason", [None, "", "too short", "         x         "])
def test_retire_needs_a_reason_of_ten_characters(db, world, as_user, reason):  # noqa: F811
    client = as_user(world["reviewer"])
    source = _register(client, world)
    r = client.post(f"{B}/source-revisions/{source['id']}/retire", json={"reason": reason})
    assert r.status_code == 400 and "at least 10 characters" in r.json()["message"]
    assert _audit(db, source["id"], "source_retired") == []


def test_retire_is_refused_once_evidence_exists(db, world, as_user):  # noqa: F811
    client = as_user(world["reviewer"])
    source = _register(client, world)
    assert _capture(client, source["id"]).status_code == 200
    r = client.post(f"{B}/source-revisions/{source['id']}/retire", json={"reason": "Registered with the wrong tier"})
    assert r.status_code == 409 and "captured evidence" in r.json()["message"]
    assert _audit(db, source["id"], "source_retired") == []


def test_only_a_tax_reviewer_retires(world, as_user):  # noqa: F811
    source = _register(as_user(world["reviewer"]), world)
    r = as_user(world["publisher"]).post(f"{B}/source-revisions/{source['id']}/retire", json={"reason": "Registered with the wrong tier"})
    assert r.status_code == 403


def test_compare_records_who_when_and_the_result_and_approves_nothing(db, world, as_user):  # noqa: F811
    reviewer = as_user(world["reviewer"])
    source = _register(reviewer, world)
    captured = _capture(reviewer, source["id"]).json()
    assert captured["artifact_filename"] == "ZQ-10-act.html" and captured["artifact_size_bytes"] == len(FILE)
    assert captured["sha256_check"] is None
    checker = as_user(world["publisher"])
    url = f"{B}/source-revisions/{source['id']}/compare-sha256"
    spaced = f"  {SHA[:32].upper()} {SHA[32:]}\n"
    ok = checker.post(url, json={"expected_sha256": spaced})
    assert ok.status_code == 200 and ok.json()["sha256_check"]["matches"] is True
    assert "pub@enumcase.example" in ok.json()["sha256_check"]["by"] and ok.json()["sha256_check"]["at"]
    wrong = checker.post(url, json={"expected_sha256": "0" * 64})
    assert wrong.status_code == 200 and wrong.json()["sha256_check"]["matches"] is False
    assert [e.metadata_["matches"] for e in sorted(_audit(db, source["id"], "sha256_compared"), key=lambda e: e.id)] == [True, False]
    for key in ("sha256", "evidence_status", "reviewed_by", "redistribution_permission", "retirement"):
        assert wrong.json()[key] == captured[key]


def test_compare_refuses_a_value_that_is_not_a_sha256_and_a_source_without_evidence(db, world, as_user):  # noqa: F811
    client = as_user(world["reviewer"])
    source = _register(client, world)
    url = f"{B}/source-revisions/{source['id']}/compare-sha256"
    assert "no captured evidence" in client.post(url, json={"expected_sha256": SHA}).json()["message"]
    _capture(client, source["id"])
    r = client.post(url, json={"expected_sha256": "abc"})
    assert r.status_code == 400 and "64 characters" in r.json()["message"]
    assert _audit(db, source["id"], "sha256_compared") == []
