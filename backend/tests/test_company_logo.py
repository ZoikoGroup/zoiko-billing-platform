"""Item 312 (30 Dec 2026): a company logo uploaded as a file. PNG and JPG by their bytes, at most 1 MB, written again by the server;
printed on the PDF; read by nobody else's organization; every change audited."""
import io
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from PIL import Image, ImageDraw
from PIL.PngImagePlugin import PngInfo
from pypdf import PdfReader
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.dependencies import get_current_user
from app.core.exceptions import BadRequestException
from app.database import Base, get_db
from app.main import app
from app.modules.auth.models import UserRole
from app.modules.billing.models import BillingAuditLog, OrganizationLogo
from app.modules.billing.services import logo_service
from app.modules.billing.services.pdf_service import generate_invoice_pdf, generate_quote_pdf  # noqa: F401
from app.modules.billing.services.settings_service import BillingConfigurationService
from app.services.email_service import _get_org_branding
from tests.conftest import make_customer, make_invoice, make_invoice_item
from tests.test_tax_phase2_policy import _user, w  # noqa: F401


def picture(kind="PNG", size=(400, 200), box=(20, 20, 380, 180), colour="#1d4ed8", **save):
    im = Image.new("RGB", size, "white")
    ImageDraw.Draw(im).rectangle(box, fill=colour)
    out = io.BytesIO()
    im.save(out, format=kind, **save)
    return out.getvalue()


@pytest.fixture()
def db_session():
    """One shared connection: the routes run in another thread than the test."""
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(bind=engine)
    session = sessionmaker(bind=engine, autoflush=False, autocommit=False)()
    yield session
    session.close()
    engine.dispose()


@pytest.fixture()
def site(w):  # noqa: F811
    db = w["db"]
    w["admin"] = _user(db, "admin@logo.example", UserRole.ORG_ADMIN, w["org"].id)
    w["admin_b"] = _user(db, "admin-b@logo.example", UserRole.ORG_ADMIN, w["other"].id)
    w["fa"] = _user(db, "fa@logo.example", UserRole.FINANCE_APPROVER, w["org"].id)
    db.commit()
    app.dependency_overrides[get_db] = lambda: db
    client = TestClient(app)

    def as_(who):
        app.dependency_overrides[get_current_user] = lambda: w[who]
        return client

    yield {**w, "as": as_, "client": client}
    app.dependency_overrides.pop(get_db, None)
    app.dependency_overrides.pop(get_current_user, None)


def send(site, data, name="logo.png", kind="company", who="admin", mime="image/png"):
    return site["as"](who).post(f"/api/v1/logos/{kind}", files={"file": (name, data, mime)})


def config(site, org="org"):
    return BillingConfigurationService(site["db"]).get_configuration(site[org].id)


def pdf_images(site):
    db, org = site["db"], site["org"]
    customer = make_customer(db, org.id, code="C-LOGO")
    invoice = make_invoice(db, org.id, customer.id, total_amount="100.00", currency="GBP", invoice_number="L-1")
    item = make_invoice_item(db, org.id, invoice.id, unit_price="100.00", total="100.00")
    item.tax_amount = Decimal("0")
    db.commit()
    return [i.image for i in PdfReader(io.BytesIO(generate_invoice_pdf(invoice, customer, [item], config(site), db))).pages[0].images]


@pytest.mark.parametrize("kind,name,mime", [("PNG", "logo.png", "image/png"), ("JPEG", "logo.jpg", "image/jpeg")])
def test_a_png_and_a_jpg_are_accepted_served_and_printed(site, kind, name, mime, monkeypatch):
    monkeypatch.setattr("httpx.get", lambda *a, **k: pytest.fail("the PDF must not fetch our own logo over the network"))
    r = send(site, picture(kind), name, mime=mime)
    assert r.status_code == 200, r.text
    url = r.json()["url"]
    assert config(site).logo_url == url and "/api/v1/public/logos/" in url
    app.dependency_overrides.pop(get_current_user)                       # a mail program: nobody is signed in
    got = site["client"].get(url[url.index("/api/"):])
    assert got.status_code == 200 and got.headers["content-type"] == mime and got.headers["x-content-type-options"] == "nosniff"
    assert Image.open(io.BytesIO(got.content)).format == kind
    printed, = pdf_images(site)
    assert printed.convert("RGB").getpixel((printed.width // 2, printed.height // 2))[2] > 180          # our blue
    assert _get_org_branding(site["org"].id, db=site["db"])["own_logo_url"] == url                       # emails, quotes, public page


@pytest.mark.parametrize("data,name", [
    (b"MZ\x90\x00" + b"\0" * 200, "logo.png"),
    (b'<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>', "logo.svg"),
    (b"GIF89a" + b"\0" * 50, "logo.jpg"),
])
def test_a_renamed_program_an_svg_and_another_picture_type_are_refused(site, data, name):
    r = send(site, data, name)
    assert r.status_code == 400 and "PNG or JPG" in r.text
    assert site["db"].query(OrganizationLogo).count() == 0 and not config(site).logo_url


def test_a_damaged_an_empty_and_a_too_large_file_are_refused(site):
    assert "could not be read" in send(site, picture()[:60]).text
    assert send(site, b"").status_code == 400
    r = send(site, picture() + b"\0" * (1024 * 1024))
    assert r.status_code == 413 and "larger than 1 MB" in r.text
    assert site["db"].query(OrganizationLogo).count() == 0


def test_a_small_file_that_unpacks_into_a_huge_picture_is_refused_before_it_is_unpacked(monkeypatch):
    monkeypatch.setattr(logo_service, "MAX_PIXELS", 1000)
    with pytest.raises(BadRequestException, match="too many pixels"):
        logo_service.clean(picture())


def test_the_picture_is_written_again_without_what_was_hidden_in_it():
    info = PngInfo()
    info.add_text("Comment", "SECRET-GPS-51.5")
    clean = logo_service.clean(picture(pnginfo=info) + b"PK\x03\x04SECRET-ZIP")
    assert b"SECRET" not in clean["content"] and Image.open(io.BytesIO(clean["content"])).info == {}
    exif = Image.Exif()
    exif[0x010E] = "SECRET-CAMERA"
    assert b"SECRET" not in logo_service.clean(picture("JPEG", exif=exif))["content"]


def test_large_empty_margins_are_trimmed_and_small_ones_stay():
    wide = logo_service.clean(picture(size=(1000, 1000), box=(450, 480, 550, 520)))
    assert wide["trimmed"] and wide["width"] < 120 and wide["height"] < 60
    assert not logo_service.clean(picture(size=(400, 200), box=(2, 2, 397, 197)))["trimmed"]
    with pytest.raises(BadRequestException, match="looks empty"):
        logo_service.clean(picture(colour="white"))


def test_another_organization_cannot_read_replace_or_remove_it(site):
    url = send(site, picture()).json()["url"]
    token = logo_service.token_of(url)
    row = site["db"].query(OrganizationLogo).one()
    assert len(token) >= 43 and str(row.id) not in (token,)
    b = site["as"]("admin_b")
    for guess in (row.id, site["org"].id, "company", token[:-1], token.swapcase()):
        assert b.get(f"/api/v1/public/logos/{guess}").status_code == 404
    assert b.get("/billing/settings/config").json()["logo_url"] in (None, "")
    assert b.delete("/api/v1/logos/company").status_code == 200                 # its own (nothing there)
    assert send(site, picture(colour="red"), who="admin_b").status_code == 200  # its own too
    site["db"].refresh(row)
    assert row.organization_id == site["org"].id and config(site).logo_url == url
    # Even with the other organization's address typed as a link, its picture is never printed.
    other = config(site, "other")
    other.logo_url, other.invoice_logo_url = url, None
    assert logo_service.for_document(other, site["db"]) is None


def test_a_finance_approver_cannot_change_it_and_a_visitor_cannot_either(site):
    assert send(site, picture(), who="fa").status_code == 403
    assert site["as"]("fa").delete("/api/v1/logos/company").status_code == 403
    app.dependency_overrides.pop(get_current_user)
    assert site["client"].post("/api/v1/logos/company", files={"file": ("l.png", picture(), "image/png")}).status_code == 401


def test_replace_keeps_the_address_and_every_change_is_audited(site):
    db = site["db"]
    cfg = config(site)
    cfg.logo_url = "https://example.com/old.png"
    db.commit()
    first = send(site, picture()).json()["url"]
    second = send(site, picture("JPEG", colour="#b91c1c"), "new.jpg").json()["url"]
    assert first != second and logo_service.token_of(first) == logo_service.token_of(second)      # sent emails show the new one
    assert site["as"]("admin").delete("/api/v1/logos/company").json()["url"] is None
    assert db.query(OrganizationLogo).count() == 0 and config(site).logo_url is None
    assert site["client"].get(first[first.index("/api/"):]).status_code == 404
    rows = db.query(BillingAuditLog).filter(BillingAuditLog.entity_type == "OrganizationLogo").order_by(BillingAuditLog.id).all()
    assert [r.actor_id for r in rows] == [site["admin"].id] * 3 and all(r.timestamp for r in rows)
    assert rows[0].old_values == {"used_for": "company", "logo": "link", "url": "https://example.com/old.png"}
    assert rows[1].old_values["sha256"] == rows[0].new_values["sha256"] != rows[1].new_values["sha256"]
    assert rows[2].new_values == {"used_for": "company", "logo": None}
    assert logo_service.token_of(first) not in str([(r.old_values, r.new_values) for r in rows])


def test_the_invoice_logo_is_separate_and_a_typed_link_takes_over(site):
    send(site, picture())
    invoice = send(site, picture(colour="#15803d"), kind="invoice").json()["url"]
    assert config(site).invoice_logo_url == invoice != config(site).logo_url
    assert logo_service.for_document(config(site), site["db"]) == site["db"].query(OrganizationLogo).filter_by(kind="invoice").one().content
    BillingConfigurationService(site["db"]).update_configuration(site["org"].id, site["admin"].id, invoice_logo_url="https://example.com/i.png")
    assert [r.kind for r in site["db"].query(OrganizationLogo)] == ["company"]       # the unused picture is not kept
    assert logo_service.for_document(config(site), site["db"]) == "https://example.com/i.png"
    last = site["db"].query(BillingAuditLog).filter(BillingAuditLog.entity_type == "OrganizationLogo").order_by(BillingAuditLog.id.desc()).first()
    assert last.new_values["url"] == "https://example.com/i.png"
    BillingConfigurationService(site["db"]).update_configuration(site["org"].id, site["admin"].id, logo_url=config(site).logo_url, website="https://x.example")
    assert site["db"].query(OrganizationLogo).count() == 1                            # saving the page again keeps it
