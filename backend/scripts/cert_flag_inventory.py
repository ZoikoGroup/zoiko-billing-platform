"""
scripts/cert_flag_inventory.py
------------------------------
READ-ONLY inventory for certification flag enforcement (R2-2, Q5).

Lists, as ids and counts only (no names, no tax IDs, no addresses), what exists today that the certification
flags will start to cover, so grandfathered scopes can be prepared before any flag is moved from audit to
enforce:
  * per organisation: seller legal entities by tax regime (GOVERNED / LEGACY_MANUAL) and country;
  * approved governed tax activations (seller entity id, jurisdiction code, transaction class, mode);
  * tenants with a connected Stripe account that is ACTIVE with charges enabled (organisation ids, count);
  * (R2-16) certification scopes that still cannot match a request: no seller_entity_id, or a registration
    reference without an internal registration key (scope id, state, jurisdiction, scenario only; no masked refs).

SAFETY
  * It issues SELECT statements only. A guard on the connection raises on anything else, and on PostgreSQL the
    session is opened read-only. There is no write and no DDL.
  * It refuses to run unless --database-url is given explicitly (it never reads backend/.env or any default).
  * It must be run by DevOps, against the database they choose, from a controlled host. It is never run by
    the development agent against anything remote.

Usage (DevOps, from backend/ with the venv active):
    python -m scripts.cert_flag_inventory --database-url postgresql://READONLY_USER@HOST/DB [--json]
"""
import argparse
import json
import sys
from collections import defaultdict

from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session

READ_ONLY_PREFIXES = ("select", "with")


class WriteAttempted(RuntimeError):
    """Raised if anything other than a SELECT reaches the connection."""


def guard_read_only(engine) -> None:
    @event.listens_for(engine, "before_cursor_execute")
    def _only_select(conn, cursor, statement, parameters, context, executemany):    # noqa: ANN001
        if not statement.lstrip().lower().startswith(READ_ONLY_PREFIXES):
            raise WriteAttempted(f"Refusing to run a non-SELECT statement: {statement[:60]!r}")


def make_engine(url: str):
    kwargs = {}
    if url.startswith(("postgresql", "postgres")):
        kwargs["connect_args"] = {"options": "-c default_transaction_read_only=on"}
    engine = create_engine(url, **kwargs)
    guard_read_only(engine)
    return engine


def collect(session: Session) -> dict:
    from app.modules.billing.models import IntegrationConnectionStatus, StripeConnectedAccount
    from app.modules.tax.enums import TenantApprovalStatus
    from app.modules.tax.models import EntityTaxActivation, SellerLegalEntity
    from app.modules.tax.registry_models import TaxJurisdiction

    orgs = defaultdict(lambda: {"seller_entities": defaultdict(int), "governed_activations": [], "stripe_active": False})
    for org_id, regime, country in session.query(SellerLegalEntity.organization_id, SellerLegalEntity.tax_regime,
                                                  SellerLegalEntity.country_code):
        key = f"{regime.name if hasattr(regime, 'name') else regime}:{country or '??'}"
        orgs[org_id]["seller_entities"][key] += 1
    rows = (session.query(EntityTaxActivation.organization_id, EntityTaxActivation.seller_entity_id,
                          TaxJurisdiction.code, EntityTaxActivation.transaction_class, EntityTaxActivation.mode)
            .join(TaxJurisdiction, TaxJurisdiction.id == EntityTaxActivation.jurisdiction_id)
            .filter(EntityTaxActivation.status == TenantApprovalStatus.APPROVED))
    for org_id, seller_id, code, cls, mode in rows:
        orgs[org_id]["governed_activations"].append(
            {"seller_entity_id": seller_id, "jurisdiction_code": code, "transaction_class": cls.value, "mode": mode.value})
    for (org_id,) in session.query(StripeConnectedAccount.organization_id).filter(
            StripeConnectedAccount.status == IntegrationConnectionStatus.ACTIVE,
            StripeConnectedAccount.charges_enabled.is_(True)):
        orgs[org_id]["stripe_active"] = True
    from app.modules.tax.certification_models import TaxCertificationScope as Scope

    unmatched = []
    for sid, state, code, scenario, seller, reg_ref, reg_id in session.query(
            Scope.id, Scope.state, Scope.jurisdiction_code, Scope.scenario, Scope.seller_entity_id,
            Scope.registration_ref, Scope.registration_entity_id).order_by(Scope.id):
        missing = (["seller_entity_id"] if seller is None else []) + (
            ["registration_entity_id"] if reg_ref and reg_id is None else [])
        if missing:
            unmatched.append({"scope_id": sid, "state": state.name if hasattr(state, "name") else str(state),
                              "jurisdiction_code": code, "scenario": scenario, "missing": missing})
    items = []
    for org_id in sorted(orgs):
        o = orgs[org_id]
        items.append({"organization_id": org_id, "seller_entities": dict(sorted(o["seller_entities"].items())),
                      "governed_activations": sorted(o["governed_activations"], key=lambda a: (
                          a["seller_entity_id"], a["jurisdiction_code"], a["transaction_class"])),
                      "stripe_connected_active": o["stripe_active"]})
    totals = {
        "organizations": len(items),
        "with_governed_activations": sum(1 for i in items if i["governed_activations"]),
        "governed_activations": sum(len(i["governed_activations"]) for i in items),
        "with_active_stripe": sum(1 for i in items if i["stripe_connected_active"]),
        "legacy_manual_seller_entities": sum(n for i in items for k, n in i["seller_entities"].items()
                                             if k.startswith("LEGACY_MANUAL")),
    }
    totals["scopes_unmatched"] = len(unmatched)
    totals["scopes_without_seller"] = sum(1 for u in unmatched if "seller_entity_id" in u["missing"])
    return {"totals": totals, "items": items, "unmatched_scopes": unmatched}


def render(result: dict) -> str:
    t = result["totals"]
    lines = ["Certification flag inventory (counts and ids only)",
             f"  organisations: {t['organizations']}",
             f"  with approved governed activations: {t['with_governed_activations']} ({t['governed_activations']} activations)",
             f"  with an active Stripe account (charges enabled): {t['with_active_stripe']}",
             f"  legacy manual seller entities (not gated now): {t['legacy_manual_seller_entities']}", ""]
    for i in result["items"]:
        lines.append(f"org {i['organization_id']}: stripe_active={i['stripe_connected_active']} "
                     f"sellers={i['seller_entities']}")
        for a in i["governed_activations"]:
            lines.append(f"    seller {a['seller_entity_id']} {a['jurisdiction_code']} {a['transaction_class']} {a['mode']}")
    lines.append("")
    lines.append(f"certification scopes that cannot match yet: {t['scopes_unmatched']} "
                 f"({t['scopes_without_seller']} without a seller; enforce is refused while any lacks a seller)")
    for u in result["unmatched_scopes"]:
        lines.append(f"    scope {u['scope_id']} {u['state']} {u['jurisdiction_code']} {u['scenario']} missing {u['missing']}")
    return "\n".join(lines)


def run(url: str) -> dict:
    engine = make_engine(url)
    with Session(engine) as session:
        return collect(session)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--database-url", required=False, default=None,
                        help="REQUIRED. The database to read. No default is used and backend/.env is never read.")
    parser.add_argument("--json", action="store_true", help="print JSON instead of text")
    args = parser.parse_args(argv)
    if not args.database_url:
        print("Refusing to run: pass --database-url explicitly (DevOps only; read-only).", file=sys.stderr)
        return 2
    result = run(args.database_url)
    print(json.dumps(result, indent=2) if args.json else render(result))
    return 0


if __name__ == "__main__":
    sys.exit(main())
