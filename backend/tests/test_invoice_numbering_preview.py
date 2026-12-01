"""The Invoice Settings number preview comes from the backend's own numbering
logic, so it equals the number the next invoice really gets."""

from datetime import datetime

import pytest

from app.core.exceptions import BadRequestException
from app.modules.billing.services.invoice_service import InvoiceService
from app.modules.billing.services.settings_service import BillingConfigurationService
from tests.conftest import make_organization


def _org(db, code, **cfg):
    org = make_organization(db, code=code)
    svc = BillingConfigurationService(db)
    svc.get_configuration(org.id)
    if cfg:
        svc.update_configuration(org.id, 1, **cfg)
    return org


@pytest.mark.parametrize("fmt,expected_tpl", [
    ("PREFIX-{SEQ}", "ACME-{seq}"),
    ("PREFIX-{YYYY}-{SEQ}", "ACME-{y}-{seq}"),
    ("PREFIX-{YYYYMM}-{SEQ}", "ACME-{y}{m}-{seq}"),
    ("PREFIX-{YYYY}-{MM}-{SEQ}", "ACME-{y}-{m}-{seq}"),
    ("PREFIX-{MM}-{YYYY}-{SEQ}", "ACME-{m}-{y}-{seq}"),
])
def test_preview_equals_the_number_the_next_invoice_gets(db_session, fmt, expected_tpl):
    org = _org(db_session, f"NP{abs(hash(fmt)) % 10000}", invoice_prefix="ACME-", invoice_number_format=fmt)
    svc = InvoiceService(db_session)
    now = datetime.utcnow()
    expected = expected_tpl.format(y=now.strftime("%Y"), m=now.strftime("%m"), seq="00001")
    assert svc.preview_invoice_number(org.id)["next_number"] == expected
    assert svc.preview_invoice_number(org.id)["next_number"] == expected         # previewing consumes nothing
    assert svc._generate_invoice_number(org.id) == expected                       # the real number is identical
    assert svc._generate_invoice_number(org.id).endswith("00002")


def test_preview_uses_unsaved_form_values_and_rejects_bad_ones(db_session):
    org = _org(db_session, "NPFORM", invoice_prefix="INV-")
    svc = InvoiceService(db_session)
    year = datetime.utcnow().strftime("%Y")
    out = svc.preview_invoice_number(org.id, prefix="BILL-", number_format="PREFIX-{YYYY}-{SEQ}", sequence_reset="never")
    assert out["next_number"] == f"BILL-{year}-00001" and out["padding"] == 5
    assert svc.preview_invoice_number(org.id)["next_number"].startswith("INV-")   # nothing was saved
    with pytest.raises(BadRequestException):
        svc.preview_invoice_number(org.id, number_format="nonsense")
