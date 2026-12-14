"""D03-S01 / CL-S01 / C04-T29 / ARCH-12-TENANT / C04-SECURITY: guards that keep tax data tenant-scoped.

Tenant-scoped route access and cross-tenant evidence reads are proved in test_tax_phase2_access.py
(every tenant route resolves the tenant scope) and test_idor_r314.py (tenant B asks for A's ids with every role).
These guards cover what a route test cannot: tax code reaching for a shared cache or object store without a tenant
key, and tax evidence leaving the database."""
import re
from pathlib import Path

TAX = Path(__file__).resolve().parents[1] / "app" / "modules" / "tax"
SHARED = re.compile(r"\b(cache_service|redis|aioredis|boto3|s3_client|blob_service|lru_cache)\b")


def _sources():
    return [p for p in TAX.glob("*.py")]


def test_tax_code_uses_no_shared_cache_or_object_store():
    """Today tax data lives in the database only (evidence bytes included, with an organization_id check on read).
    If this fails, someone added a cache or object store: key it by organization_id and extend this test to
    assert that, rather than adding the module to an allow-list."""
    hits = {}
    for p in _sources():
        text = p.read_text(encoding="utf-8")
        found = {m for line in text.splitlines() if not line.lstrip().startswith("#") for m in SHARED.findall(line)}
        if found:
            hits[p.name] = sorted(found)
    assert not hits, hits


def test_evidence_download_re_checks_the_tenant_on_the_file_itself():
    """obligation_evidence filters the parent by organization and also rejects a file row of another tenant."""
    text = (TAX / "tenant_tax_service.py").read_text(encoding="utf-8")
    body = text[text.index("def obligation_evidence"):]
    body = body[:body.index("\ndef ")]
    assert "model.organization_id == organization_id" in body and "stored.organization_id != organization_id" in body


def test_every_tax_model_with_a_tenant_column_is_queried_with_it_in_the_tenant_services():
    """Tenant services take organization_id as an argument; none may fall back to an unscoped default."""
    for name in ("tenant_tax_service.py", "india_evidence.py", "liability_report.py"):
        text = (TAX / name).read_text(encoding="utf-8")
        assert not re.search(r"organization_id\s*(:\s*\w+)?\s*=\s*None", text), name


# ── worker jobs ─────────────────────────────────────────────────────────

from datetime import date, datetime, timezone  # noqa: E402

from app.modules.tax.buyer_evidence_service import BuyerEvidenceService  # noqa: E402
from app.modules.tax.models import TaxReviewItem  # noqa: E402
from app.modules.tax.review_service import TaxReviewService  # noqa: E402
from tests.conftest import make_customer  # noqa: E402
from tests.test_tax_phase2_policy import w  # noqa: E402,F401  (fixture: two organizations)


def test_the_review_sweep_files_each_tenants_items_under_that_tenant_only(w):
    """The daily sweep runs once across every tenant. Each expiring record must produce an item owned by its own
    organization, visible only to it, and never name another tenant's record."""
    db = w["db"]
    now = datetime(2026, 6, 1, tzinfo=timezone.utc)
    cert = {}
    for key in ("org", "other"):
        org, user = w[key], w["proposer"] if key == "org" else w["other_user"]
        customer = make_customer(db, org.id)
        cert[key] = BuyerEvidenceService(db).add_certificate(
            org.id, user.id, customer.id, certificate_number=f"C-{key}", jurisdiction_id=w["gb"].id,
            scope_description="s", valid_from=date(2025, 1, 1), expires_at=date(2026, 5, 1), evidence_ref="e")
    db.commit()
    assert TaxReviewService(db).sweep(now=now, window_days=30) == 2
    db.commit()
    for key, rival in (("org", "other"), ("other", "org")):
        items = db.query(TaxReviewItem).filter(TaxReviewItem.organization_id == w[key].id).all()
        assert [i.subject_id for i in items] == [cert[key].id]
        assert all(i.subject_id != cert[rival].id for i in items)
        assert {i.subject_id for i in TaxReviewService(db).list_items(w[key].id)} == {cert[key].id}
