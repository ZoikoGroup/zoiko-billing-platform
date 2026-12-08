"""
Would-have-blocked report and grandfathering dry-run (Task 3).

REPORT: read-only aggregation of the audit rows that certification enforcement already writes
(entity_type "tax_cert_enforcement", kind "would_have_blocked"). Per flag per day, grouped by reason code, with
tenant NAME and COUNT only. No document, amount, tax id or detail text is returned. It uses the existing audit
indexes (created_at, entity); there is no new index and no migration. The window is capped and the scan is
bounded so one call cannot read the whole audit table.

GRANDFATHER DRY-RUN: lists, as counts and ids only, what a baseline of grandfathered scopes WOULD cover (approved
governed activations, active Stripe accounts, legacy manual sellers) and which are already covered by a register
scope. It creates nothing. Real creation is not offered here: every grandfathered scope still needs the two
signatures in CERT_FLAG_ENFORCEMENT_PLAN.md, so it stays a human step per scope.
"""
from collections import Counter, defaultdict
from datetime import date, datetime, time, timedelta, timezone

from sqlalchemy.orm import Session

from app.core.exceptions import BadRequestException, ConflictException
from app.modules.super_admin.audit_service import PlatformAuditService
from app.modules.super_admin.models import PlatformAuditAction, PlatformAuditLog

ENTITY = "tax_cert_enforcement"
MAX_DAYS = 92
MAX_ROWS = 50_000
KIND = "would_have_blocked"


def _bounds(start: date, end: date):
    if end < start:
        raise BadRequestException("The end date is before the start date.")
    if (end - start).days > MAX_DAYS:
        raise BadRequestException(f"Choose a range of at most {MAX_DAYS} days.")
    lo = datetime.combine(start, time.min, tzinfo=timezone.utc)
    hi = datetime.combine(end + timedelta(days=1), time.min, tzinfo=timezone.utc)
    return lo, hi


def would_have_blocked(db: Session, start: date, end: date, flag: str | None = None) -> dict:
    from app.modules.organizations.models import Organization

    lo, hi = _bounds(start, end)
    q = (db.query(PlatformAuditLog.created_at, PlatformAuditLog.organization_id, PlatformAuditLog.metadata_)
         .filter(PlatformAuditLog.entity_type == ENTITY, PlatformAuditLog.action == PlatformAuditAction.TAX_CERTIFICATION_CHANGE,
                 PlatformAuditLog.created_at >= lo, PlatformAuditLog.created_at < hi)
         .order_by(PlatformAuditLog.created_at.desc()).limit(MAX_ROWS + 1))
    rows = q.all()
    truncated = len(rows) > MAX_ROWS
    rows = rows[:MAX_ROWS]

    days = defaultdict(lambda: {"total": 0, "reasons": Counter(), "tenants": Counter()})
    org_ids = set()
    for created, org_id, meta in rows:
        meta = meta or {}
        if meta.get("kind") != KIND or (flag and meta.get("flag") != flag.upper()):
            continue
        key = (meta.get("flag") or "UNKNOWN", created.date().isoformat() if created else "unknown")
        d = days[key]
        d["total"] += 1
        d["reasons"][meta.get("reason_code") or "UNKNOWN"] += 1
        d["tenants"][org_id] += 1
        if org_id:
            org_ids.add(org_id)
    names = {o.id: o.organization_name for o in db.query(Organization.id, Organization.organization_name).filter(Organization.id.in_(org_ids or [-1]))}

    items = [{"flag": f, "day": day, "would_have_blocked": d["total"],
              "by_reason": [{"reason_code": r, "count": n} for r, n in sorted(d["reasons"].items(), key=lambda x: (-x[1], x[0]))],
              "tenants": [{"tenant": names.get(o, "No tenant" if o is None else "Unknown tenant"), "count": n}
                          for o, n in sorted(d["tenants"].items(), key=lambda x: (-x[1], str(x[0])))]}
             for (f, day), d in sorted(days.items(), key=lambda kv: (kv[0][0], kv[0][1]))]
    return {"date_from": start.isoformat(), "date_to": end.isoformat(), "items": items,
            "total": sum(i["would_have_blocked"] for i in items), "truncated": truncated,
            "note": "Counts of requests an enforce mode would have refused, taken from audit mode records. "
                    "Tenant names and counts only; no document detail."}


# ── grandfathering dry-run ───────────────────────────────────────────────


def _candidates(db: Session) -> list:
    from app.modules.billing.models import IntegrationConnectionStatus, StripeConnectedAccount
    from app.modules.tax.certification_models import TaxCertificationScope as Scope
    from app.modules.tax.enums import EntityTaxRegime, TaxOperatingMode, TenantApprovalStatus
    from app.modules.tax.models import EntityTaxActivation, SellerLegalEntity
    from app.modules.tax.registry_models import TaxJurisdiction

    covered = {(s, j) for s, j in db.query(Scope.seller_entity_id, Scope.jurisdiction_code)}
    out = []
    for org, seller, code, mode in (
            db.query(EntityTaxActivation.organization_id, EntityTaxActivation.seller_entity_id, TaxJurisdiction.code,
                     EntityTaxActivation.mode)
            .join(TaxJurisdiction, TaxJurisdiction.id == EntityTaxActivation.jurisdiction_id)
            .filter(EntityTaxActivation.status == TenantApprovalStatus.APPROVED)):
        flag = {TaxOperatingMode.PROVIDER_APPROVED: "TAX_PROVIDER",
                TaxOperatingMode.TENANT_CONFIG_APPROVED: "TENANT_MANAGED"}.get(mode, "TAX_NATIVE")
        out.append({"source": "governed_activation", "organization_id": org, "seller_entity_id": seller,
                    "jurisdiction_code": code, "flag": flag, "covered": (seller, code) in covered})
    stripe_orgs = {o for (o,) in db.query(StripeConnectedAccount.organization_id).filter(
        StripeConnectedAccount.status == IntegrationConnectionStatus.ACTIVE,
        StripeConnectedAccount.charges_enabled.is_(True))}
    for org in sorted(stripe_orgs):
        out.append({"source": "stripe_connected_account", "organization_id": org, "seller_entity_id": None,
                    "jurisdiction_code": None, "flag": "PAYMENTS", "covered": False})
    for org, seller, country in db.query(SellerLegalEntity.organization_id, SellerLegalEntity.id,
                                         SellerLegalEntity.country_code).filter(
            SellerLegalEntity.tax_regime == EntityTaxRegime.LEGACY_MANUAL):
        out.append({"source": "legacy_manual_seller", "organization_id": org, "seller_entity_id": seller,
                    "jurisdiction_code": country, "flag": "TENANT_MANAGED", "covered": (seller, country) in covered})
    return out


def grandfather_baseline(db: Session, actor, *, dry_run: bool = True, reason: str, before_change=None) -> dict:
    """Dry-run only. Creates nothing. The audit entry records that the preview was run and its totals."""
    if not dry_run:
        raise ConflictException(
            "Creating grandfathered scopes is not available here. Each one needs a tax publisher and a release "
            "signatory signature (CERT_FLAG_ENFORCEMENT_PLAN.md), so it is done one scope at a time through the "
            "grandfather exception on the Certification screen.", error_code="GRANDFATHER_CREATE_NEEDS_SIGNATURES")
    if before_change is not None:
        before_change()
    items = _candidates(db)
    todo = [i for i in items if not i["covered"]]
    totals = {"candidates": len(items), "already_covered": len(items) - len(todo), "would_cover": len(todo),
              "by_flag": dict(Counter(i["flag"] for i in todo)),
              "by_source": dict(Counter(i["source"] for i in todo)),
              "organizations": len({i["organization_id"] for i in todo})}
    PlatformAuditService(db).log_no_commit(
        actor_id=actor.id, action=PlatformAuditAction.TAX_CERTIFICATION_CHANGE, entity_type="tax_cert_grandfather_baseline",
        metadata={"kind": "grandfather_baseline_dry_run", "dry_run": True, **{k: v for k, v in totals.items() if k != "by_flag" and k != "by_source"}},
        reason=reason)
    db.commit()
    return {"dry_run": True, "created": 0, "totals": totals, "items": sorted(
        todo, key=lambda i: (i["organization_id"], i["source"], i["seller_entity_id"] or 0, i["jurisdiction_code"] or ""))}
