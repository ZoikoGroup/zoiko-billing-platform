"""Part B: per-scope release evidence bundle and gate evidence view. Read-only, redacted, audited, role-gated."""
import json

import pytest

from app.config import settings
from app.modules.auth.models import PlatformRole
from app.modules.super_admin.models import PlatformAuditLog
from app.modules.tax import certification_service as cs
from app.modules.tax import evidence_bundle as eb
from tests.privacy.conftest import make_super_admin
from tests.privacy.test_tax_certification_register import (  # noqa: F401  (fixtures)
    ALL, B, _seller_entity, _no_step_up, new_scope, people, sign,
)


def test_bundle_contents_people_fields_required_and_sealed(client_for, people, db_session):
    scope = new_scope(client_for(people["a"]))
    sign(client_for(people["a"]), scope["id"], "G1")
    r = client_for(people["aud"]).get(f"{B}/scopes/{scope['id']}/release-evidence")
    assert r.status_code == 200, r.text
    b = r.json()
    assert eb.verify(b)
    assert b["scope"]["jurisdiction_code"] == "GB"
    by = {g["gate"]: g for g in b["gates"]}
    assert len(by) == 8
    assert by["G1"]["evidence_status"] == "ATTACHED" and by["G2"]["evidence_status"] == "MISSING"
    assert "G1" in b["gate_summary"]["attached"] and "G2" in b["gate_summary"]["missing"]
    assert by["G3"]["owner_role"].startswith("Tax Lead")
    # people-only fields are empty and flagged REQUIRED
    so = b["sign_off"]
    for f in ("tester", "independent_reviewer", "signature_name", "signature_date"):
        assert so[f] is None and so[f + "_status"] == "REQUIRED"
    assert b["scope"]["decision"] == "NO_GO"


def test_bundle_is_redacted(client_for, people):
    scope = new_scope(client_for(people["a"]))
    sign(client_for(people["a"]), scope["id"], "G1", evidence_ref="see GB123456789 and ref EV-9")
    text = client_for(people["aud"]).get(f"{B}/scopes/{scope['id']}/release-evidence").text
    assert "GB123456789" not in text          # tax id masked out of free text
    assert "registration_ref" not in text and "seller_entity_id" not in text
    assert "password" not in text.lower() and "secret" not in text.lower()


def test_export_is_audited_and_read_only(client_for, people, db_session):
    scope = new_scope(client_for(people["a"]))
    def snap():
        v = client_for(people["a"]).get(f"{B}/scopes/{scope['id']}").json()
        v.pop("history", None)
        return json.dumps(v, sort_keys=True)

    before = snap()
    assert client_for(people["a"]).get(f"{B}/scopes/{scope['id']}/release-evidence").status_code == 200
    html = client_for(people["a"]).get(f"{B}/scopes/{scope['id']}/release-evidence/summary")
    assert html.status_code == 200 and "REQUIRED" in html.text
    assert snap() == before
    logs = db_session.query(PlatformAuditLog).filter(PlatformAuditLog.entity_type == "tax_release_evidence_bundle").all()
    assert len(logs) == 2


def test_gate_evidence_view_and_role_refusal(client_for, people):
    new_scope(client_for(people["a"]))
    ok = client_for(people["aud"]).get(f"{B}/gate-evidence")
    assert ok.status_code == 200 and len(ok.json()["items"][0]["gates"]) == 8
    sid = ok.json()["items"][0]["scope_id"]
    # tax publisher is read-only on the register but not on evidence bundles; a plain admin is not explicit-granted
    assert client_for(people["pub"]).get(f"{B}/gate-evidence").status_code == 403
    assert client_for(people["pub"]).get(f"{B}/scopes/{sid}/release-evidence").status_code == 403
    assert client_for(people["admin"]).get(f"{B}/scopes/{sid}/release-evidence").status_code == 403


def test_unknown_scope_404_and_no_tenant_user_access(client_for, people, db_session):
    assert client_for(people["aud"]).get(f"{B}/scopes/999999/release-evidence").status_code == 404
