"""The product code and the HSN/SAC code of an invoice or quotation line (item 365, 31 Dec 2026)."""
import re
from typing import Dict, Iterable, List, Optional

from sqlalchemy.orm import Session

NO_CODE = "—"
_DIGITS = re.compile(r"\d{4}|\d{6}|\d{8}")


def product_codes(db: Optional[Session], organization_id: Optional[int], product_ids: Iterable[Optional[int]]) -> Dict[int, dict]:
    """{product id: {"code", "hsn"}}. The HSN/SAC is the one on the product's approved tax code; without one, the product's own
    GST/VAT group when that holds a code. A group such as "STANDARD" is the name of a tax rate, never an HSN/SAC code."""
    from app.modules.billing.models import Product
    from app.modules.tax.enums import TenantApprovalStatus
    from app.modules.tax.models import ProductTaxClassification as PTC

    ids = {i for i in product_ids if i is not None}
    if db is None or not organization_id or not ids:
        return {}
    approved = dict(db.query(PTC.product_id, PTC.hsn_sac_code).filter(
        PTC.organization_id == organization_id, PTC.product_id.in_(ids), PTC.status == TenantApprovalStatus.APPROVED))
    out = {}
    for pid, code, group in db.query(Product.id, Product.code, Product.gst_vat_group).filter(
            Product.organization_id == organization_id, Product.id.in_(ids)):
        own = (group or "").strip()
        out[pid] = {"code": code, "hsn": approved.get(pid) or (own if _DIGITS.fullmatch(own) else None)}
    return out


def fit(code, width: float, font: str = "Helvetica", size: float = 9, smallest: float = 7) -> tuple:
    """(lines, font size) so that a code is never cut in the middle of a word: a smaller font first, then a new line after "-", "_",
    "/" or "."."""
    from reportlab.pdfbase.pdfmetrics import stringWidth

    text = str(code or "").strip()
    while size > smallest and stringWidth(text, font, size) > width:
        size -= 0.5
    lines: List[str] = [""]
    for piece in filter(None, re.findall(r"[^-_/.\s]*[-_/.\s]?", text)):
        if lines[-1] and stringWidth((lines[-1] + piece).rstrip(), font, size) > width:
            lines.append("")
        lines[-1] += piece
    longest = max(lines, key=len)
    while size > 4 and stringWidth(longest, font, size) > width:         # one very long word
        size -= 0.5
    return lines, size


def code_width(codes: Iterable, size: float = 9, least: float = 20, most: float = 32, padding: float = 3) -> float:
    """Millimetres the Code column needs for its longest code."""
    from reportlab.lib.units import mm
    from reportlab.pdfbase.pdfmetrics import stringWidth

    widest = max((stringWidth(str(c or ""), "Helvetica", size) / mm for c in codes), default=0)
    return min(max(least, widest + padding), most)
