"""Fixture signatures as an approval gate (28 Dec 2026, item 36, decided by the Tax Lead).

A rule-pack version may be approved or published only when every fixture of that version is signed. A pending or a
rejected fixture blocks both. Only a decision made on this version's own code counts (``rule_pack_review``). A version
without any fixture has nothing to sign and is not blocked here. A version already published is never looked at again.
"""
from typing import Optional

from sqlalchemy.orm import Session

from app.modules.tax.policy_models import TaxRulePackVersion


def fixture_counts(db: Session, row: TaxRulePackVersion) -> dict:
    """Signed / rejected / pending over this version's fixtures (no case is run here)."""
    from app.modules.tax import rule_pack_review as rpr

    latest = rpr.counting_decisions(db, row)
    ids = [f["fixture_id"] for f in rpr.signable_fixtures(row)]
    signed = sum(1 for i in ids if latest.get(i, {}).get("decision") == "signed")
    rejected = sum(1 for i in ids if latest.get(i, {}).get("decision") == "rejected")
    return {"total": len(ids), "signed": signed, "rejected": rejected, "pending": len(ids) - signed - rejected}


def signoff_problem(db: Session, row: TaxRulePackVersion, action: str) -> Optional[str]:
    """Why ``action`` ("Approve" or "Publish") must wait, or None: "Approve needs all fixtures signed · 9 signed · 2 pending"."""
    c = fixture_counts(db, row)
    if c["signed"] == c["total"]:
        return None
    rejected = f" · {c['rejected']} rejected" if c["rejected"] else ""
    return f"{action} needs all fixtures signed · {c['signed']} signed{rejected} · {c['pending']} pending"


def require_signed(db: Session, row: TaxRulePackVersion, action: str) -> None:
    from app.modules.tax.registry_service import RegistryStateError

    problem = signoff_problem(db, row, action)
    if problem:
        raise RegistryStateError(problem)                    # 409
