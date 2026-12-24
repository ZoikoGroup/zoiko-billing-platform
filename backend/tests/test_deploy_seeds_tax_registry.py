"""Both deploys load the tax reference registry, and doing so on every deploy is safe.

Production showed "The United Kingdom tax registry is not loaded" on Set up a
country: no deploy ran scripts.seed_tax_registry --apply (staging ran it without
--apply, which is a dry run that rolls back).
"""
from pathlib import Path

import pytest
import yaml

from app.modules.tax.registry_models import TaxComponent, TaxJurisdiction, TaxRateStaging, TaxTypeDefinition
from app.modules.tax.registry_seed import seed_registry

WORKFLOWS = Path(__file__).resolve().parents[2] / ".github" / "workflows"


def _script(name):
    wf = yaml.safe_load((WORKFLOWS / name).read_text(encoding="utf-8"))
    step = [s for s in wf["jobs"]["deploy"]["steps"] if str(s.get("uses", "")).startswith("appleboy/ssh-action")][0]
    return step["with"]["script"]


@pytest.mark.parametrize("name", ["deploy.yml", "deploy-staging.yml"])
def test_deploy_applies_the_registry_seed_after_migrating(name):
    s = _script(name)
    assert "python -m scripts.seed_tax_registry --apply" in s
    assert s.index("alembic upgrade head") < s.index("python -m scripts.seed_tax_registry --apply")


def test_seeding_twice_adds_nothing_and_leaves_reviewer_work_alone(db_session):
    seed_registry(db_session)
    db_session.commit()
    assert db_session.query(TaxJurisdiction).filter_by(code="GB").count() == 1
    assert db_session.query(TaxTypeDefinition).filter_by(code="VAT").count() == 1
    assert db_session.query(TaxComponent).filter_by(code="GB-VAT").count() == 1

    staged = db_session.query(TaxRateStaging).order_by(TaxRateStaging.id).first()
    staged.reviewer_notes = "reviewer edited this"
    db_session.commit()
    before = {m.__tablename__: db_session.query(m).count()
              for m in (TaxJurisdiction, TaxTypeDefinition, TaxComponent, TaxRateStaging)}

    again = seed_registry(db_session)
    db_session.commit()

    assert set(again.values()) == {0}
    assert {m.__tablename__: db_session.query(m).count()
            for m in (TaxJurisdiction, TaxTypeDefinition, TaxComponent, TaxRateStaging)} == before
    db_session.refresh(staged)
    assert staged.reviewer_notes == "reviewer edited this"
