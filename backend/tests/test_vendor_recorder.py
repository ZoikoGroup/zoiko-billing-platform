"""The recorder redacts before it writes, writes only in sandbox + record mode, and lists what is still to record."""
import json

import pytest

from tests.vendor_kits import MASK, SCENARIOS, Recorder, redact

READY = {"VENDOR_SANDBOX": "1", "VENDOR_RECORD": "1", "VENDOR_FACTORY_AVATAX": "pkg:make", "VENDOR_AVATAX_CREDENTIALS": "a:b:c"}


def test_redact_masks_secrets_personal_data_identifiers_and_addresses():
    raw = {"headers": {"Authorization": "Basic QUJDOkRFRg==", "X-Api-Key": "k"}, "license_key": "L1",
           "buyer": {"name": "Jane Doe", "email": "jane@example.com", "address": {"line1": "1 High St", "city": "London", "postal_code": "SW1A 1AA", "country_code": "GB"}},
           "seller": {"gstin": "27AAPFU0939F1ZV", "legal_name": "Acme Ltd"}, "vrn": "GB123456789", "abn": "51824753556",
           "note": "contact jane@example.com with Bearer abc.def.ghi about 27AAPFU0939F1ZV",
           "lines": [{"tax_code": "SVC", "amount": "100.00", "currency": "GBP"}]}
    out = redact(raw)
    flat = json.dumps(out)
    for leak in ("Jane", "jane@", "High St", "London", "SW1A", "27AAPFU", "GB123456789", "51824753556", "Acme", "QUJDOkRG", "abc.def.ghi", "L1"):
        assert leak not in flat, leak
    assert out["buyer"]["address"]["country_code"] == "GB" and out["lines"][0]["amount"] == "100.00"      # shape and non-sensitive values stay
    assert MASK in flat and raw["buyer"]["name"] == "Jane Doe"                                          # the input is not modified


def test_recorder_writes_nothing_unless_sandbox_and_record_are_both_on(tmp_path):
    for env in ({}, {"VENDOR_SANDBOX": "1"}, {**READY, "VENDOR_RECORD": "0"}, {k: v for k, v in READY.items() if k != "VENDOR_FACTORY_AVATAX"}):
        r = Recorder("AVATAX", environ=env, root=tmp_path)
        assert r.record("success", {"a": 1}, {"b": 2}) is None
    assert list(tmp_path.rglob("*.json")) == []


def test_recorder_saves_a_redacted_fixture_and_tracks_the_checklist(tmp_path):
    r = Recorder("AVATAX", environ=READY, root=tmp_path)
    assert r.missing() == list(SCENARIOS)
    path = r.record("success", {"headers": {"Authorization": "Basic QUJD"}}, {"buyer": {"name": "Jane Doe"}, "total": "12.00"})
    saved = json.loads(path.read_text(encoding="utf-8"))
    assert saved["reply"] == {"buyer": {"name": MASK}, "total": "12.00"} and "QUJD" not in path.read_text(encoding="utf-8")
    assert r.missing() == list(SCENARIOS[1:])
    with pytest.raises(ValueError):
        r.path("made_up")


def test_nothing_is_recorded_in_the_repo_yet():
    from tests.vendor_kits import RECORDINGS

    assert not RECORDINGS.exists() or not list(RECORDINGS.rglob("*.json"))
