"""Go/no-go: named sign-offs and the record (items 243 and 244, 30 Dec 2026).

Every gate, its state and its evidence are read from the records the Pilot readiness page already shows. A person adds only a
sign-off: GO or NO-GO, a reason and a link. The decision line is worked out from the gates and can't be typed, so the record
can't contradict itself. It approves nothing: activation still needs the release gates and the two pilot signatures.

A sign-off is an entry in the platform audit log (no table of its own). It counts only for the evidence that was there when it
was given; when that evidence changes, the gate waits for a new sign-off."""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from typing import Optional

from sqlalchemy.orm import Session

from app.core.exceptions import BadRequestException, ForbiddenException, NotFoundException
from app.core.people import person_label

SIGNED, EXPORTED = "TaxGoNoGoSignOff", "TaxGoNoGoExport"
GO, NO_GO, CONDITIONAL = "GO", "NO-GO", "CONDITIONAL GO"
PUBLISHER, SIGNATORY = "Tax Publisher", "Release Signatory"
#: Who the gate belongs to. When that person produced its evidence, somebody holding the other role signs it.
OWNER = {"sources": PUBLISHER, "rates": PUBLISHER, "rule_pack": PUBLISHER, "tax_codes": PUBLISHER, "market": PUBLISHER,
         "certification": SIGNATORY, "mfa": SIGNATORY, "stripe_connect": SIGNATORY, "pilots": SIGNATORY, "company": PUBLISHER,
         "pause_drill": SIGNATORY, "tenant_test": SIGNATORY}
#: Tests inside Zoiko: open ones allow a CONDITIONAL GO. Every other gate is mandatory.
INTERNAL = ("pause_drill", "tenant_test")
_PEOPLE = ("created_by_user_id", "maker_user_id", "checker_user_id", "publisher_user_id", "reviewer_user_id", "adopted_by_user_id",
           "created_by", "publisher_signed_by", "signatory_signed_by")
NOTICE = "Built from the records of the app. It approves nothing; activation still needs the release gates and the two pilot signatures."


def _people(*rows) -> set:
    return {getattr(r, c) for r in rows if r is not None for c in _PEOPLE if getattr(r, c, None)}


def _name(db: Session, user_id: Optional[int]) -> str:
    from app.modules.auth.models import User

    return person_label(db.get(User, user_id) if user_id else None, "a removed account")


def _producers(db: Session, key: str, country: str, drill: Optional[dict]) -> set:
    """The people whose work is this gate's evidence."""
    from app.modules.tax import country_setup, readiness_view as rv
    from app.modules.tax.enums import PlatformVersionStatus as P, RateVersionStatus
    from app.modules.tax.policy_models import TaxMarketAvailabilityVersion as Market, TaxRulePackVersion as Pack
    from app.modules.tax.policy_service import active_code_set, source_dependency_status
    from app.modules.tax.registry_models import TaxChangeApproval, TaxComponent, TaxLegalSourceRevision, TaxRateStaging, TaxRateVersion

    plan, cfg = country_setup.LAUNCH[country], country_setup.COUNTRIES[country]
    j, t = country_setup._refs(db, country)
    if key == "sources":
        return _people(*[db.get(TaxLegalSourceRevision, i) for ref in plan["sources"] if (i := source_dependency_status(db, ref)["source_id"])])
    if key == "rates" and j is not None and t is not None:
        out: set = set()
        for v in db.query(TaxRateVersion).join(TaxComponent, TaxComponent.id == TaxRateVersion.component_id).filter(
                TaxComponent.jurisdiction_id == j.id, TaxComponent.tax_type_id == t.id, TaxRateVersion.status == RateVersionStatus.ACTIVE):
            out |= _people(db.get(TaxChangeApproval, v.change_approval_id) if v.change_approval_id else None,
                           db.get(TaxRateStaging, v.staged_rate_id) if v.staged_rate_id else None)
        return out
    if key == "rule_pack":
        from app.modules.tax.rule_pack_review import counting_decisions

        row = db.query(Pack).filter(Pack.code == cfg["rule_pack"], Pack.version == plan["pack_version"], Pack.status == P.ACTIVE).first()
        return _people(row) | ({d["actor_id"] for d in counting_decisions(db, row).values()} if row is not None else set())
    if key == "tax_codes":
        return _people(active_code_set(db))
    if key == "market" and j is not None and t is not None:
        return _people(*db.query(Market).filter(Market.jurisdiction_id == j.id, Market.tax_type_id == t.id, Market.status == P.ACTIVE))
    if key == "pilots":
        from app.modules.tax.certification_models import TaxPilotTenant
        from app.modules.tax.pilot_service import _pilot_scopes

        scopes = [s.id for s in _pilot_scopes(db, plan["pilot_country"])]
        return _people(*db.query(TaxPilotTenant).filter(TaxPilotTenant.scope_id.in_(scopes or [0]), TaxPilotTenant.revoked_at.is_(None)))
    if key == "tenant_test":
        return {e.actor_id for e in rv._ticks(db, country).values() if e.metadata_.get("done")}
    if key == "pause_drill" and drill is not None:
        return {s["by_id"] for s in drill["log"]}
    return set()


# ── the pilot company ────────────────────────────────────────────────────

def _companies(db: Session, launch: dict) -> list:
    """The pilot companies of the country and the facts that are checked. Numbers stay masked, as everywhere at Zoiko."""
    from app.modules.tax import country_setup
    from app.modules.tax.enums import VerificationStatus
    from app.modules.tax.models import EntityTaxRegistration as Reg, SellerLegalEntity as E
    from app.modules.tax.number_check import METHODS
    from app.modules.tax.tenant_tax_service import view_registration

    country = launch["country"]
    j, t = country_setup._refs(db, country)
    out = []
    orgs = {p["organization_id"]: p["organization"] for p in launch["pilots"] if p["organization_id"]}
    for e in db.query(E).filter(E.organization_id.in_(orgs or {0: ""}), E.country_code == country, E.is_active.is_(True)).order_by(E.id):
        reg = (db.query(Reg).filter(Reg.seller_entity_id == e.id, Reg.jurisdiction_id == j.id, Reg.tax_type_id == t.id)
               .order_by(Reg.id.desc()).first()) if j is not None and t is not None else None
        address = ", ".join(x for x in (e.address_line1, e.city, e.subdivision_code, e.postal_code) if x)
        full = all((e.address_line1, e.city, e.postal_code))
        ok = reg is not None and reg.verification_status == VerificationStatus.VERIFIED and reg.check_state != "pending"
        said = (reg.verification_response or {}) if reg is not None and isinstance(reg.verification_response, dict) else {}
        number = view_registration(reg)["registration_number"] if reg is not None else None
        fields = [
            ("Legal name", e.legal_name, bool(e.legal_name)), ("Address", address or "not complete", full),
            ("Timezone", e.timezone or "not set", bool(e.timezone)),
            ("Tax number", number or "not recorded", reg is not None),
            ("Number checked", (f"{METHODS.get(reg.verification_method, reg.verification_method)}, {reg.verified_at:%Y-%m-%d}"
                                + (f", shown as {said['name']}" if said.get("name") else "")) if ok and reg.verified_at else
             "yes" if ok else "no check that says it is valid", ok),
            ("Tax", "automatic" if e.tax_regime.name == "GOVERNED" else "still manual", e.tax_regime.name == "GOVERNED")]
        out.append({"organization": orgs[e.organization_id], "name": e.legal_name or e.entity_code,
                    "fields": [{"label": a, "value": b, "verified": c} for a, b, c in fields]})
    return out


# ── the gates ────────────────────────────────────────────────────────────

def _sign_offs(db: Session, country: str) -> dict:
    """gate -> its newest sign-off."""
    from app.modules.super_admin.models import PlatformAuditLog as L

    rows = db.query(L).filter(L.entity_type == SIGNED).order_by(L.id)
    return {e.metadata_["gate"]: e for e in rows if (e.metadata_ or {}).get("country") == country}


def _fingerprint(gate: dict) -> str:
    return hashlib.sha256(json.dumps([gate["done"], gate["detail"], gate["evidence"]], sort_keys=True, default=str).encode()).hexdigest()


def _signers(db: Session) -> list:
    """Every active Tax Publisher and Release Signatory: (user, role words)."""
    from app.modules.auth.models import PlatformRole, User, UserRole

    out = []
    for role, words in ((PlatformRole.TAX_PUBLISHER, PUBLISHER), (PlatformRole.RELEASE_SIGNATORY, SIGNATORY)):
        out += [(u, words) for u in db.query(User).filter(User.role == UserRole.SUPER_ADMIN, User.is_active.is_(True),
                                                          User.holds_platform_role(role)).order_by(User.email)]
    return out


def _gates(db: Session, launch: dict, companies: list) -> list:
    from app.modules.tax import pause_drill

    country, drill = launch["country"], pause_drill.latest_done(db, launch["country"])
    ready = "/super-admin/pilot-readiness"
    rows = [{"key": r["key"], "label": r["label"], "done": r["done"], "detail": r["detail"], "evidence": r["evidence"], "link": r["link"]}
            for r in launch["rows"]]
    bad = [f"{c['name']}: {f['label'].lower()}, {f['value']}" for c in companies for f in c["fields"] if not f["verified"]]
    rows.append({"key": "company", "label": "Pilot company checked", "done": bool(companies) and not bad, "link": "/super-admin/tax-approvals",
                 "detail": "; ".join(bad) if bad else "Every field is recorded and the tax number was checked." if companies
                 else "No company of a named pilot is recorded in this country.",
                 "evidence": [{"text": f"{c['name']}: {f['label'].lower()}, {f['value']}", "by": None, "at": None, "link": None}
                              for c in companies for f in c["fields"]] if companies and not bad else []})
    rows.append({"key": "pause_drill", "label": "Pause rehearsed", "done": drill is not None, "link": ready,
                 "detail": f"Rehearsed on {drill['organization']}." if drill else "No finished rehearsal of Pause and Resume.",
                 "evidence": [{"text": s["label"] + (f": {s['result']}" if s["result"] else ""), "by": s["by"], "at": s["at"], "link": None}
                              for s in drill["log"]] if drill else []})
    test = launch["tenant_test"]["rows"]
    open_ = [r["label"] for r in test if not r["done"]]
    rows.append({"key": "tenant_test", "label": "Tenant test finished", "done": not open_, "link": ready,
                 "detail": f"Still open: {', '.join(open_)}." if open_ else "Every step is done.",
                 "evidence": [{"text": f"{r['label']}: {r['detail'] or 'done'}", "by": r["by"], "at": r["at"], "link": None} for r in test if r["done"]]})
    signed, people = _sign_offs(db, country), _signers(db)
    for g in rows:
        g.update(owner_role=OWNER[g["key"]], internal=g["key"] in INTERNAL, fingerprint=_fingerprint(g))
        makers = _producers(db, g["key"], country, drill)
        g["_makers"] = makers
        free = {u.id: (u, words) for u, words in people if u.id not in makers}
        g["who_can_sign"] = [person_label(u) for u, words in sorted(free.values(), key=lambda x: (x[1] != g["owner_role"], x[0].email))]
        e = signed.get(g["key"])
        g["sign_off"] = None if e is None else {
            "decision": e.metadata_["decision"], "by": _name(db, e.actor_id), "at": e.created_at.isoformat(), "reason": e.reason,
            "evidence_link": e.metadata_.get("evidence_link"), "current": e.metadata_.get("fingerprint") == g["fingerprint"]}
        s = g["sign_off"]
        g["state"] = ("no_go" if s and s["decision"] == NO_GO and s["current"] else "open" if not g["done"] else "go" if s and s["decision"] == GO and s["current"]
                      else "unsigned")
    return rows


def decide(gates: list) -> dict:
    """The one decision these gates allow, with why. Never typed by a person."""
    said_no = [g["label"] for g in gates if g["state"] == "no_go"]
    mandatory = [g["label"] for g in gates if not g["internal"] and g["state"] != "go"]
    tests = [g["label"] for g in gates if g["internal"] and g["state"] != "go"]
    if said_no:
        return {"decision": NO_GO, "why": f"Signed NO-GO: {', '.join(said_no)}."}
    if mandatory:
        return {"decision": NO_GO, "why": f"Mandatory gates without evidence and a named GO: {', '.join(mandatory)}."}
    if tests:
        return {"decision": CONDITIONAL, "why": f"Only these internal tests remain: {', '.join(tests)}."}
    return {"decision": GO, "why": "Every gate has evidence and a named GO."}


def build(db: Session, country: str, viewer=None) -> dict:
    from app.modules.tax import pause_drill, pilot_service

    launch = pilot_service.readiness(db, country)["launch"]
    if launch is None:
        raise NotFoundException("Country", country)
    companies = _companies(db, launch)
    gates = _gates(db, launch, companies)
    open_items = [{"gate": g["label"], "owner": g["owner_role"], "internal": g["internal"],
                   "what": g["detail"] if g["state"] == "open" else f"Signed NO-GO: {g['sign_off']['reason']}" if g["state"] == "no_go"
                   else "The evidence changed after the sign-off. Sign it again." if g["sign_off"] else "Waiting for a named sign-off."}
                  for g in gates if g["state"] != "go"]
    for g in gates:
        makers = g.pop("_makers")
        if viewer is not None:
            g["can_sign"], g["reason_if_not"] = _can_sign(viewer, makers)
    return {"country": launch["country"], "name": launch["name"], **decide(gates), "gates": gates, "companies": companies, "open_items": open_items,
            "pilots": [{"organization": p["organization"], "status": p["status"]} for p in launch["pilots"]],
            "drill": pause_drill.latest_done(db, launch["country"]), "generated_at": datetime.now(timezone.utc).isoformat(), "notice": NOTICE}


def _can_sign(user, makers: set) -> tuple:
    from app.modules.auth.models import PlatformRole

    if not (user.has_platform_role(PlatformRole.TAX_PUBLISHER) or user.has_platform_role(PlatformRole.RELEASE_SIGNATORY)):
        return False, "Only a Tax Publisher or a Release Signatory can sign."
    return (False, "You produced this gate's evidence, so someone else must sign it.") if user.id in makers else (True, None)


def sign(db: Session, actor, country: str, gate: str, *, decision: str, reason: str, evidence_link: Optional[str], fingerprint: str,
         before_change=None) -> dict:
    from app.modules.super_admin.audit_service import PlatformAuditService
    from app.modules.super_admin.models import PlatformAuditAction
    from app.modules.tax import pilot_service

    launch = pilot_service.readiness(db, country)["launch"]
    if launch is None:
        raise NotFoundException("Country", country)
    g = next((x for x in _gates(db, launch, _companies(db, launch)) if x["key"] == gate), None)
    if g is None:
        raise BadRequestException("Unknown gate.")
    ok, problem = _can_sign(actor, g["_makers"])
    if not ok:
        names = ", ".join(n for n in g["who_can_sign"])
        raise ForbiddenException(problem + (f" It can be signed by {names}." if names else " Nobody can sign it yet: ask for a second Release Signatory."))
    if g["fingerprint"] != fingerprint:
        raise BadRequestException("The evidence of this gate changed since you opened it. Reload and look again.")
    if decision == GO and not g["done"]:
        raise BadRequestException(f"This gate is still open: {g['detail']} It can only be signed NO-GO.")
    reason, link = (reason or "").strip(), (evidence_link or "").strip() or g["link"]
    if len(reason) < 10:
        raise BadRequestException("Give a reason of at least 10 characters.")
    if not ((link.startswith("/") and not link.startswith("//")) or link.startswith("https://")):
        raise BadRequestException("The evidence link must be a page of this app or start with https://.")
    if before_change is not None:
        before_change()
    PlatformAuditService(db).log_no_commit(
        actor_id=actor.id, actor_role="super_admin", action=PlatformAuditAction.SIGN if decision == GO else PlatformAuditAction.REJECT, entity_type=SIGNED,
        reason=reason, new_values={"gate": gate, "decision": decision, "evidence": g["evidence"]},
        metadata={"country": launch["country"], "gate": gate, "decision": decision, "evidence_link": link, "fingerprint": fingerprint})
    db.commit()
    return build(db, country, actor)


# ── the document ─────────────────────────────────────────────────────────

_STATE = {"go": "GO", "no_go": "NO-GO", "open": "Open", "unsigned": "Has evidence, not signed"}


def _when(iso: Optional[str]) -> str:
    if not iso:
        return ""
    d = datetime.fromisoformat(iso)
    return f"{d.day} {d:%b %Y}" + (f", {d:%H:%M} UTC" if "T" in iso else "")


def _content(r: dict, base_url: str) -> list:
    """The record as a list of ("h" | "p" | "table", …), shared by both formats."""
    def url(link):
        return f"{base_url}{link}" if link and link.startswith("/") else link or ""

    def proof(g):
        lines = [e["text"] + (f" ({', '.join(x for x in (e['by'], _when(e['at'])) if x)})" if e["by"] or e["at"] else "") for e in g["evidence"]]
        return "\n".join(lines) or g["detail"] or ""

    out = [("title", f"Go/no-go record: {r['name']}"), ("p", f"Made on {_when(r['generated_at'])} from the records of Zoiko Billing."),
           ("decision", f"Decision: {r['decision']}"), ("p", r["why"]), ("p", r["notice"]), ("h", "Pilot company")]
    if not r["companies"]:
        out.append(("p", "No company of a named pilot is recorded in this country."))
    for c in r["companies"]:
        out.append(("table", [f"{c['organization']}: {c['name']}", "Recorded", "Checked"],
                    [[f["label"], f["value"] or "", "yes" if f["verified"] else "NO"] for f in c["fields"]], (30, 52, 18)))
    out += [("h", "Gates"), ("table", ["Gate", "Status", "Evidence", "Link"],
                             [[g["label"] + (" (internal test)" if g["internal"] else ""), _STATE[g["state"]], proof(g), url(g["link"])] for g in r["gates"]], (24, 14, 40, 22)),
            ("h", "Open items")]
    out.append(("table", ["Gate", "What is open", "Owner"], [[i["gate"], i["what"] or "", i["owner"]] for i in r["open_items"]], (28, 50, 22))
               if r["open_items"] else ("p", "None."))
    signed = [g for g in r["gates"] if g["sign_off"]]
    out.append(("h", "Sign-offs"))
    out.append(("table", ["Gate", "Signed", "By", "When", "Reason and evidence"],
                [[g["label"], g["sign_off"]["decision"] + ("" if g["sign_off"]["current"] else " (evidence changed since: does not count)"), g["sign_off"]["by"],
                  _when(g["sign_off"]["at"]), f"{g['sign_off']['reason']}\n{url(g['sign_off']['evidence_link'])}"] for g in signed], (20, 14, 20, 16, 30))
               if signed else ("p", "None yet."))
    out.append(("h", "Pause rehearsal"))
    if r["drill"]:
        out.append(("p", f"Test organization: {r['drill']['organization']}."))
        out.append(("table", ["Step", "By", "When", "Result or reason"], [[s["label"], s["by"], _when(s["at"]), s["result"] or s["reason"] or ""] for s in r["drill"]["log"]],
                    (26, 24, 18, 32)))
    else:
        out.append(("p", "Not finished yet."))
    return out


def _pdf(content: list) -> bytes:
    import io
    from xml.sax.saxutils import escape

    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    styles, buffer, width = getSampleStyleSheet(), io.BytesIO(), A4[0] - 32 * mm
    cell, head = styles["BodyText"].clone("cell", fontSize=7.5, leading=9.5, wordWrap="CJK"), styles["BodyText"].clone("head", fontSize=7.5, leading=9.5, fontName="Helvetica-Bold")
    para = lambda text, style: Paragraph(escape(str(text)).encode("cp1252", "replace").decode("cp1252").replace("\n", "<br/>"), style)  # noqa: E731
    flow = []
    for kind, *rest in content:
        if kind == "table":
            columns, rows, share = rest
            t = Table([[para(c, head) for c in columns]] + [[para(c, cell) for c in row] for row in rows], colWidths=[width * s / 100 for s in share], repeatRows=1, splitInRow=1)
            t.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#CBD5E1")), ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#F1F5F9")), ("VALIGN", (0, 0), (-1, -1), "TOP")]))
            flow += [t, Spacer(1, 6)]
        else:
            flow.append(para(rest[0], styles[{"title": "Title", "h": "Heading2", "decision": "Heading1"}.get(kind, "BodyText")]))
    SimpleDocTemplate(buffer, pagesize=A4, leftMargin=16 * mm, rightMargin=16 * mm, topMargin=16 * mm, bottomMargin=16 * mm, title=content[0][1]).build(flow)
    return buffer.getvalue()


def _docx(content: list) -> bytes:
    """A plain Word file. Written directly (a .docx is a zip of XML), so no new library is needed."""
    import io
    import re
    import zipfile
    from xml.sax.saxutils import escape

    def text(value):
        clean = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", str(value))
        return "<w:br/>".join(f'<w:t xml:space="preserve">{escape(part)}</w:t>' for part in clean.split("\n"))

    def para(value, size=20, bold=False, after=100):
        return (f'<w:p><w:pPr><w:spacing w:after="{after}"/></w:pPr><w:r><w:rPr>{"<w:b/>" if bold else ""}<w:sz w:val="{size}"/></w:rPr>{text(value)}</w:r></w:p>')

    body = []
    for kind, *rest in content:
        if kind == "table":
            columns, rows, share = rest
            wide = [int(9600 * s / 100) for s in share]
            row = lambda cells, bold: "<w:tr>" + ("<w:trPr><w:tblHeader/></w:trPr>" if bold else "") + "".join(  # noqa: E731
                f'<w:tc><w:tcPr><w:tcW w:w="{w}" w:type="dxa"/></w:tcPr>{para(c, 16, bold, 0)}</w:tc>' for c, w in zip(cells, wide)) + "</w:tr>"
            edges = "".join(f'<w:{e} w:val="single" w:sz="4" w:color="CBD5E1"/>' for e in ("top", "left", "bottom", "right", "insideH", "insideV"))
            body.append(f'<w:tbl><w:tblPr><w:tblW w:w="9600" w:type="dxa"/><w:tblBorders>{edges}</w:tblBorders><w:tblLayout w:type="fixed"/></w:tblPr><w:tblGrid>'
                        + "".join(f'<w:gridCol w:w="{w}"/>' for w in wide) + "</w:tblGrid>" + row(columns, True) + "".join(row(r, False) for r in rows) + "</w:tbl>" + para("", 8))
        else:
            body.append(para(rest[0], {"title": 36, "h": 26, "decision": 32}.get(kind, 20), kind != "p"))
    ns = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
    top = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", top + '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                   '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/></Types>')
        z.writestr("_rels/.rels", top + '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" '
                   'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/></Relationships>')
        z.writestr("word/document.xml", f'{top}<w:document {ns}><w:body>{"".join(body)}<w:sectPr><w:pgSz w:w="11906" w:h="16838"/>'
                   '<w:pgMar w:top="1000" w:right="1100" w:bottom="1000" w:left="1100" w:header="500" w:footer="500" w:gutter="0"/></w:sectPr></w:body></w:document>')
    return out.getvalue()


FORMATS = {"pdf": (_pdf, "application/pdf"), "docx": (_docx, "application/vnd.openxmlformats-officedocument.wordprocessingml.document")}


def export(db: Session, actor, country: str, fmt: str) -> tuple:
    """(bytes, media type, file name). Each export is logged with its decision and SHA-256."""
    from app.config import settings
    from app.modules.super_admin.audit_service import PlatformAuditService
    from app.modules.super_admin.models import PlatformAuditAction

    if fmt not in FORMATS:
        raise BadRequestException("Choose PDF or Word.")
    record = build(db, country)
    make, media = FORMATS[fmt]
    data = make(_content(record, (getattr(settings, "FRONTEND_URL", "") or "").rstrip("/")))
    name = f"go-no-go-{record['country']}-{record['generated_at'][:10]}.{fmt}"
    PlatformAuditService(db).log_no_commit(
        actor_id=actor.id, actor_role="super_admin", action=PlatformAuditAction.CREATE, entity_type=EXPORTED,
        metadata={"country": record["country"], "decision": record["decision"], "filename": name, "sha256": hashlib.sha256(data).hexdigest()})
    db.commit()
    return data, media, name
