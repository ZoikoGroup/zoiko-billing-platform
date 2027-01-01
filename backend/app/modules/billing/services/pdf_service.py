"""
PDF generation for invoices and quotations, attached to outgoing billing emails.
Uses reportlab (already a project dependency — see payroll/service.py for the
payslip-generation precedent).
"""

from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from io import BytesIO
from typing import Any, List, Optional, Union
from app.modules.billing.services import issued_details, line_codes
from app.modules.billing.services.issuing_company import issuing_config
from app.modules.billing.services.logo_service import for_document as logo_for_document
from app.modules.billing.utils.document_dates import styled
from app.modules.billing.services.document_prefs import prefs_from_config

from app.modules.billing.utils.currency_utils import get_currency_decimal_digits, round_money


def _tax_label() -> str:
    """The org's tax label ("GST", "VAT"...) when its document preferences apply, else "Tax"."""
    from app.modules.billing.utils.money_display import current_prefs

    return current_prefs()["tax_label"] or "Tax"


def _code_cell(code, width_mm: float, style):
    """A product or HSN/SAC code that never breaks in the middle of a word (item 365)."""
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.platypus import Paragraph

    lines, size = line_codes.fit(code, (width_mm - 3) * mm, size=style.fontSize)
    return Paragraph("<br/>".join(_xml(line) for line in lines), ParagraphStyle(style.name, parent=style, fontSize=size))


def _drop_tax_column(table_data, widths, tax_index: int = 5):
    """Tax column hidden when Tax settings say not to show tax on documents."""
    from app.modules.billing.utils.money_display import current_prefs

    if not current_prefs()["hide_tax_column"]:
        return table_data, widths
    return [[c for i, c in enumerate(row) if i != tax_index] for row in table_data],         [w for i, w in enumerate(widths) if i != tax_index]


def _is_compact() -> bool:
    """Invoicing -> Invoice Template = Compact (applies to PDF, email and public page)."""
    from app.modules.billing.utils.money_display import current_prefs

    prefs = current_prefs()
    return "compact" in (prefs["template"], prefs.get("pdf_template"))   # PDF Template or Invoice Template


def _compact_columns(table_data, widths):
    """Compact template: no Code / HSN columns (indices 0 and 2); the freed
    width goes to the description. Applied after the tax column is dropped
    or kept, so it only touches the leading columns."""
    if not _is_compact():
        return table_data, widths
    freed = widths[0] + widths[2]
    new_widths = [w for i, w in enumerate(widths) if i not in (0, 2)]
    new_widths[0] += freed
    return [[c for i, c in enumerate(row) if i not in (0, 2)] for row in table_data], new_widths


def _align_from() -> int:
    return 1 if _is_compact() else 3


def _fmt_money(value: Any, currency: str = "") -> str:
    # Billing Configuration currency precision / symbol position when the
    # document is built inside money_display(config) (utils/money_display.py).
    from app.modules.billing.utils.money_display import display_number, with_currency

    try:
        amount = display_number(value or 0, currency)
    except (TypeError, ValueError, ArithmeticError):
        amount = "0.00"
    return with_currency(amount, currency).strip()


def _document_currency(record_currency: Optional[str], org_config: Any = None) -> str:
    """A document's own currency always wins. If it's genuinely missing,
    fall back to the organization's actual configured currency (already
    loaded into org_config by the caller) rather than a hardcoded "USD" --
    that would mislabel every document for an INR/EUR/AED organization.
    org_config itself is only ever absent when a caller didn't have one to
    pass in at all, which is the true last-resort case."""
    if record_currency:
        return record_currency
    base_currency = getattr(org_config, "base_currency", None) if org_config is not None else None
    if base_currency:
        return base_currency.value if hasattr(base_currency, "value") else str(base_currency)
    return "USD"


def _fmt_date(value: Any) -> str:
    if not value:
        return ""
    if hasattr(value, "strftime"):
        from app.modules.billing.utils.document_dates import current_date

        return current_date(value)
    return str(value)


def _fmt_inr_grouped(value: Any) -> str:
    """Format a number with Indian digit grouping (e.g. 48,500.00 → 48,500.00;
    1,00,000 → 1,00,000)."""
    from app.modules.billing.utils.money_display import display_digits

    digits = display_digits("INR")
    try:
        val = f"{float(value or 0):.{digits}f}"
    except (TypeError, ValueError, ArithmeticError):
        return "0.00"
    neg = ""
    if val.startswith("-"):
        neg, val = "-", val[1:]
    int_part, _, frac = val.partition(".")
    sep = "." if frac else ""
    if len(int_part) <= 3:
        return f"{neg}{int_part}{sep}{frac}"
    head, tail = int_part[:-3], int_part[-3:]
    groups = []
    while head:
        groups.insert(0, head[-2:])
        head = head[:-2]
    return f"{neg}{','.join(groups)},{tail}.{frac}"


def _fmt_inr(value: Any, currency: str = "") -> str:
    if (currency or "").upper() == "INR":
        from app.modules.billing.utils.money_display import with_currency

        return with_currency(_fmt_inr_grouped(value), "INR")
    return _fmt_money(value, currency)


# (one, many, one hundredth, hundredths). A currency that is not listed prints its code: "One hundred SEK and 50/100 only".
_CURRENCY_WORDS = {
    "INR": ("rupee", "rupees", "paisa", "paise"), "GBP": ("pound", "pounds", "penny", "pence"),
    "USD": ("dollar", "dollars", "cent", "cents"), "EUR": ("euro", "euros", "cent", "cents"),
    "AUD": ("Australian dollar", "Australian dollars", "cent", "cents"),
    "NZD": ("New Zealand dollar", "New Zealand dollars", "cent", "cents"),
    "CAD": ("Canadian dollar", "Canadian dollars", "cent", "cents"),
    "SGD": ("Singapore dollar", "Singapore dollars", "cent", "cents"),
}
_ONES = ["", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven", "twelve", "thirteen",
         "fourteen", "fifteen", "sixteen", "seventeen", "eighteen", "nineteen"]
_TENS = ["", "", "twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety"]


def _under_hundred(n: int) -> str:
    return _ONES[n] if n < 20 else "-".join(filter(None, [_TENS[n // 10], _ONES[n % 10]]))


def _whole_in_words(n: int, indian: bool) -> str:
    """120 -> "one hundred and twenty". Indian: lakh and crore; otherwise thousand, million, billion."""
    if n == 0:
        return "zero"
    scales = ((10 ** 7, "crore"), (10 ** 5, "lakh"), (1000, "thousand"), (100, "hundred")) if indian else (
        (10 ** 12, "trillion"), (10 ** 9, "billion"), (10 ** 6, "million"), (1000, "thousand"), (100, "hundred"))
    parts = []
    for size, name in scales:
        count, n = divmod(n, size)
        if count:
            parts.append(f"{_whole_in_words(count, indian)} {name}")
    if n:
        parts.append(("and " if parts else "") + _under_hundred(n))
    return " ".join(parts)


def _amount_in_words(value: Any, currency: str = "") -> str:
    """The invoice total in words, in the document's own currency (item 114): "One hundred and twenty pounds only",
    "Five thousand and eighty-three dollars and fifty cents only"; rupees with lakh/crore. No currency: rupees."""
    code = (currency or "").strip().upper() or "INR"
    from app.modules.tax.currencies import iso_minor_units

    decimals = iso_minor_units(code)
    decimals = 2 if decimals is None else decimals
    try:
        amount = Decimal(str(value or 0)).quantize(Decimal(1).scaleb(-decimals), rounding=ROUND_HALF_UP)
    except (InvalidOperation, ValueError):
        amount = Decimal(0)
    sign, amount = ("minus ", -amount) if amount < 0 else ("", amount)
    whole = int(amount)
    fraction = int((amount - whole).scaleb(decimals))
    words = f"{sign}{_whole_in_words(whole, code == 'INR')}"
    names = _CURRENCY_WORDS.get(code)
    if names:
        words += f" {names[0] if whole == 1 else names[1]}"
        if fraction:
            words += f" and {_under_hundred(fraction)} {names[2] if fraction == 1 else names[3]}"
    else:
        words += f" {code}" + (f" and {fraction:0{decimals}d}/{10 ** decimals}" if fraction else "")
    return f"{words[0].upper()}{words[1:]} only"


def _fetch_logo_flowable(logo_url: Union[bytes, str, None], max_width_mm: float = 35, max_height_mm: float = 18):
    """
    Best-effort fetch of the organization's logo (a plain external URL configured
    in Billing Settings) for the PDF header, scaled to fit within max_width/
    max_height while preserving aspect ratio. Returns a reportlab Image flowable,
    or None if there's no URL configured, the URL is unreachable, or the content
    isn't a valid image — PDF generation must never fail because of a broken
    logo URL (same fail-open policy already used for the rest of this module).
    """
    if not logo_url:
        return None
    try:
        import httpx
        from reportlab.lib.units import mm
        from reportlab.platypus import Image
        from PIL import Image as PILImage

        if isinstance(logo_url, bytes):                 # an uploaded logo (item 312): the picture itself, nothing to fetch
            raw = BytesIO(logo_url)
        else:
            resp = httpx.get(logo_url, timeout=5.0, follow_redirects=True)
            resp.raise_for_status()
            raw = BytesIO(resp.content)
        pil_img = PILImage.open(raw)
        pil_img.load()
        width_px, height_px = pil_img.size
        if width_px <= 0 or height_px <= 0:
            return None

        max_w, max_h = max_width_mm * mm, max_height_mm * mm
        aspect = width_px / height_px
        draw_w, draw_h = max_w, max_w / aspect
        if draw_h > max_h:
            draw_h = max_h
            draw_w = max_h * aspect

        raw.seek(0)
        return Image(raw, width=draw_w, height=draw_h)
    except Exception:
        return None


def _split_rows(tax_split, currency: str) -> List[tuple]:
    """(label, amount text) per India GST component for the totals block: 'CGST 9%', 'SGST 9%' or 'IGST 18%'."""
    rows = []
    for e in tax_split or []:
        rate = e["rate_percent"].normalize()
        rate_text = format(rate, "f")
        rows.append((f'{e["label"]} {rate_text}%', _fmt_inr(e["tax_amount"], currency)))
    return rows


def _irp_flowables(einvoice: Optional[dict], width: float) -> list:
    """The IRP block of a printed document: IRN, acknowledgement and the authority-signed QR when registered; a
    plain 'registration pending' note while the authority has not answered. Nothing for a document that is not an
    IRN document (no record). The signed QR is the authority's signed payload, drawn as a QR code unchanged."""
    if not einvoice:
        return []
    from reportlab.graphics.barcode.qr import QrCodeWidget
    from reportlab.graphics.shapes import Drawing
    from reportlab.lib import colors
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.platypus import Paragraph, Spacer, Table, TableStyle

    base = getSampleStyleSheet()["Normal"]
    title = ParagraphStyle("IrpTitle", parent=base, fontSize=9.5, leading=12, fontName="Helvetica-Bold")
    text = ParagraphStyle("IrpText", parent=base, fontSize=8.5, leading=11.5, textColor=colors.HexColor("#4B5563"))
    state = einvoice.get("state")
    lines = [Paragraph("e-Invoice (IRP)", title)]
    if state == "REGISTERED" and einvoice.get("irn"):
        lines.append(Paragraph(f'<b>IRN</b>: {einvoice["irn"]}', text))
        if einvoice.get("ack_no"):
            lines.append(Paragraph(f'<b>Ack No</b>: {einvoice["ack_no"]}', text))
        if einvoice.get("ack_date"):
            lines.append(Paragraph(f'<b>Ack Date</b>: {_fmt_date(einvoice["ack_date"])}', text))
    elif state == "CANCELLED":
        lines.append(Paragraph("The IRN of this document has been cancelled.", text))
        if einvoice.get("irn"):
            lines.append(Paragraph(f'<b>IRN</b>: {einvoice["irn"]}', text))
    else:
        lines.append(Paragraph("Waiting for e-invoice registration.", text))      # no placeholder for the IRN or QR
    cells = [lines]
    widths = [width]
    if state == "REGISTERED" and einvoice.get("signed_qr"):
        qr = QrCodeWidget(einvoice["signed_qr"])
        x1, y1, x2, y2 = qr.getBounds()
        size = 32 * mm
        drawing = Drawing(size, size, transform=[size / (x2 - x1), 0, 0, size / (y2 - y1), 0, 0])
        drawing.add(qr)
        cells = [lines, drawing]
        widths = [width - 38 * mm, 36 * mm]
    block = Table([cells], colWidths=widths)
    block.setStyle(TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("BOX", (0, 0), (-1, -1), 0.5, colors.HexColor("#E5E7EB")),
        ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#F9FAFB")),
        ("LEFTPADDING", (0, 0), (-1, -1), 6), ("TOPPADDING", (0, 0), (-1, -1), 4), ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
    ]))
    return [Spacer(1, 3 * mm), block]


def _build_document(
    title: str,
    document_number: str,
    accent_color: str,
    org_name: str,
    org_address_lines: List[str],
    customer_name: str,
    customer_address_lines: List[str],
    detail_rows: List[tuple],
    item_rows: List[tuple],
    currency: str,
    subtotal: Any,
    discount_amount: Any,
    tax_amount: Any,
    total_amount: Any,
    org_logo_url: Optional[str] = None,
    shipping_amount: Any = None,
    round_off: Any = None,
    notes: Optional[str] = None,
    footer_text: Optional[str] = None,
    item_headers: Optional[List[str]] = None,
    item_widths: Optional[List[float]] = None,
    footer_lines: Optional[List[str]] = None,
    tax_split: Optional[list] = None,
    einvoice: Optional[dict] = None,
    uk_table: Optional[tuple] = None,
    uk_totals: Optional[List[tuple]] = None,
    uk_statements: Optional[List[str]] = None,
    reference_line: Optional[str] = None,
) -> bytes:
    """uk_table / uk_totals / uk_statements are given only for a UK VAT credit note (UK Part A); without them the
    document is exactly what it was."""
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.units import mm
    from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
    from reportlab.platypus import (
        SimpleDocTemplate, Table, TableStyle, Paragraph, Spacer,
    )

    buffer = BytesIO()
    doc = SimpleDocTemplate(
        buffer, pagesize=A4,
        topMargin=20 * mm, bottomMargin=20 * mm, leftMargin=18 * mm, rightMargin=18 * mm,
    )
    styles = getSampleStyleSheet()
    title_style = ParagraphStyle("DocTitle", parent=styles["Title"], textColor=colors.HexColor(accent_color), fontSize=20)
    normal = styles["Normal"]
    small = ParagraphStyle("Small", parent=styles["Normal"], fontSize=9, textColor=colors.HexColor("#6b7280"))
    bold = ParagraphStyle("Bold", parent=styles["Normal"], fontSize=11, fontName="Helvetica-Bold")

    elements = []
    # leading for the 14pt name, so it does not overlap the line under it (item 107: every document of this layout)
    org_name_style = ParagraphStyle("OrgName", parent=bold, fontSize=14, leading=18)
    org_text_block = [Paragraph(org_name or "Zoiko Billing", org_name_style)]
    for line in org_address_lines:
        if line:
            org_text_block.append(Paragraph(line, small))

    logo_flowable = _fetch_logo_flowable(org_logo_url)
    if logo_flowable is not None:
        # Logo on the right, org name/address text on the left — mirrors the
        # on-screen invoice preview's layout so the printed document isn't a
        # surprise. Text is always kept (not replaced by the logo) so the PDF
        # still identifies the org even if the logo fails to render for the
        # recipient's PDF viewer.
        logo_header = Table(
            [[org_text_block, logo_flowable]],
            colWidths=[120 * mm, 50 * mm],
        )
        logo_header.setStyle(TableStyle([
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("ALIGN", (1, 0), (1, 0), "RIGHT"),
        ]))
        elements.append(logo_header)
    else:
        elements.extend(org_text_block)

    elements.append(Spacer(1, 10 * mm))
    if reference_line:           # Australian adjustment note: the title stands alone, our own number goes under it
        elements.append(Paragraph(title, title_style))
        elements.append(Paragraph(_xml(reference_line), ParagraphStyle("DocReference", parent=bold, alignment=1)))
    else:
        elements.append(Paragraph(f"{title} {document_number}", title_style))
    elements.append(Spacer(1, 6 * mm))

    bill_to = [Paragraph("Bill To:", bold), Paragraph(customer_name or "", normal)]
    for line in customer_address_lines:
        if line:
            bill_to.append(Paragraph(line, small))

    detail_table_data = [[Paragraph(f"<b>{label}</b>", small), Paragraph(str(value), normal)] for label, value in detail_rows]
    header_table = Table(
        [[bill_to, detail_table_data]],
        colWidths=[90 * mm, 80 * mm],
    )
    header_table.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP")]))
    elements.append(header_table)
    elements.append(Spacer(1, 8 * mm))

    headers = item_headers or ["Description", "Qty", "Unit Price", "Tax", "Total"]
    tax_header = _tax_label()
    col_widths = item_widths or [70 * mm, 20 * mm, 30 * mm, 25 * mm, 25 * mm]

    def _cell_for(header, desc, qty, unit_price, tax, total):
        cells = {
            "Description": Paragraph(str(desc), normal),
            "Item": Paragraph(str(desc), normal),
            "Qty": str(qty),
            "Unit Price": _fmt_money(unit_price),
            "Rate": _fmt_money(unit_price),
            "Tax": _fmt_money(tax),
            "Total": _fmt_money(total),
            "Amount": _fmt_money(total),
        }
        return cells[header]

    table_data = [headers] + [
        [_cell_for(h, desc, qty, unit_price, tax, total) for h in headers]
        for desc, qty, unit_price, tax, total in item_rows
    ]
    if uk_table is not None:                    # (headers, rows of cell text, widths in mm)
        uk_headers, uk_rows, uk_widths = uk_table
        table_data = [uk_headers] + [[Paragraph(_xml(r[0]), normal)] + list(r[1:]) for r in uk_rows]
        col_widths = [w * mm for w in uk_widths]
    items_table = Table(table_data, colWidths=col_widths, repeatRows=1)
    items_table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor(accent_color)),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("FONTSIZE", (0, 0), (-1, -1), 9),
        ("ALIGN", (1, 0), (-1, -1), "RIGHT"),
        ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#e5e7eb")),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f9fafb")]),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING", (0, 0), (-1, -1), 6),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
    ]))
    elements.append(items_table)
    for statement in uk_statements or []:
        elements.append(Spacer(1, 2 * mm))
        elements.append(Paragraph(f"<b>{_xml(statement)}</b>", normal))
    elements.append(Spacer(1, 6 * mm))

    totals_data = [
        ["Subtotal", _fmt_money(subtotal, currency)],
        ["Discount", _fmt_money(discount_amount, currency)],
        [_tax_label(), _fmt_money(tax_amount, currency)],
    ]
    if uk_totals is not None:
        totals_data = [list(r) for r in uk_totals[:-1]]
    for label, amount in _split_rows(tax_split, currency):          # India GST: CGST / SGST (UTGST) / IGST
        totals_data.append([f"   {label}", amount])
    if shipping_amount:
        totals_data.append(["Shipping", _fmt_money(shipping_amount, currency)])
    if round_off:
        totals_data.append(["Round Off", _fmt_money(round_off, currency)])
    totals_data.append(list(uk_totals[-1]) if uk_totals is not None else ["Total", _fmt_money(total_amount, currency)])
    totals_table = Table(totals_data, colWidths=[130 * mm, 40 * mm], hAlign="RIGHT")
    totals_table.setStyle(TableStyle([
        ("ALIGN", (1, 0), (1, -1), "RIGHT"),
        ("FONTSIZE", (0, 0), (-1, -1), 10),
        ("FONTNAME", (0, -1), (-1, -1), "Helvetica-Bold"),
        ("FONTSIZE", (0, -1), (-1, -1), 12),
        ("LINEABOVE", (0, -1), (-1, -1), 0.75, colors.HexColor(accent_color)),
        ("TOPPADDING", (0, -1), (-1, -1), 6),
    ]))
    elements.append(totals_table)
    elements.extend(_irp_flowables(einvoice, doc.width))

    if notes:
        elements.append(Spacer(1, 8 * mm))
        elements.append(Paragraph("<b>Notes</b>", small))
        elements.append(Paragraph(notes, normal))

    if footer_text:
        elements.append(Spacer(1, 10 * mm))
        elements.append(Paragraph(footer_text, small))

    if footer_lines:
        elements.append(Spacer(1, 10 * mm))
        for line in footer_lines:
            if line:
                elements.append(Paragraph(line, small))

    doc.build(elements)
    return buffer.getvalue()


def _org_legal_entity(org_config, company_name: str = "") -> str:
    """Build the org's legal-entity string (company name plus any registration
    numbers) mirroring the email branding block."""
    reg_parts = []
    for label, value in (
        ("business registration", getattr(org_config, "business_registration_number", None)),
        ("GST", getattr(org_config, "gst_number", None)),
        ("VAT", getattr(org_config, "vat_number", None)),
        ("PAN", getattr(org_config, "pan_number", None)),
        ("TIN", getattr(org_config, "tin_number", None)),
    ):
        if value:
            reg_parts.append(f"{label} no. {value}")
    if reg_parts:
        return f"{company_name} — {', '.join(reg_parts)}"
    return company_name


def _config_numbers(org_config) -> list:
    return [getattr(org_config, f, None) for f in ("business_registration_number", "gst_number", "vat_number",
                                                   "pan_number", "tin_number")]


def _identifier_lines(db, document, customer, org_config):
    """R3 follow-up 2: the seller's and the buyer's FULL tax numbers for a legal document (never masked here)."""
    from app.modules.billing.services import document_identifiers as ids

    organization_id = getattr(document, "organization_id", None) or getattr(org_config, "organization_id", None)
    seller = ids.seller_tax_lines(db, organization_id, document, _config_numbers(org_config))
    buyer = ids.buyer_tax_lines(db, organization_id, customer,
                                [getattr(customer, "gst_number", None), getattr(customer, "vat_number", None)])
    return seller, buyer


def _org_billing_address(org_config) -> str:
    if not org_config:
        return ""
    return ", ".join(filter(None, [
        getattr(org_config, "address_line1", None),
        getattr(org_config, "address_line2", None),
        getattr(org_config, "city", None),
        getattr(org_config, "state", None),
        getattr(org_config, "postal_code", None),
        getattr(org_config, "country", None),
    ]))


def _org_address_lines(org_config) -> List[str]:
    if not org_config:
        return []
    from app.modules.billing.services.document_prefs import prefs_from_config

    registration = prefs_from_config(org_config).registration_line   # Tax tab: "GSTIN: ..."
    return [
        getattr(org_config, "address_line1", None),
        getattr(org_config, "address_line2", None),
        ", ".join(filter(None, [
            getattr(org_config, "city", None),
            getattr(org_config, "state", None),
            getattr(org_config, "postal_code", None),
        ])),
        getattr(org_config, "country", None),
        getattr(org_config, "website", None),
        registration or (getattr(org_config, "gst_number", None) or getattr(org_config, "vat_number", None)
                         or getattr(org_config, "business_registration_number", None)),
    ]


def _gradient_rect(canvas, x, y, width, height, color_start, color_end, steps=48):
    """Fill a rectangle with a horizontal linear gradient by drawing `steps`
    vertical slices that interpolate between color_start and color_end (both
    reportlab Color objects). reportlab has no native CSS-style gradient
    fill, so this mirrors the email header's linear-gradient(135deg, #2563EB,
    #7C3AED) banner as closely as flat PDF drawing allows."""
    slice_w = width / steps
    for i in range(steps):
        t = i / (steps - 1) if steps > 1 else 0
        r = color_start.red + (color_end.red - color_start.red) * t
        g = color_start.green + (color_end.green - color_start.green) * t
        b = color_start.blue + (color_end.blue - color_start.blue) * t
        canvas.setFillColorRGB(r, g, b)
        canvas.rect(x + i * slice_w, y, slice_w + 0.5, height, stroke=0, fill=1)


def _draw_page_background(canvas, doc, page_color="#F4F4F4", card_border="#E5E7EB", card_inset_mm=10):
    """Fills the page with a light gray background and draws the white "card"
    panel behind the content. Drawn on the canvas (not as a flowable Table
    wrapping the content) so it repeats on every page independent of how the
    content paginates — the previous approach nested every invoice flowable
    inside a single Table cell, which made ReportLab treat the whole invoice
    as one unsplittable block and raise a LayoutError as soon as an invoice
    had enough line items to overflow one page."""
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.units import mm
    inset = card_inset_mm * mm
    canvas.saveState()
    canvas.setFillColor(colors.HexColor(page_color))
    canvas.rect(0, 0, A4[0], A4[1], stroke=0, fill=1)
    canvas.setFillColor(colors.white)
    canvas.setStrokeColor(colors.HexColor(card_border))
    canvas.rect(inset, inset, A4[0] - 2 * inset, A4[1] - 2 * inset, stroke=1, fill=1)
    canvas.restoreState()


def _org_on_trial(db, organization_id) -> bool:
    """True while the org's own Zoiko subscription is in its free trial (or the
    post-trial recovery window). PDFs generated then carry a trial banner so a
    trial document can't be mistaken for one issued by a paying account.
    Never raises: a lookup failure just means "no banner", never a failed PDF."""
    if db is None or not organization_id:
        return False
    try:
        from app.modules.commercial.enums import CommercialSubscriptionStatus
        from app.modules.commercial.models import CommercialAccount, CommercialSubscription

        return (
            db.query(CommercialSubscription.id)
            .join(CommercialAccount, CommercialAccount.id == CommercialSubscription.commercial_account_id)
            .filter(
                CommercialAccount.organization_id == organization_id,
                CommercialSubscription.status.in_([
                    CommercialSubscriptionStatus.TRIALING,
                    CommercialSubscriptionStatus.TRIAL_RECOVERY,
                ]),
            )
            .first()
            is not None
        )
    except Exception:  # noqa: BLE001
        return False


def _draw_trial_banner(canvas, doc):
    """Amber strip across the top of the page plus a faint diagonal TRIAL
    watermark. Drawn on the canvas after the page background so it repeats on
    every page and sits above the card without moving any content."""
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.units import mm

    width, height = A4
    strip_h = 8 * mm
    canvas.saveState()
    canvas.setFillColor(colors.HexColor("#F59E0B"))
    canvas.rect(0, height - strip_h, width, strip_h, stroke=0, fill=1)
    canvas.setFillColor(colors.HexColor("#1F2937"))
    canvas.setFont("Helvetica-Bold", 8.5)
    canvas.drawCentredString(
        width / 2, height - strip_h + 2.6 * mm,
        "FREE TRIAL ACCOUNT  -  This document was generated during a Zoiko Billing free trial",
    )
    canvas.translate(width / 2, height / 2)
    canvas.rotate(45)
    canvas.setFillColor(colors.HexColor("#F59E0B"))
    canvas.setFillAlpha(0.10)
    canvas.setFont("Helvetica-Bold", 88)
    canvas.drawCentredString(0, -30, "TRIAL")
    canvas.restoreState()


def invoice_watermark_text(prefs, status) -> Optional[str]:
    """The Invoicing "Invoice Watermark" text; when it is empty, DRAFT / PAID /
    VOID by status. Only when the org's document preferences apply (existing
    organizations keep their current, watermark-free PDFs)."""
    if not prefs.applied:
        return None
    if (prefs.watermark or "").strip():
        return prefs.watermark.strip()[:40]
    st = str(getattr(status, "value", status) or "").lower()
    return {"draft": "DRAFT", "paid": "PAID", "cancelled": "VOID", "void": "VOID"}.get(st)


EINVOICE_DRAFT_TEXT = "DRAFT - NOT A TAX INVOICE"


def _draw_watermark(canvas, doc, text: str):
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4

    width, height = A4
    canvas.saveState()
    canvas.translate(width / 2, height / 2)
    canvas.rotate(35)
    canvas.setFillColor(colors.HexColor("#94A3B8"))
    canvas.setFillAlpha(0.14)
    canvas.setFont("Helvetica-Bold", 84 if len(text) <= 8 else 52)
    canvas.drawCentredString(0, 0, text)
    canvas.restoreState()


def _draw_einvoice_draft_strip(canvas, trial: bool):
    """On every page of a draft that needs an Indian e-invoice. At the bottom when the trial banner has the top."""
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.units import mm

    width, height = A4
    strip = 8 * mm
    y = 0 if trial else height - strip
    canvas.saveState()
    canvas.setFillColor(colors.HexColor("#B91C1C"))
    canvas.rect(0, y, width, strip, stroke=0, fill=1)
    canvas.setFillColor(colors.white)
    canvas.setFont("Helvetica-Bold", 9)
    canvas.drawCentredString(width / 2, y + 2.6 * mm, EINVOICE_DRAFT_TEXT)
    canvas.restoreState()


POWERED_BY = "Powered by Zoiko Billing"


def _draw_powered_by(canvas):
    """One small grey line in the bottom margin, under the card and away from the seller's own details (item 368)."""
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.units import mm

    canvas.saveState()
    canvas.setFillColor(colors.HexColor("#4B5563"))
    canvas.setFont("Helvetica", 7)
    canvas.drawCentredString(A4[0] / 2, 4.5 * mm, POWERED_BY)
    canvas.restoreState()


def _draw_page(canvas, doc, trial: bool = False, watermark: Optional[str] = None, einvoice_draft: bool = False):
    _draw_page_background(canvas, doc)
    if watermark:
        _draw_watermark(canvas, doc, watermark)
    if trial:
        _draw_trial_banner(canvas, doc)
    if einvoice_draft:
        _draw_einvoice_draft_strip(canvas, trial)



def _xml(text: Any) -> str:
    from xml.sax.saxutils import escape

    return escape(str(text if text is not None else ""))


def _nonzero(value: Any) -> bool:
    try:
        return value is not None and Decimal(str(value)) != 0
    except Exception:  # noqa: BLE001
        return False


def _uk_items_table(item_rows, currency, p, header_style, cell_style, panel, border, zebra, tax_word="VAT"):
    """UK Part A, G1: Description, Qty, Unit price, VAT rate, Net amount, VAT, Total. Built on its own (never through
    the index-based _drop_tax_column / _compact_columns / _align_from); the header row repeats on every page."""
    from reportlab.lib import colors
    from reportlab.lib.enums import TA_RIGHT
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.platypus import Table, TableStyle

    money = ParagraphStyle("UkMoney", parent=cell_style, fontSize=8, leading=10, alignment=TA_RIGHT)
    head_r = ParagraphStyle("UkHeadR", parent=header_style, fontSize=8.5, leading=10.5, alignment=TA_RIGHT)
    head_l = ParagraphStyle("UkHeadL", parent=header_style, fontSize=8.5, leading=10.5)
    widths = [41, 11, 25, 18, 24, 23, 25]                          # = 167 mm, the usable width
    data = [[p("Description", head_l)] + [p(h, head_r) for h in
                                         ("Qty", "Unit price", f"{tax_word} rate", "Net amount", tax_word, "Total")]]
    for row in item_rows:
        desc = _xml(row.get("description"))
        if row.get("code"):
            lines, size = line_codes.fit(row.get("code"), (widths[0] - 3) * mm, size=7, smallest=6)
            desc += f'<br/><font size="{size}" color="#6B7280">{"<br/>".join(_xml(line) for line in lines)}</font>'
        unit = _xml(_fmt_inr(row.get("unit_price"), currency))
        if row.get("inclusive"):
            unit += f'<br/><font size="7" color="#6B7280">incl. {tax_word}</font>'
        data.append([
            p(desc, cell_style),
            p(_xml(row.get("qty") or "1"), money),
            p(unit, money),
            p(_xml(row.get("rate_label")), money),
            p(_xml(_fmt_inr(row.get("net"), currency)), money),
            p(_xml(row["tax_text"] if row.get("tax_text") else _fmt_inr(row.get("tax"), currency)), money),
            p(_xml(_fmt_inr(row.get("total"), currency)), money),
        ])
    table = Table(data, colWidths=[w * mm for w in widths], repeatRows=1, hAlign="LEFT")
    table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), panel),
        ("LINEBELOW", (0, 0), (-1, 0), 0.75, border),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, zebra]),
        ("GRID", (0, 0), (-1, -1), 0.5, border),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
        ("LEFTPADDING", (0, 0), (-1, -1), 3),
        ("RIGHTPADDING", (0, 0), (-1, -1), 3),
    ]))
    return table


import logging as _logging

logger = _logging.getLogger(__name__)


def _governed_quotation_without_tax(db, quotation) -> bool:
    """D-UKD-15: a quotation of a governed seller whose latest VAT result is held (NOT_DETERMINED). Its PDF then says
    "Not worked out yet" instead of printing a typed rate. A quotation with no result (made before switch-on) is
    unchanged."""
    try:
        from app.modules.tax.auto_quote import latest_quotation_quote
        from app.modules.tax.determination_service import entity_regime
        from app.modules.tax.enums import COMMITTABLE_QUOTE_STATUSES, EntityTaxRegime

        org = getattr(quotation, "organization_id", None)
        if db is None or org is None or entity_regime(
                db, org, getattr(quotation, "seller_entity_id", None)) != EntityTaxRegime.GOVERNED:
            return False
        quote = latest_quotation_quote(db, org, quotation.id)
        return quote is not None and quote.status not in COMMITTABLE_QUOTE_STATUSES
    except Exception:
        logger.warning("D-UKD-15: could not check governed VAT for a quotation PDF", exc_info=True)
        return False


def _governed_draft_without_tax(db, invoice) -> bool:
    """D-UKD-14: a draft of a governed seller whose latest tax result is held (NOT_DETERMINED). Its lines
    carry no rate yet; the PDF must say so instead of 0%. Issued invoices and manual sellers are never affected."""
    try:
        from app.modules.billing.models import InvoiceStatus
        from app.modules.tax.enums import COMMITTABLE_QUOTE_STATUSES
        from app.modules.tax.issuance_gate import is_governed
        from app.modules.tax.quote_models import TaxQuote

        if db is None or getattr(invoice, "status", None) != InvoiceStatus.DRAFT or not is_governed(db, invoice):
            return False
        quote = (db.query(TaxQuote).filter(TaxQuote.organization_id == invoice.organization_id,
                                           TaxQuote.document_type == "invoice", TaxQuote.document_id == invoice.id)
                 .order_by(TaxQuote.id.desc()).first())
        # no result yet (a draft from before switch-on keeps its typed rates, as Part A prints them): unchanged
        return quote is not None and quote.status not in COMMITTABLE_QUOTE_STATUSES
    except Exception:  # noqa: BLE001 - the PDF never fails because of this check
        logger.warning("pdf: could not check the tax result of invoice %s", getattr(invoice, "id", None), exc_info=True)
        return False


def _uk_invoice_totals(uk, currency, subtotal, discount, discount_percentage, shipping, tax, round_off, total,
                       p, row_style, bold_style):
    """UK Part A, G2: Subtotal, Discount, Shipping, Total excluding VAT, the separate no-VAT totals (para 16.5),
    VAT, Round off, Total. Every figure is stored; Total excluding VAT = total - VAT - round off. Without a discount or
    shipping the Subtotal is the same line, so it is left out (item 394)."""
    terms = uk.seller.terms                   # "VAT" for a UK seller, "GST" for an Australian one
    word = terms.tax
    rows = [[p("Subtotal", row_style), p(_fmt_inr(subtotal, currency), row_style)]] \
        if _nonzero(discount) or _nonzero(shipping) else []
    if _nonzero(discount):
        label = "Discount"
        if _nonzero(discount_percentage):
            from app.modules.billing.services.uk_vat_document import rate_text

            label = f"Discount ({rate_text(discount_percentage)})"
        rows.append([p(label, row_style), p(_fmt_inr(discount, currency), row_style)])
    if _nonzero(shipping):
        rows.append([p("Shipping", row_style), p(_fmt_inr(shipping, currency), row_style)])
    rows.append([p(f"Total excluding {word}", row_style), p(_fmt_inr(uk.total_excluding_vat, currency), row_style)])
    if getattr(uk, "vat_not_worked_out", False) and getattr(uk, "prices_include_tax", False):      # item 394
        return rows[:-1] + [[p(word, row_style), p("Not worked out yet", row_style)],
                            [p(f"Total including {word}", bold_style), p(_fmt_inr(total, currency), bold_style)]]
    if getattr(uk, "vat_not_worked_out", False):
        # D-UKD-14: a governed draft whose VAT is held. Unknown VAT is never printed as 0% or as "no VAT charged".
        rows.append([p(word, row_style), p("Not worked out yet", row_style)])
        rows.append([p(f"Total before {word}", bold_style), p(_fmt_inr(total, currency), bold_style)])
        return rows
    suffix = " before invoice discount" if uk.no_vat_before_invoice_discount else ""
    for label, value in ((terms.zero_total, uk.zero_rated_total),
                         (terms.exempt_total, uk.exempt_total),
                         (f"Supplies with no {word} charged{suffix}", uk.no_vat_total)):
        if value is not None:
            rows.append([p(label, row_style), p(_fmt_inr(value, currency), row_style)])
    rows.append([p(word, row_style), p(_fmt_inr(tax or 0, currency), row_style)])
    if _nonzero(round_off):
        rows.append([p("Round off", row_style), p(_fmt_inr(round_off, currency), row_style)])
    rows.append([p("Total", bold_style), p(_fmt_inr(total, currency), bold_style)])
    return rows

def _build_invoice_document(
    org_name: str,
    org_lines: List[str],
    customer_name: str,
    customer_lines: List[str],
    invoice_label: str,
    invoice_number: str,
    po_number: str,
    currency: str,
    issue_date: str,
    due_date: str,
    payment_terms: str,
    balance_due: Any,
    item_rows: List[dict],
    subtotal: Any,
    discount: Any,
    tax: Any,
    total: Any,
    amount_paid: Any,
    bank_rows: List[tuple],
    terms_list: List[str],
    notes: str,
    org_logo_url: Optional[str] = None,
    org_footer_lines: Optional[List[str]] = None,
    trial: bool = False,
    shipping: Any = None,
    watermark: Optional[str] = None,
    einvoice_draft: bool = False,
    tax_split: Optional[list] = None,
    einvoice: Optional[dict] = None,
    uk: Any = None,
    tax_point: Optional[str] = None,
    discount_percentage: Any = None,
    round_off: Any = None,
    extra_meta: Optional[List[tuple]] = None,
    signature_text: Optional[str] = None,
) -> bytes:
    """Render an invoice PDF matching the on-screen React preview design:
    purple accent, status pill, Code/HSN item table, Indian amount-in-words,
    payment details and terms. Used only for invoices; other billing documents
    keep `_build_document`."""
    from reportlab.lib import colors
    from reportlab.lib.enums import TA_CENTER, TA_LEFT, TA_RIGHT
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.platypus import (
        SimpleDocTemplate, Table, TableStyle, Paragraph, Spacer, HRFlowable, Flowable,
    )

    INK = colors.HexColor("#1F2937")
    MUTED = colors.HexColor("#6B7280")
    FAINT = colors.HexColor("#6B7280")
    ACCENT = colors.HexColor("#2563EB")
    ACCENT_END = colors.HexColor("#7C3AED")
    HIGHLIGHT_BG = colors.HexColor("#F8FAFC")
    ORANGE = colors.HexColor("#EA580C")
    BORDER = colors.HexColor("#E5E7EB")
    ZEBRA = colors.HexColor("#FAFAFA")
    PANEL = colors.HexColor("#F9FAFB")

    class _HeaderBanner(Flowable):
        """Full-width blue-to-purple gradient banner mirroring the
        "invoice issued" email's header row: the seller's name."""

        def __init__(self, width, height, org_label):
            super().__init__()
            self.width = width
            self.height = height
            self.org_label = org_label

        def draw(self):
            c = self.canv
            _gradient_rect(c, 0, 0, self.width, self.height, ACCENT, ACCENT_END)

            c.setFillColor(colors.white)
            c.setFont("Helvetica-Bold", 13)
            c.drawString(6 * mm, self.height / 2 - 1.6 * mm, self.org_label or "Zoiko Billing")     # the seller alone (item 368)

    buffer = BytesIO()
    doc = SimpleDocTemplate(
        buffer, pagesize=A4,
        # 20mm = the 10mm card inset drawn by _draw_page_background plus a
        # 10mm content padding inside the card, matching the old Table's
        # LEFTPADDING/RIGHTPADDING/TOPPADDING/BOTTOMPADDING of 10mm.
        topMargin=10 * mm, bottomMargin=10 * mm, leftMargin=20 * mm, rightMargin=20 * mm,
        title=f"{invoice_label} {invoice_number}",
        author=org_name,
    )
    styles = getSampleStyleSheet()

    def p(text, style):
        return Paragraph(text or "", style)

    org_name_style = ParagraphStyle("OrgName", parent=styles["Normal"], fontSize=14, leading=17, fontName="Helvetica-Bold", textColor=INK)
    org_line_style = ParagraphStyle("OrgLine", parent=styles["Normal"], fontSize=8.5, leading=11.5, textColor=MUTED)
    invoice_label_style = ParagraphStyle("InvoiceLabel", parent=styles["Normal"], fontSize=9, leading=11, textColor=FAINT)
    invoice_number_style = ParagraphStyle("InvoiceNumber", parent=styles["Normal"], fontSize=16, leading=19, fontName="Helvetica-Bold", textColor=INK)
    pill_style = ParagraphStyle("Pill", parent=styles["Normal"], fontSize=8, leading=10, fontName="Helvetica-Bold", textColor=colors.white, backColor=ACCENT, borderPadding=4, alignment=TA_CENTER)
    meta_label_style = ParagraphStyle("MetaLabel", parent=styles["Normal"], fontSize=8, leading=10, textColor=FAINT)
    meta_value_style = ParagraphStyle("MetaValue", parent=styles["Normal"], fontSize=9, leading=11, textColor=INK)
    section_label_style = ParagraphStyle("SectionLabel", parent=styles["Normal"], fontSize=9, leading=11, textColor=FAINT)
    balance_style = ParagraphStyle("Balance", parent=styles["Normal"], fontSize=11, leading=13, fontName="Helvetica-Bold", textColor=ACCENT)
    table_header_style = ParagraphStyle("THead", parent=styles["Normal"], fontSize=9, leading=11, fontName="Helvetica-Bold", textColor=INK)
    cell_style = ParagraphStyle("Cell", parent=styles["Normal"], fontSize=9, leading=11, textColor=INK)
    cell_muted_style = ParagraphStyle("CellMuted", parent=styles["Normal"], fontSize=9, leading=11, textColor=MUTED)
    cell_faint_style = ParagraphStyle("CellFaint", parent=styles["Normal"], fontSize=9, leading=11, textColor=FAINT)
    word_style = ParagraphStyle("Word", parent=styles["Normal"], fontSize=9, leading=12, textColor=MUTED)
    total_row_style = ParagraphStyle("TotalRow", parent=styles["Normal"], fontSize=10, leading=12, textColor=INK, alignment=TA_RIGHT)
    total_bold_style = ParagraphStyle("TotalBold", parent=styles["Normal"], fontSize=10.5, leading=12.5, fontName="Helvetica-Bold", textColor=INK, alignment=TA_RIGHT)
    total_accent_style = ParagraphStyle("TotalAccent", parent=styles["Normal"], fontSize=12, leading=14, fontName="Helvetica-Bold", textColor=ACCENT, alignment=TA_RIGHT)
    panel_title_style = ParagraphStyle("PanelTitle", parent=styles["Normal"], fontSize=9.5, leading=12, fontName="Helvetica-Bold", textColor=INK)
    panel_text_style = ParagraphStyle("PanelText", parent=styles["Normal"], fontSize=8.5, leading=11.5, textColor=MUTED)
    footer_style = ParagraphStyle("Footer", parent=styles["Normal"], fontSize=8, leading=10.5, textColor=FAINT, alignment=TA_CENTER)
    sig_caption_style = ParagraphStyle("SigCaption", parent=styles["Normal"], fontSize=8.5, leading=11, textColor=MUTED, alignment=TA_CENTER)

    def meta_block(label, value):
        return [p(label, meta_label_style), p(value or "N/A", meta_value_style)]

    elements = []

    # ---- Gradient banner: mirrors the "invoice issued" email header ----
    elements.append(_HeaderBanner(doc.width, 18 * mm, org_name))
    elements.append(Spacer(1, 5 * mm))

    # ---- Amount Due highlight: mirrors the email's highlight box ----
    amount_due_block = [
        p("AMOUNT DUE", ParagraphStyle("AmountDueLabel", parent=styles["Normal"], fontSize=8, leading=10, fontName="Helvetica-Bold", textColor=MUTED)),
        Spacer(1, 1.5 * mm),
        p(_fmt_inr(balance_due, currency), ParagraphStyle("AmountDueValue", parent=styles["Normal"], fontSize=18, leading=21, fontName="Helvetica-Bold", textColor=INK)),
        Spacer(1, 1.5 * mm),
        p(f"Payment is due by {due_date}" if due_date else "Payment due on receipt", ParagraphStyle("AmountDueDue", parent=styles["Normal"], fontSize=9, leading=11, fontName="Helvetica-Bold", textColor=ORANGE)),
    ]
    amount_due_box = Table([["", amount_due_block]], colWidths=[1.5 * mm, doc.width - 1.5 * mm])
    amount_due_box.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (0, 0), ACCENT),
        ("BACKGROUND", (1, 0), (1, 0), HIGHLIGHT_BG),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("LEFTPADDING", (0, 0), (0, 0), 0),
        ("RIGHTPADDING", (0, 0), (0, 0), 0),
        ("LEFTPADDING", (1, 0), (1, 0), 8),
        ("TOPPADDING", (0, 0), (-1, -1), 5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
    ]))
    elements.append(amount_due_box)
    elements.append(Spacer(1, 5 * mm))

    # ---- Header: org block (left) + invoice meta (right) ----
    org_block = [p(org_name or "Zoiko Billing", org_name_style)]
    for line in org_lines:
        if line:
            org_block.append(p(line, org_line_style))
    org_cell = Table([[org_block]], colWidths=[95 * mm])
    org_cell.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP")]))

    right_cells = []
    logo_flowable = _fetch_logo_flowable(org_logo_url, max_width_mm=30, max_height_mm=14)
    if logo_flowable is not None:
        logo_holder = Table([[logo_flowable]], colWidths=[70 * mm])
        logo_holder.setStyle(TableStyle([("ALIGN", (0, 0), (-1, -1), "RIGHT")]))
        right_cells.append(logo_holder)
    right_cells.append(p(invoice_label, invoice_label_style))
    right_cells.append(Spacer(1, 1 * mm))
    right_cells.append(p(invoice_number, invoice_number_style))
    right_cells.append(Spacer(1, 3 * mm))
    right_cells.append(Table(
        ([] if uk is not None and uk.seller.is_gb and not po_number else [meta_block("PO Number", po_number)]) + [meta_block("Currency", currency)],
        colWidths=[35 * mm, 35 * mm],
        hAlign="RIGHT",
    ))
    right_cells.append(Spacer(1, 1 * mm))
    right_meta = Table([[right_cells]], colWidths=[72 * mm])
    right_meta.setStyle(TableStyle([
        ("ALIGN", (0, 0), (-1, -1), "RIGHT"),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
    ]))

    header_table = Table([[org_cell, right_meta]], colWidths=[95 * mm, 72 * mm])
    header_table.setStyle(TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 0),
        ("RIGHTPADDING", (0, 0), (-1, -1), 0),
        ("TOPPADDING", (0, 0), (-1, -1), 0),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 0),
    ]))
    elements.append(header_table)
    elements.append(Spacer(1, 4 * mm))
    elements.append(HRFlowable(width="100%", thickness=0.75, color=BORDER))
    elements.append(Spacer(1, 4 * mm))

    # ---- Bill To (left) + meta grid (right) ----
    bill_block = [p("Bill To", section_label_style), Spacer(1, 1.5 * mm)]
    bill_block.append(p(customer_name or "", ParagraphStyle("CustName", parent=org_line_style, fontName="Helvetica-Bold", textColor=INK, fontSize=9.5, leading=12)))
    for line in customer_lines:
        if line:
            bill_block.append(p(line, org_line_style))
    bill_cell = Table([[bill_block]], colWidths=[95 * mm])
    bill_cell.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP")]))

    meta_rows = [meta_block("Issue Date", issue_date)]
    if uk is not None and tax_point:                    # UK Part A, G3: the time of supply when it is not the issue date
        meta_rows.append(meta_block("Tax point (time of supply)", tax_point))
    meta_rows += [
        meta_block("Due Date", due_date),
        *([] if uk is not None and uk.seller.is_gb and not payment_terms else [meta_block("Payment Terms", payment_terms)]),
        [p("Balance Due", meta_label_style), p(_fmt_inr(balance_due, currency), balance_style)],
    ]
    meta_rows[1:1] = [meta_block(label, value) for label, value in extra_meta or []]     # India: rule 46(n) and (p)
    meta_grid = Table(meta_rows, colWidths=[36 * mm, 36 * mm])
    meta_grid.setStyle(TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("TOPPADDING", (0, 0), (-1, -1), 3),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
        ("LEFTPADDING", (0, 0), (-1, -1), 2),
        ("RIGHTPADDING", (0, 0), (-1, -1), 2),
        ("BACKGROUND", (0, 0), (-1, -1), PANEL),
    ]))
    meta_cell = Table([[meta_grid]], colWidths=[72 * mm])
    meta_cell.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP")]))

    billto_table = Table([[bill_cell, meta_cell]], colWidths=[95 * mm, 72 * mm])
    billto_table.setStyle(TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 0),
        ("RIGHTPADDING", (0, 0), (-1, -1), 0),
        ("TOPPADDING", (0, 0), (-1, -1), 0),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 0),
    ]))
    elements.append(billto_table)
    elements.append(Spacer(1, 5 * mm))

    # ---- Items table ----
    if uk is not None:
        elements.append(_uk_items_table(item_rows, currency, p, table_header_style, cell_style, PANEL, BORDER, ZEBRA,
                                        uk.seller.terms.tax))
        if item_rows and all(row.get("inclusive") for row in item_rows):
            elements.append(Spacer(1, 1.5 * mm))
            elements.append(p(f"Prices include {uk.seller.terms.tax}", cell_style))
        elements.append(Spacer(1, 4 * mm))
    code_w = line_codes.code_width([] if _is_compact() else [row.get("code") for row in item_rows])      # item 365: a code stays whole
    desc_w, hsn_w, qty_w, price_w, tax_w, total_w = 64 - code_w, 19, 12, 25, 20, 27
    item_col_widths = [code_w, desc_w, hsn_w, qty_w, price_w, tax_w, total_w]
    table_data = [
        [p("Code", table_header_style), p("Description", table_header_style), p("HSN/SAC", table_header_style),
         p("Qty", table_header_style), p("Unit Price", table_header_style), p(_tax_label(), table_header_style), p("Total", table_header_style)],
    ]
    for row in ([] if uk is not None else item_rows):
        table_data.append([
            _code_cell(row.get("code"), code_w, cell_faint_style),
            p(str(row.get("description") or ""), cell_style),
            _code_cell(row.get("hsn") or line_codes.NO_CODE, hsn_w, cell_faint_style),
            p(str(row.get("qty") or "1"), cell_style),
            p(_fmt_inr(row.get("unit_price"), currency), cell_style),
            p(_fmt_inr(row.get("tax"), currency), cell_style),
            p(_fmt_inr(row.get("total"), currency), cell_style),
        ])
    table_data, item_col_widths = _drop_tax_column(table_data, item_col_widths)
    table_data, item_col_widths = _compact_columns(table_data, item_col_widths)
    items_table = Table(table_data, colWidths=[w * mm for w in item_col_widths], repeatRows=1, hAlign="LEFT")
    items_table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), PANEL),
        ("LINEBELOW", (0, 0), (-1, 0), 0.75, BORDER),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, ZEBRA]),
        ("GRID", (0, 0), (-1, -1), 0.5, BORDER),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("ALIGN", (_align_from(), 0), (-1, -1), "RIGHT"),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
        ("LEFTPADDING", (0, 0), (-1, -1), 4),
        ("RIGHTPADDING", (0, 0), (-1, -1), 4),
    ]))
    if uk is None:
        elements.append(items_table)
        elements.append(Spacer(1, 4 * mm))

    # ---- Amount in words (left) + totals (right) ----
    words_block = [
        p("Amount in words", section_label_style),
        Spacer(1, 2 * mm),
        p(_amount_in_words(total, currency), word_style),
    ]
    words_cell = Table([[words_block]], colWidths=[80 * mm])
    words_cell.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP")]))

    totals_rows = [
        [p("Subtotal", total_row_style), p(_fmt_inr(subtotal, currency), total_row_style)],
    ]
    from app.modules.billing.utils.money_display import current_prefs

    show = current_prefs()  # Invoicing -> Show discount / tax breakdown / shipping
    if uk is not None:      # UK Part A, G2/G8: fixed order; hide settings never remove VAT from a UK VAT invoice
        totals_rows = _uk_invoice_totals(uk, currency, subtotal, discount, discount_percentage, shipping, tax,
                                         round_off, total, p, total_row_style, total_bold_style)
    elif show["show_discount"] and discount and float(discount or 0) != 0:
        totals_rows.append([p("Discount", total_row_style), p(_fmt_inr(discount, currency), total_row_style)])
    if uk is None and show["show_tax_breakdown"]:
        totals_rows.append([p(_tax_label(), total_row_style), p(_fmt_inr(tax, currency), total_row_style)])
        for label, amount in _split_rows(tax_split, currency):      # India GST: CGST / SGST (UTGST) / IGST
            totals_rows.append([p(label, total_row_style), p(amount, total_row_style)])
    if uk is None and show["show_shipping"] and shipping and float(shipping or 0) != 0:
        totals_rows.append([p("Shipping", total_row_style), p(_fmt_inr(shipping, currency), total_row_style)])
    if uk is None:
        totals_rows.append([p("Total", total_bold_style), p(_fmt_inr(total, currency), total_bold_style)])
    if amount_paid and float(amount_paid or 0) != 0:
        totals_rows.append([p("Amount Paid", total_row_style), p(_fmt_inr(amount_paid, currency), total_row_style)])
        totals_rows.append([p("Balance Due", total_accent_style), p(_fmt_inr(balance_due, currency), total_accent_style)])
    totals_widths = [55 * mm, 32 * mm] if uk is not None else [40 * mm, 55 * mm]    # UK: longer labels
    totals_table = Table(totals_rows, colWidths=totals_widths, hAlign="RIGHT")
    totals_table.setStyle(TableStyle([
        ("TOPPADDING", (0, 0), (-1, -1), 3),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
        ("LEFTPADDING", (0, 0), (-1, -1), 2),
        ("RIGHTPADDING", (0, 0), (-1, -1), 2),
    ]))
    totals_cell = Table([[totals_table]], colWidths=[87 * mm])
    totals_cell.setStyle(TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("ALIGN", (0, 0), (-1, -1), "RIGHT"),
    ]))

    words_total = Table([[words_cell, totals_cell]], colWidths=[80 * mm, 87 * mm])
    words_total.setStyle(TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 0),
        ("RIGHTPADDING", (0, 0), (-1, -1), 0),
        ("TOPPADDING", (0, 0), (-1, -1), 0),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 0),
    ]))
    elements.append(words_total)
    elements.extend(_irp_flowables(einvoice, doc.width))
    elements.append(Spacer(1, 4 * mm))

    # ---- Payment Details + Terms (render only when data present) ----
    if bank_rows or terms_list:
        left_children = []
        if bank_rows:
            left_children.append(p("Payment Details", panel_title_style))
            left_children.append(Spacer(1, 2 * mm))
            for label, value in bank_rows:
                if value:
                    left_children.append(p(f"<b>{label}</b>: {value}", panel_text_style))
        right_children = []
        if terms_list:
            right_children.append(p("Terms & Conditions", panel_title_style))
            right_children.append(Spacer(1, 2 * mm))
            for t in terms_list:
                right_children.append(p(f"-  {t}", panel_text_style))
        # Two columns only when both blocks exist. On its own, either block
        # takes the full panel width so its text starts at the left margin.
        panel_row = [cell for cell in (left_children, right_children) if cell]
        panel = Table([panel_row], colWidths=[80 * mm, 87 * mm] if len(panel_row) == 2 else [167 * mm])
        panel.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, -1), PANEL),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("LEFTPADDING", (0, 0), (-1, -1), 6),
            ("RIGHTPADDING", (0, 0), (-1, -1), 6),
            ("TOPPADDING", (0, 0), (-1, -1), 4),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
            ("BOX", (0, 0), (-1, -1), 0.5, BORDER),
        ]))
        elements.append(panel)
        elements.append(Spacer(1, 3 * mm))

    # ---- Signature ----
    sig = Table([[
        Spacer(1, 0),
        Table([
            [HRFlowable(width="100%", thickness=0.75, color=BORDER)],
            [p("Authorized Signatory", sig_caption_style)],
        ], colWidths=[55 * mm], hAlign="RIGHT"),
    ]], colWidths=[112 * mm, 55 * mm])
    if signature_text:                                    # India: a statement instead of the signature line
        sig = Table([[p(signature_text, sig_caption_style)]], colWidths=[167 * mm])
    sig.setStyle(TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "BOTTOM"),
        ("LEFTPADDING", (0, 0), (-1, -1), 0),
        ("RIGHTPADDING", (0, 0), (-1, -1), 0),
        ("TOPPADDING", (0, 0), (-1, -1), 0),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 0),
    ]))
    elements.append(sig)

    # ---- Footer ----
    if org_footer_lines:
        elements.append(Spacer(1, 8 * mm))
        elements.append(HRFlowable(width="100%", thickness=0.5, color=BORDER))
        elements.append(Spacer(1, 4 * mm))
        for line in org_footer_lines:
            if line:
                elements.append(p(line, footer_style))

    if notes:
        elements.append(Spacer(1, 4 * mm))
        elements.append(HRFlowable(width="100%", thickness=0.5, color=BORDER))
        elements.append(Spacer(1, 2.5 * mm))
        elements.append(p(notes, footer_style))

    # `elements` is built directly as the document's flowables (not nested
    # inside a wrapping Table) so ReportLab can paginate/split it normally —
    # the card's white background and border are drawn on the canvas by
    # _draw_page_background instead. onFirstPage/onLaterPages are build()
    # parameters, not SimpleDocTemplate constructor kwargs — passing them to
    # the constructor (as this previously did) is silently a no-op.
    if not (trial and einvoice_draft):                  # then the red draft strip is at the bottom
        doc.afterPage = lambda: _draw_powered_by(doc.canv)          # last on the page, so it is also read last
    doc.build(
        elements,
        onFirstPage=lambda c, d: _draw_page(c, d, trial, watermark, einvoice_draft),
        onLaterPages=lambda c, d: _draw_page(c, d, trial, watermark, einvoice_draft),
    )
    return buffer.getvalue()


def _build_quote_document(
    org_name: str,
    org_lines: List[str],
    customer_name: str,
    customer_lines: List[str],
    quote_number: str,
    reference: str,
    currency: str,
    issue_date: str,
    valid_until: str,
    status_label: str,
    item_rows: List[dict],
    subtotal: Any,
    discount: Any,
    tax: Any,
    total: Any,
    terms_list: List[str],
    notes: str,
    org_logo_url: Optional[str] = None,
    org_footer_lines: Optional[List[str]] = None,
    trial: bool = False,
    vat_held: bool = False,
    tax_word: Optional[str] = None,
) -> bytes:
    """Render an estimate/quote PDF using the same blue design language as
    the invoice PDF (`_build_invoice_document`): gradient banner, highlight
    box, meta grid, itemized table, totals. Quotes have no balance-due/
    amount-paid/bank-details concepts, so those sections are dropped."""
    from reportlab.lib import colors
    from reportlab.lib.enums import TA_CENTER, TA_LEFT, TA_RIGHT
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.platypus import (
        SimpleDocTemplate, Table, TableStyle, Paragraph, Spacer, HRFlowable, Flowable,
    )

    INK = colors.HexColor("#1F2937")
    MUTED = colors.HexColor("#6B7280")
    FAINT = colors.HexColor("#6B7280")
    ACCENT = colors.HexColor("#2563EB")
    ACCENT_END = colors.HexColor("#7C3AED")
    HIGHLIGHT_BG = colors.HexColor("#F8FAFC")
    ORANGE = colors.HexColor("#EA580C")
    BORDER = colors.HexColor("#E5E7EB")
    ZEBRA = colors.HexColor("#FAFAFA")
    PANEL = colors.HexColor("#F9FAFB")

    class _HeaderBanner(Flowable):
        """Full-width blue-to-purple gradient banner mirroring the
        "estimate is ready" email's header row: the seller's name."""

        def __init__(self, width, height, org_label):
            super().__init__()
            self.width = width
            self.height = height
            self.org_label = org_label

        def draw(self):
            c = self.canv
            _gradient_rect(c, 0, 0, self.width, self.height, ACCENT, ACCENT_END)

            c.setFillColor(colors.white)
            c.setFont("Helvetica-Bold", 13)
            c.drawString(6 * mm, self.height / 2 - 1.6 * mm, self.org_label or "Zoiko Billing")     # the seller alone (item 368)

    buffer = BytesIO()
    doc = SimpleDocTemplate(
        buffer, pagesize=A4,
        topMargin=10 * mm, bottomMargin=10 * mm, leftMargin=20 * mm, rightMargin=20 * mm,
        title=f"Estimate {quote_number}",
        author=org_name,
    )
    styles = getSampleStyleSheet()

    def p(text, style):
        return Paragraph(text or "", style)

    org_name_style = ParagraphStyle("QOrgName", parent=styles["Normal"], fontSize=14, leading=17, fontName="Helvetica-Bold", textColor=INK)
    org_line_style = ParagraphStyle("QOrgLine", parent=styles["Normal"], fontSize=8.5, leading=11.5, textColor=MUTED)
    quote_label_style = ParagraphStyle("QLabel", parent=styles["Normal"], fontSize=9, leading=11, textColor=FAINT)
    quote_number_style = ParagraphStyle("QNumber", parent=styles["Normal"], fontSize=16, leading=19, fontName="Helvetica-Bold", textColor=INK)
    meta_label_style = ParagraphStyle("QMetaLabel", parent=styles["Normal"], fontSize=8, leading=10, textColor=FAINT)
    meta_value_style = ParagraphStyle("QMetaValue", parent=styles["Normal"], fontSize=9, leading=11, textColor=INK)
    section_label_style = ParagraphStyle("QSectionLabel", parent=styles["Normal"], fontSize=9, leading=11, textColor=FAINT)
    total_style = ParagraphStyle("QTotal", parent=styles["Normal"], fontSize=11, leading=13, fontName="Helvetica-Bold", textColor=ACCENT)
    table_header_style = ParagraphStyle("QTHead", parent=styles["Normal"], fontSize=9, leading=11, fontName="Helvetica-Bold", textColor=INK)
    cell_style = ParagraphStyle("QCell", parent=styles["Normal"], fontSize=9, leading=11, textColor=INK)
    cell_faint_style = ParagraphStyle("QCellFaint", parent=styles["Normal"], fontSize=9, leading=11, textColor=FAINT)
    word_style = ParagraphStyle("QWord", parent=styles["Normal"], fontSize=9, leading=12, textColor=MUTED)
    total_row_style = ParagraphStyle("QTotalRow", parent=styles["Normal"], fontSize=10, leading=12, textColor=INK, alignment=TA_RIGHT)
    total_bold_style = ParagraphStyle("QTotalBold", parent=styles["Normal"], fontSize=12, leading=14, fontName="Helvetica-Bold", textColor=ACCENT, alignment=TA_RIGHT)
    panel_title_style = ParagraphStyle("QPanelTitle", parent=styles["Normal"], fontSize=9.5, leading=12, fontName="Helvetica-Bold", textColor=INK)
    panel_text_style = ParagraphStyle("QPanelText", parent=styles["Normal"], fontSize=8.5, leading=11.5, textColor=MUTED)
    footer_style = ParagraphStyle("QFooter", parent=styles["Normal"], fontSize=8, leading=10.5, textColor=FAINT, alignment=TA_CENTER)
    sig_caption_style = ParagraphStyle("QSigCaption", parent=styles["Normal"], fontSize=8.5, leading=11, textColor=MUTED, alignment=TA_CENTER)

    def meta_block(label, value):
        return [p(label, meta_label_style), p(value or "N/A", meta_value_style)]

    elements = []

    # ---- Gradient banner: mirrors the "estimate is ready" email header ----
    elements.append(_HeaderBanner(doc.width, 18 * mm, org_name))
    elements.append(Spacer(1, 5 * mm))

    # ---- Highlight: mirrors the email's "Estimate Total" highlight box ----
    total_block = [
        p(f"TOTAL BEFORE {tax_word or 'VAT'}" if vat_held else "ESTIMATE TOTAL", ParagraphStyle("QTotalLabel", parent=styles["Normal"], fontSize=8, leading=10, fontName="Helvetica-Bold", textColor=MUTED)),
        Spacer(1, 1.5 * mm),
        p(_fmt_inr(total, currency), ParagraphStyle("QTotalValue", parent=styles["Normal"], fontSize=18, leading=21, fontName="Helvetica-Bold", textColor=INK)),
        Spacer(1, 1.5 * mm),
        p(f"Pricing valid until {valid_until}" if valid_until else "Pricing valid on receipt", ParagraphStyle("QTotalDue", parent=styles["Normal"], fontSize=9, leading=11, fontName="Helvetica-Bold", textColor=ORANGE)),
    ]
    total_box = Table([["", total_block]], colWidths=[1.5 * mm, doc.width - 1.5 * mm])
    total_box.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (0, 0), ACCENT),
        ("BACKGROUND", (1, 0), (1, 0), HIGHLIGHT_BG),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("LEFTPADDING", (0, 0), (0, 0), 0),
        ("RIGHTPADDING", (0, 0), (0, 0), 0),
        ("LEFTPADDING", (1, 0), (1, 0), 8),
        ("TOPPADDING", (0, 0), (-1, -1), 5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
    ]))
    elements.append(total_box)
    elements.append(Spacer(1, 5 * mm))

    # ---- Header: org block (left) + estimate meta (right) ----
    org_block = [p(org_name or "Zoiko Billing", org_name_style)]
    for line in org_lines:
        if line:
            org_block.append(p(line, org_line_style))
    org_cell = Table([[org_block]], colWidths=[95 * mm])
    org_cell.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP")]))

    right_cells = []
    logo_flowable = _fetch_logo_flowable(org_logo_url, max_width_mm=30, max_height_mm=14)
    if logo_flowable is not None:
        logo_holder = Table([[logo_flowable]], colWidths=[70 * mm])
        logo_holder.setStyle(TableStyle([("ALIGN", (0, 0), (-1, -1), "RIGHT")]))
        right_cells.append(logo_holder)
    right_cells.append(p("Estimate", quote_label_style))
    right_cells.append(Spacer(1, 1 * mm))
    right_cells.append(p(quote_number, quote_number_style))
    right_cells.append(Spacer(1, 3 * mm))
    right_cells.append(Table(
        ([] if tax_word == "VAT" and not reference else [meta_block("Reference", reference)]) + [meta_block("Currency", currency)],
        colWidths=[35 * mm, 35 * mm],
        hAlign="RIGHT",
    ))
    right_cells.append(Spacer(1, 1 * mm))
    right_meta = Table([[right_cells]], colWidths=[72 * mm])
    right_meta.setStyle(TableStyle([
        ("ALIGN", (0, 0), (-1, -1), "RIGHT"),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
    ]))

    header_table = Table([[org_cell, right_meta]], colWidths=[95 * mm, 72 * mm])
    header_table.setStyle(TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 0),
        ("RIGHTPADDING", (0, 0), (-1, -1), 0),
        ("TOPPADDING", (0, 0), (-1, -1), 0),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 0),
    ]))
    elements.append(header_table)
    elements.append(Spacer(1, 4 * mm))
    elements.append(HRFlowable(width="100%", thickness=0.75, color=BORDER))
    elements.append(Spacer(1, 4 * mm))

    # ---- Bill To (left) + meta grid (right) ----
    bill_block = [p("Bill To", section_label_style), Spacer(1, 1.5 * mm)]
    bill_block.append(p(customer_name or "", ParagraphStyle("QCustName", parent=org_line_style, fontName="Helvetica-Bold", textColor=INK, fontSize=9.5, leading=12)))
    for line in customer_lines:
        if line:
            bill_block.append(p(line, org_line_style))
    bill_cell = Table([[bill_block]], colWidths=[95 * mm])
    bill_cell.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP")]))

    meta_grid = Table([
        meta_block("Issue Date", issue_date),
        meta_block("Valid Until", valid_until),
        meta_block("Status", status_label),
        [p(f"Total before {tax_word or 'VAT'}" if vat_held else "Total", meta_label_style), p(_fmt_inr(total, currency), total_style)],
    ], colWidths=[36 * mm, 36 * mm])
    meta_grid.setStyle(TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("TOPPADDING", (0, 0), (-1, -1), 3),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
        ("LEFTPADDING", (0, 0), (-1, -1), 2),
        ("RIGHTPADDING", (0, 0), (-1, -1), 2),
        ("BACKGROUND", (0, 0), (-1, -1), PANEL),
    ]))
    meta_cell = Table([[meta_grid]], colWidths=[72 * mm])
    meta_cell.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP")]))

    billto_table = Table([[bill_cell, meta_cell]], colWidths=[95 * mm, 72 * mm])
    billto_table.setStyle(TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 0),
        ("RIGHTPADDING", (0, 0), (-1, -1), 0),
        ("TOPPADDING", (0, 0), (-1, -1), 0),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 0),
    ]))
    elements.append(billto_table)
    elements.append(Spacer(1, 5 * mm))

    # ---- Items table ----
    code_w = line_codes.code_width([] if _is_compact() else [row.get("code") for row in item_rows])      # item 365: a code stays whole
    desc_w, hsn_w, qty_w, price_w, tax_w, total_w = 64 - code_w, 19, 12, 25, 20, 27
    item_col_widths = [code_w, desc_w, hsn_w, qty_w, price_w, tax_w, total_w]
    table_data = [
        [p("Code", table_header_style), p("Description", table_header_style), p("HSN/SAC", table_header_style),
         p("Qty", table_header_style), p("Unit Price", table_header_style), p(tax_word or _tax_label(), table_header_style), p("Total", table_header_style)],
    ]
    for row in item_rows:
        table_data.append([
            _code_cell(row.get("code"), code_w, cell_faint_style),
            p(str(row.get("description") or ""), cell_style),
            _code_cell(row.get("hsn") or line_codes.NO_CODE, hsn_w, cell_faint_style),
            p(str(row.get("qty") or "1"), cell_style),
            p(_fmt_inr(row.get("unit_price"), currency), cell_style),
            p("Not worked out" if vat_held else _fmt_inr(row.get("tax"), currency), cell_style),
            p(_fmt_inr(row.get("total"), currency), cell_style),
        ])
    table_data, item_col_widths = _drop_tax_column(table_data, item_col_widths)
    table_data, item_col_widths = _compact_columns(table_data, item_col_widths)
    align_from = _align_from()
    if tax_word and align_from == 3:            # UK, Australia: HSN/SAC is an Indian code, so its column goes to Description
        table_data = [row[:2] + row[3:] for row in table_data]
        item_col_widths = [item_col_widths[0], item_col_widths[1] + item_col_widths[2]] + item_col_widths[3:]
        align_from = 2
    items_table = Table(table_data, colWidths=[w * mm for w in item_col_widths], repeatRows=1, hAlign="LEFT")
    items_table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), PANEL),
        ("LINEBELOW", (0, 0), (-1, 0), 0.75, BORDER),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, ZEBRA]),
        ("GRID", (0, 0), (-1, -1), 0.5, BORDER),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("ALIGN", (align_from, 0), (-1, -1), "RIGHT"),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
        ("LEFTPADDING", (0, 0), (-1, -1), 4),
        ("RIGHTPADDING", (0, 0), (-1, -1), 4),
    ]))
    elements.append(items_table)
    elements.append(Spacer(1, 4 * mm))

    # ---- Amount in words (left) + totals (right) ----
    words_block = [
        p("Amount in words", section_label_style),
        Spacer(1, 2 * mm),
        p(_amount_in_words(total, currency), word_style),
    ]
    words_cell = Table([[words_block]], colWidths=[80 * mm])
    words_cell.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP")]))

    totals_rows = [
        [p("Subtotal", total_row_style), p(_fmt_inr(subtotal, currency), total_row_style)],
    ]
    from app.modules.billing.utils.money_display import current_prefs

    show = current_prefs()  # Invoicing -> Show discount / tax breakdown / shipping
    if show["show_discount"] and discount and float(discount or 0) != 0:
        totals_rows.append([p("Discount", total_row_style), p(_fmt_inr(discount, currency), total_row_style)])
    if vat_held:
        # D-UKD-15: governed VAT not worked out yet: never printed as 0%, and the total is the total before VAT.
        totals_rows.append([p(tax_word or "VAT", total_row_style), p("Not worked out yet", total_row_style)])
        totals_rows.append([p(f"Total before {tax_word or 'VAT'}", total_bold_style), p(_fmt_inr(total, currency), total_bold_style)])
    else:
        if show["show_tax_breakdown"]:
            totals_rows.append([p(tax_word or _tax_label(), total_row_style), p(_fmt_inr(tax, currency), total_row_style)])
        totals_rows.append([p(f"Total incl. {tax_word}" if tax_word else "Total", total_bold_style), p(_fmt_inr(total, currency), total_bold_style)])
    totals_table = Table(totals_rows, colWidths=[40 * mm, 55 * mm], hAlign="RIGHT")
    totals_table.setStyle(TableStyle([
        ("TOPPADDING", (0, 0), (-1, -1), 3),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
        ("LEFTPADDING", (0, 0), (-1, -1), 2),
        ("RIGHTPADDING", (0, 0), (-1, -1), 2),
    ]))
    totals_cell = Table([[totals_table]], colWidths=[87 * mm])
    totals_cell.setStyle(TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("ALIGN", (0, 0), (-1, -1), "RIGHT"),
    ]))

    words_total = Table([[words_cell, totals_cell]], colWidths=[80 * mm, 87 * mm])
    words_total.setStyle(TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 0),
        ("RIGHTPADDING", (0, 0), (-1, -1), 0),
        ("TOPPADDING", (0, 0), (-1, -1), 0),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 0),
    ]))
    elements.append(words_total)
    elements.append(Spacer(1, 4 * mm))

    # ---- Terms & Conditions (render only when present) ----
    if terms_list:
        terms_children = [p("Terms & Conditions", panel_title_style), Spacer(1, 2 * mm)]
        for t in terms_list:
            terms_children.append(p(f"-  {t}", panel_text_style))
        panel = Table([[terms_children]], colWidths=[167 * mm])
        panel.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, -1), PANEL),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("LEFTPADDING", (0, 0), (-1, -1), 6),
            ("RIGHTPADDING", (0, 0), (-1, -1), 6),
            ("TOPPADDING", (0, 0), (-1, -1), 4),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
            ("BOX", (0, 0), (-1, -1), 0.5, BORDER),
        ]))
        elements.append(panel)
        elements.append(Spacer(1, 3 * mm))

    # ---- Signature ----
    sig = Table([[
        Spacer(1, 0),
        Table([
            [HRFlowable(width="100%", thickness=0.75, color=BORDER)],
            [p("Authorized Signatory", sig_caption_style)],
        ], colWidths=[55 * mm], hAlign="RIGHT"),
    ]], colWidths=[112 * mm, 55 * mm])
    sig.setStyle(TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "BOTTOM"),
        ("LEFTPADDING", (0, 0), (-1, -1), 0),
        ("RIGHTPADDING", (0, 0), (-1, -1), 0),
        ("TOPPADDING", (0, 0), (-1, -1), 0),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 0),
    ]))
    elements.append(sig)

    # ---- Footer ----
    if org_footer_lines:
        elements.append(Spacer(1, 8 * mm))
        elements.append(HRFlowable(width="100%", thickness=0.5, color=BORDER))
        elements.append(Spacer(1, 4 * mm))
        for line in org_footer_lines:
            if line:
                elements.append(p(line, footer_style))

    if notes:
        elements.append(Spacer(1, 4 * mm))
        elements.append(HRFlowable(width="100%", thickness=0.5, color=BORDER))
        elements.append(Spacer(1, 2.5 * mm))
        elements.append(p(notes, footer_style))

    doc.afterPage = lambda: _draw_powered_by(doc.canv)
    doc.build(
        elements,
        onFirstPage=lambda c, d: _draw_page(c, d, trial),
        onLaterPages=lambda c, d: _draw_page(c, d, trial),
    )
    return buffer.getvalue()


def _indian_e_invoice(db, invoice, status) -> bool:
    """An invoice in the Indian e-invoice register keeps the layout that prints its IRN and QR code, or its draft mark."""
    from app.modules.tax import document_statutory as statutory

    organization_id = getattr(invoice, "organization_id", None)
    if db is None or not organization_id:
        return False
    facts = statutory.einvoice_facts(db, organization_id, "invoice", invoice.id)
    return bool(facts) or statutory.is_einvoice_draft(db, organization_id, invoice, facts, status)


@styled
def generate_invoice_pdf(invoice, customer, items, org_config=None, db=None, status=None) -> bytes:
    """Render an invoice PDF matching the on-screen React preview design.
    `items` is a list of InvoiceItem rows; `db` is optional and only used to
    look up product codes / HSN for the items table. `status` is the status the
    document will have when its reader gets it: the email that issues a draft
    attaches the PDF before the invoice is stored as SENT, and must not print DRAFT."""
    from app.modules.billing.services import vat_invoice, vat_invoice_pdf

    shown = vat_invoice.view(db, invoice, items, customer, org_config)      # item 397: UK VAT and Australian GST invoices
    if shown is not None and not _indian_e_invoice(db, invoice, status):
        config = issuing_config(db, invoice, org_config)
        return vat_invoice_pdf.render(
            shown, logo=logo_for_document(config, db), trial=_org_on_trial(db, getattr(invoice, "organization_id", None)),
            watermark=invoice_watermark_text(prefs_from_config(config), status or getattr(invoice, "status", None)))
    org_config = issuing_config(db, invoice, org_config)        # item 77: the company that issues it
    customer = issued_details.customer(db, invoice, customer)     # item 358: as they were when it was issued
    saved = issued_details.of(db, invoice)
    org_name = getattr(org_config, "company_name", None) or ""
    if not org_name and saved is not None:
        org_name = saved.organization.organization_name or saved.organization.display_name or ""
    if not org_name and db is not None:
        from app.modules.organizations.models import Organization
        org_id = getattr(org_config, "organization_id", None)
        if org_id:
            # Query only columns that exist in the live schema — the model also
            # maps a legacy `name` column that was never created in the DB.
            row = db.query(Organization.organization_name, Organization.display_name).filter(
                Organization.id == org_id
            ).first()
            if row:
                org_name = row.organization_name or row.display_name or ""
    org_name = org_name or "Zoiko Billing"
    # UK Part A: who is selling decides the layout (seller entity country, else the configuration's; never currency).
    from app.modules.billing.services import uk_vat_document as ukdoc

    uk_seller = ukdoc.resolve_layout(db, getattr(invoice, "organization_id", None), invoice, org_config)
    org_logo_url = logo_for_document(org_config, db)

    org_gstin = (getattr(org_config, "gst_number", None) or getattr(org_config, "vat_number", None)
                 or getattr(org_config, "business_registration_number", None))
    org_phone = getattr(org_config, "billing_phone", None) or getattr(org_config, "phone", None)
    org_email = getattr(org_config, "billing_email", None) or getattr(org_config, "email", None)
    org_website = getattr(org_config, "website", None)
    # Address lines only here (unlike _org_address_lines, used by the other
    # document types) — website/GSTIN are appended below with their own
    # labeling/combining, so pulling them from _org_address_lines too would
    # print each one twice.
    org_lines = [
        getattr(org_config, "address_line1", None),
        getattr(org_config, "address_line2", None),
        ", ".join(filter(None, [
            getattr(org_config, "city", None),
            getattr(org_config, "state", None),
            getattr(org_config, "postal_code", None),
        ])),
        getattr(org_config, "country", None),
    ]
    org_lines = [l for l in org_lines if l]
    if org_email and org_phone:
        org_lines.append(f"{org_email}, {org_phone}")
    elif org_email or org_phone:
        org_lines.append(org_email or org_phone)
    if org_website:
        org_lines.append(org_website)

    registration = prefs_from_config(org_config).registration_line   # Tax tab: "GSTIN: ..."
    if registration:
        org_lines.append(registration)
    elif org_gstin and uk_seller.local_labels:        # UK Part A, G4: a GB (or AU) seller's number is never labelled GSTIN
        org_lines.append(ukdoc.seller_label(uk_seller, org_config, org_gstin))
    elif org_gstin:
        org_lines.append(f"GSTIN: {org_gstin}")

    customer_name = getattr(customer, "display_name", None) or getattr(customer, "company_name", "")
    customer_gstin = getattr(customer, "gst_number", None) or getattr(customer, "vat_number", None)
    customer_phone = getattr(customer, "phone", None) or getattr(customer, "mobile", None)
    customer_email = getattr(customer, "email", None)
    customer_lines = [
        getattr(customer, "billing_address", None),
        getattr(customer, "billing_country", None),
    ]
    customer_lines = [l for l in customer_lines if l]
    if customer_email and customer_phone:
        customer_lines.append(f"{customer_email}, {customer_phone}")
    elif customer_email or customer_phone:
        customer_lines.append(customer_email or customer_phone)
    customer_contact_lines = list(customer_lines)
    if customer_gstin and uk_seller.local_labels:
        customer_lines.append(ukdoc.buyer_line(uk_seller, customer))
    elif customer_gstin:
        customer_lines.append(f"GSTIN: {customer_gstin}")
    seller_ids, buyer_ids = _identifier_lines(db, invoice, customer, org_config)
    org_lines.extend(seller_ids)
    customer_lines.extend(buyer_ids)

    currency = _document_currency(invoice.currency, org_config)
    invoice_label = "Invoice"
    payment_terms = ""
    if getattr(invoice, "payment_terms", None):
        payment_terms = invoice.payment_terms.replace("_", " ").title()

    # Product codes / HSN lookup (optional, requires db).
    product_lookup = line_codes.product_codes(db, getattr(invoice, "organization_id", None), [getattr(i, "product_id", None) for i in items])

    uk = ukdoc.invoice_facts(db, invoice, items, org_config, uk_seller) if uk_seller.tax_layout else None
    if uk is not None:
        uk.vat_not_worked_out = _governed_draft_without_tax(db, invoice)   # D-UKD-14: never shown as 0%
        uk.prices_include_tax = bool(items) and all(bool(getattr(i, "is_tax_inclusive", False)) for i in items)
        if not uk.vat_not_worked_out and _nonzero(getattr(invoice, "tax_amount", None)):
            invoice_label = uk.seller.terms.invoice_title    # Australia: "Tax Invoice" (AU-03 p.3 item 1), only when GST is charged
    item_rows = []
    for item in items:
        prod = product_lookup.get(getattr(item, "product_id", None), {})
        item_rows.append({
            "code": prod.get("code"),
            "description": item.description,
            "hsn": prod.get("hsn"),
            "qty": str(item.quantity),
            "unit_price": item.unit_price,
            "tax": item.tax_amount,
            "total": item.total,
        })
        if uk is not None:                               # UK Part A, G1: rate and amount excluding VAT per line
            line = uk.lines.get(getattr(item, "id", None))
            item_rows[-1].update(net=line.net if line else None, rate_label=line.rate_label if line else "",
                                 inclusive=bool(getattr(item, "is_tax_inclusive", False)))
            if uk.vat_not_worked_out:
                item_rows[-1].update(rate_label="Not worked out", tax_text="-")

    # Bank details are not scored in BillingConfiguration yet, so the section
    # is only rendered if a future caller supplies them via getattr.
    bank_rows = []
    for label, key in [
        ("Account Name", "bank_account_name"),
        ("Bank Name", "bank_name"),
        ("Account Number", "bank_account_number"),
        ("IFSC Code", "bank_ifsc"),
        ("UPI ID", "bank_upi_id"),
    ]:
        value = getattr(org_config, key, None)
        if value:
            bank_rows.append((label, value))

    terms_source = (getattr(org_config, "invoice_terms_and_conditions", None)
                    or getattr(org_config, "invoice_terms", None)
                    or getattr(invoice, "terms", None))
    terms_list = []
    if terms_source:
        terms_list = [t.strip() for t in str(terms_source).splitlines() if t.strip()]
    if not terms_list:
        terms_list = [
            "Payment is due within the terms stated on this invoice.",
            "Please include the invoice number with all payments.",
            "Queries about this invoice should be directed to the sender's billing contact.",
        ]

    notes = getattr(invoice, "notes", None)
    if not notes:
        notes = f"Thank you for your business. This is an automatically generated {invoice_label.lower()} from {org_name}."

    org_footer_lines = [
        _org_legal_entity(org_config, org_name),
        _org_billing_address(org_config),
        getattr(org_config, "billing_phone", None) or getattr(org_config, "phone", None),
    ]

    if uk is not None:      # UK Part A, G4/G7: legal name and address of the seller entity, the VAT number once
        org_lines = (ukdoc.seller_block_lines(uk.seller, org_config)
                     + ukdoc.without_number(seller_ids, uk.seller.vat_number))
        customer_lines = customer_contact_lines + ukdoc.buyer_lines(db, getattr(invoice, "organization_id", None),
                                                                    customer, uk.seller.terms)
        org_footer_lines = ukdoc.footer_lines(uk.seller, org_config)

    # R2-12: India GST split from the governed snapshot and the IRP facts of this invoice (none for a legacy or
    # non-IRN invoice: the PDF is then exactly what it was).
    tax_split, einvoice, einvoice_draft = [], None, False
    organization_id = getattr(invoice, "organization_id", None)
    if db is not None and organization_id:
        from app.modules.tax import document_statutory as statutory

        tax_split = statutory.invoice_tax_split(db, organization_id, getattr(invoice, "tax_quote_id", None))
        einvoice = statutory.einvoice_facts(db, organization_id, "invoice", invoice.id)
        einvoice_draft = statutory.is_einvoice_draft(db, organization_id, invoice, einvoice, status)

    # India, a company on automatic GST: the items of rule 46 the normal layout leaves out. None for everybody else.
    from app.modules.billing.services import in_gst_document

    india = in_gst_document.invoice_facts(db, invoice)
    if india is not None:
        tax_split = india.split
        customer_lines = india.buyer_lines(customer_contact_lines, customer_lines)
        for item, row in zip(items, item_rows):
            row["hsn"] = india.sac.get(item.id) or row["hsn"]
        if india.worked_out and not einvoice_draft and _nonzero(getattr(invoice, "tax_amount", None)):
            invoice_label = in_gst_document.TITLE

    from app.modules.billing.utils.money_display import money_display

    with money_display(org_config) as prefs:
        if india is not None:
            prefs.update(in_gst_document.DISPLAY)
        return _build_invoice_pdf_with_prefs(locals())


def _build_invoice_pdf_with_prefs(v: dict) -> bytes:
    invoice, org_config, db = v["invoice"], v["org_config"], v["db"]
    return _build_invoice_document(
        org_name=v["org_name"],
        org_lines=v["org_lines"],
        customer_name=v["customer_name"],
        customer_lines=v["customer_lines"],
        invoice_label=v["invoice_label"],
        invoice_number=invoice.invoice_number or f"#{invoice.id}",
        po_number=getattr(invoice, "po_number", None),
        currency=v["currency"],
        issue_date=_fmt_date(invoice.issue_date),
        due_date=_fmt_date(invoice.due_date),
        payment_terms=v["payment_terms"],
        balance_due=invoice.balance_due if hasattr(invoice, "balance_due") else None,
        item_rows=v["item_rows"],
        subtotal=invoice.subtotal,
        discount=invoice.discount_amount,
        tax=invoice.tax_amount,
        total=invoice.total_amount,
        amount_paid=invoice.paid_amount if hasattr(invoice, "paid_amount") else None,
        bank_rows=v["bank_rows"],
        terms_list=v["terms_list"],
        notes=v["notes"],
        org_logo_url=v["org_logo_url"],
        org_footer_lines=v["org_footer_lines"],
        trial=_org_on_trial(db, getattr(invoice, "organization_id", None)),
        shipping=getattr(invoice, "shipping_amount", None),
        # a draft that needs an e-invoice always says DRAFT, whatever the company's watermark settings are
        watermark="DRAFT" if v["einvoice_draft"] else invoice_watermark_text(
            prefs_from_config(org_config), v["status"] or getattr(invoice, "status", None)),
        einvoice_draft=v["einvoice_draft"],
        tax_split=v["tax_split"],
        einvoice=v["einvoice"],
        extra_meta=v["india"].meta if v["india"] is not None else None,
        signature_text=v["in_gst_document"].ELECTRONIC if v["india"] is not None else None,
        **_uk_invoice_kwargs(v["uk"], invoice),
    )


def _uk_invoice_kwargs(uk, invoice) -> dict:
    """Extra builder arguments for a UK VAT invoice; none at all for any other invoice (its PDF is unchanged)."""
    if uk is None:
        return {}
    return {"uk": uk, "tax_point": _fmt_date(uk.tax_point) if uk.tax_point else None,
            "discount_percentage": getattr(invoice, "discount_percentage", None),
            "round_off": getattr(invoice, "round_off", None)}


@styled
def generate_credit_note_pdf(credit_note, customer, org_config=None, db=None) -> bytes:
    """Render a simple, clean credit note PDF. Credit notes have no line
    items (a single lump-sum amount, unlike invoices/quotes) so the "items"
    table gets one synthetic row summarizing the credit."""
    org_config = issuing_config(db, credit_note, org_config)        # item 77: the company that issues it
    customer = issued_details.customer(db, credit_note, customer)     # item 358: as they were when it was issued
    org_name = getattr(org_config, "company_name", None) or "Zoiko Billing"
    org_address_lines = _org_address_lines(org_config)
    org_logo_url = logo_for_document(org_config, db)

    customer_address_lines = [
        getattr(customer, "billing_address", None),
        getattr(customer, "billing_country", None),
        getattr(customer, "email", None),
    ]
    seller_ids, buyer_ids = _identifier_lines(db, credit_note, customer, org_config)
    org_address_lines = list(org_address_lines) + seller_ids
    customer_address_lines = customer_address_lines + buyer_ids

    currency = _document_currency(credit_note.currency, org_config)
    credit_note_type = credit_note.credit_note_type
    type_label = _credit_type_label(db, credit_note) or (
        credit_note_type.value if hasattr(credit_note_type, "value") else str(credit_note_type)).replace("_", " ").title()
    status = credit_note.status
    status_label = (status.value if hasattr(status, "value") else str(status)).replace("_", " ").title()

    detail_rows = [
        ("Issue Date", _fmt_date(credit_note.issue_date)),
        ("Type", type_label),
        ("Status", status_label),
    ]
    from app.modules.billing.services import uk_vat_document as ukdoc

    uk = ukdoc.credit_note_facts(db, credit_note, org_config)
    if uk is not None:
        return _uk_credit_note_pdf(uk, credit_note, customer, org_config, db, seller_ids, detail_rows, currency,
                                   org_logo_url)
    against = _against_invoice(db, credit_note)
    if against:
        detail_rows.append(("Against Invoice", against))
    from app.modules.billing.services import in_gst_document

    india = in_gst_document.credit_note_facts(db, credit_note)       # India, automatic GST only: rule 53(1A)
    in_layout = {}
    if india is not None:
        detail_rows += india.invoice.meta[:1]
        customer_address_lines = india.invoice.buyer_lines(customer_address_lines[:3], customer_address_lines)
        in_layout = _in_credit_note_kwargs(india, credit_note, currency)

    note = _customer_note(credit_note)
    item_rows = [
        ("Credit note", "1", credit_note.subtotal, credit_note.tax_amount, credit_note.subtotal + (credit_note.tax_amount or 0) - (credit_note.discount_amount or 0)),
    ]

    return _build_document(
        title="Credit Note",
        document_number=credit_note.credit_note_number or f"#{credit_note.id}",
        accent_color="#DC2626",
        org_name=org_name,
        org_address_lines=org_address_lines,
        org_logo_url=org_logo_url,
        customer_name=getattr(customer, "display_name", None) or getattr(customer, "company_name", ""),
        customer_address_lines=customer_address_lines,
        detail_rows=detail_rows,
        item_rows=item_rows,
        currency=currency,
        subtotal=credit_note.subtotal,
        discount_amount=getattr(credit_note, "discount_amount", None),
        tax_amount=credit_note.tax_amount,
        total_amount=credit_note.total_amount,
        notes=note,
        footer_text=getattr(org_config, "invoice_footer", None),
        **in_layout,
    )


def _in_credit_note_kwargs(india, credit_note, currency: str) -> dict:
    """Rule 53(1A)(h): "value of taxable supply of goods or services, rate of tax and the amount of the tax credited"."""
    from app.modules.billing.services.in_gst_document import ELECTRONIC

    rows = [(r.description, r.quantity, r.rate_label, _fmt_money(r.net, currency), _fmt_money(r.vat, currency),
             _fmt_money(r.total, currency)) for r in india.rows]
    return {"uk_table": (["Description", "Qty", "GST rate", "Taxable value", "GST", "Total"], rows, [51, 25, 18, 28, 24, 24]),
            "uk_totals": [("Taxable value credited", _fmt_money(credit_note.subtotal, currency)),
                          *_split_rows(india.split, currency),
                          ("GST credited", _fmt_money(credit_note.tax_amount or 0, currency)),
                          ("Total credited", _fmt_money(credit_note.total_amount, currency))],
            "uk_statements": [ELECTRONIC]}


def _customer_note(credit_note, reason_required: bool = False) -> Optional[str]:
    """Item 135 (Tax Lead, 29 Dec 2026): the reason is internal; a customer reads only the "Note to customer". The exception is
    an Australian adjustment note: the law asks for a brief explanation of the reason on it (AU-19 s 4(1)(e)), so without a
    note to the customer the reason is still printed there."""
    note = (getattr(credit_note, "customer_note", None) or "").strip()
    text = note or ((getattr(credit_note, "reason", None) or "").strip() if reason_required else "")
    return _xml(text).replace("\n", "<br/>") or None


def _credit_type_label(db, note) -> Optional[str]:
    """Item 105: full or partial comes from the amounts, not from the stored word. None for any other type."""
    from app.modules.billing.models import CreditNoteType, Invoice

    if note.credit_note_type not in (CreditNoteType.FULL_CREDIT, CreditNoteType.PARTIAL_CREDIT) or db is None \
            or not getattr(note, "invoice_id", None):
        return None
    charged = db.query(Invoice.total_amount).filter(Invoice.id == note.invoice_id,
                                                    Invoice.organization_id == note.organization_id).scalar()
    if charged is None:
        return None
    return "Full credit" if Decimal(str(note.total_amount)) >= Decimal(str(charged)) else "Partial credit"


def _against_payment(db, refund) -> Optional[str]:
    """The payment as the customer knows it (item 107): its date, amount and their own reference, never our internal id."""
    if db is None or not getattr(refund, "payment_id", None):
        return None
    from app.modules.billing.models import Payment

    p = db.query(Payment).filter(Payment.id == refund.payment_id, Payment.organization_id == refund.organization_id).first()
    if p is None:
        return None
    parts = [_fmt_date(p.payment_date), _fmt_money(p.amount, p.currency or refund.currency)]
    if p.transaction_id and not p.gateway:                   # typed by a person; a gateway's own id means nothing to them
        parts.append(f"reference {_xml(p.transaction_id)}")
    return ", ".join(filter(None, parts))


def _against_paid_invoices(db, refund) -> Optional[str]:
    """The invoice(s) the refunded money had paid: a full refund removes the payment's links, so the refund keeps them."""
    if db is None or getattr(refund, "invoice_id", None):
        return _against_invoice(db, refund)
    from app.modules.billing.models import Invoice, PaymentAllocation

    ids = list(getattr(refund, "paid_invoice_ids", None) or [])
    if not ids and getattr(refund, "payment_id", None):
        ids = [i for (i,) in db.query(PaymentAllocation.invoice_id).filter(
            PaymentAllocation.payment_id == refund.payment_id, PaymentAllocation.organization_id == refund.organization_id)]
    if not ids:
        return None
    found = db.query(Invoice).filter(Invoice.id.in_(ids), Invoice.organization_id == refund.organization_id).order_by(Invoice.id)
    return ", ".join(f"{i.invoice_number}{f' dated {_fmt_date(i.issue_date)}' if i.issue_date else ''}" for i in found) or None


def _credit_note_number(db, refund) -> Optional[str]:
    if db is None or not getattr(refund, "credit_note_id", None):
        return None
    from app.modules.billing.models import CreditNote

    return db.query(CreditNote.credit_note_number).filter(CreditNote.id == refund.credit_note_id,
                                                          CreditNote.organization_id == refund.organization_id).scalar()


def _against_invoice(db, note) -> Optional[str]:
    """The original invoice as the customer knows it: its number and date, never our internal id."""
    if not getattr(note, "invoice_id", None):
        return None
    inv = None
    if db is not None:
        from app.modules.billing.models import Invoice

        inv = db.query(Invoice).filter(Invoice.id == note.invoice_id, Invoice.organization_id == note.organization_id).first()
    number = getattr(inv, "invoice_number", None) or getattr(note, "invoice_number", None)
    dated = f" dated {_fmt_date(inv.issue_date)}" if inv is not None and inv.issue_date else ""
    return f"{number}{dated}" if number else None


def _uk_credit_note_pdf(uk, credit_note, customer, org_config, db, seller_ids, detail_rows, currency, org_logo_url):
    """UK Part A, G5/G6/G7: a UK VAT credit note (VAT Notice 700 paras 18.2.3 to 18.2.5). The original invoice's
    official number and date, never its internal id; the VAT rate of the original supply, never today's rate."""
    from app.modules.billing.services import uk_vat_document as ukdoc

    if uk.original_number:
        dated = f" dated {_fmt_date(uk.original_date)}" if uk.original_date else ""
        detail_rows = detail_rows + [("Against invoice", f"{uk.original_number}{dated}")]
    org_id = getattr(credit_note, "organization_id", None)
    customer_lines = [getattr(customer, "billing_address", None), getattr(customer, "billing_country", None),
                      getattr(customer, "email", None)] + ukdoc.buyer_lines(db, org_id, customer,
                                                                                    uk.seller.terms)
    rows = [(r.description, r.quantity, r.rate_label, _fmt_money(r.net, currency), _fmt_money(r.vat, currency),
             _fmt_money(r.total, currency)) for r in uk.rows]
    terms, word = uk.seller.terms, uk.seller.terms.tax
    table = (["Description", "Qty", f"{word} rate", "Net amount", word, "Total"], rows, [51, 25, 22, 24, 24, 24])       # Qty fits "33.33% of 100"
    statements = []
    if uk.rate_note:
        statements.append(uk.rate_note)
    if uk.not_vat_credit:
        statements.append(terms.not_tax_credit)
    totals = [(f"Total credited excluding {word}", _fmt_money(uk.total_excluding_vat, currency))]
    for label, value in ((terms.zero_credits, uk.zero_rated_total),
                         (terms.exempt_credits, uk.exempt_total)):
        if value is not None:
            totals.append((label, _fmt_money(value, currency)))
    totals.append((f"{word} credited", _fmt_money(credit_note.tax_amount or 0, currency)))
    totals.append(("Total credited", _fmt_money(credit_note.total_amount, currency)))
    # Australia: a credit note that adjusts GST must say it is an adjustment note (AU-19 s 4(1)(a); Tax Lead, C5).
    adjusts = bool(terms.adjustment_title) and Decimal(str(credit_note.tax_amount or 0)) != 0
    return _build_document(
        title=terms.adjustment_title if adjusts else "Credit Note",
        reference_line=f"Credit note {credit_note.credit_note_number or ''}".strip() if adjusts else None,
        document_number=credit_note.credit_note_number or "",
        accent_color="#DC2626",
        org_name=ukdoc.heading_name(uk.seller) or "Zoiko Billing",
        org_address_lines=ukdoc.seller_block_lines(uk.seller, org_config)
        + ukdoc.without_number(seller_ids, uk.seller.vat_number),
        org_logo_url=org_logo_url,
        customer_name=getattr(customer, "display_name", None) or getattr(customer, "company_name", ""),
        customer_address_lines=customer_lines,
        detail_rows=detail_rows,
        item_rows=[],
        currency=currency,
        subtotal=None, discount_amount=None, tax_amount=None, total_amount=credit_note.total_amount,
        notes=_customer_note(credit_note, reason_required=adjusts),
        footer_text=getattr(org_config, "invoice_footer", None),
        footer_lines=ukdoc.footer_lines(uk.seller, org_config),
        uk_table=table, uk_totals=totals, uk_statements=statements,
    )


@styled
def generate_debit_note_pdf(debit_note, customer, org_config=None, db=None, invoice_number: Optional[str] = None) -> bytes:
    """Render a governed debit note PDF (P1-6): one row per debited line, the India GST split when the snapshot
    has it, and the IRN/signed QR when the note has an IRP record. All amounts come from the stored note."""
    org_config = issuing_config(db, debit_note, org_config)        # item 77: the company that issues it
    customer = issued_details.customer(db, debit_note, customer)     # item 358: as they were when it was issued
    org_name = getattr(org_config, "company_name", None) or "Zoiko Billing"
    currency = _document_currency(debit_note.currency, org_config)
    status = debit_note.status
    status_label = (status.value if hasattr(status, "value") else str(status)).replace("_", " ").title()
    detail_rows = [
        ("Issue Date", _fmt_date(debit_note.issue_date)),
        ("Status", status_label),
        ("Against Invoice", _against_invoice(db, debit_note) or invoice_number or "-"),
    ]
    tax_split, einvoice, item_rows, statements = [], None, [], []
    if db is not None:
        from app.modules.billing.debit_note_models import DebitNoteTaxLine
        from app.modules.tax import document_statutory as statutory

        org_id = debit_note.organization_id
        lines = (db.query(DebitNoteTaxLine).filter(DebitNoteTaxLine.debit_note_id == debit_note.id,
                                                   DebitNoteTaxLine.organization_id == org_id)
                 .order_by(DebitNoteTaxLine.id).all())
        seen = set()
        for l in lines:                                    # one row per debited line: its net and its tax
            if l.tax_quote_line_id in seen:
                continue
            seen.add(l.tax_quote_line_id)
            same = [x for x in lines if x.tax_quote_line_id == l.tax_quote_line_id]
            tax = sum((x.tax_amount for x in same), type(l.tax_amount)(0))
            item_rows.append((l.description or "Additional charge", "1", l.taxable_base, tax, l.taxable_base + tax))
        tax_split = statutory.debit_note_tax_split(db, org_id, debit_note.id)
        einvoice = statutory.einvoice_facts(db, org_id, "debit_note", debit_note.id)
        from app.modules.billing.services.in_gst_document import debit_note_meta, debit_note_statements

        detail_rows += debit_note_meta(db, debit_note)          # India, automatic GST only
        statements = debit_note_statements(db, debit_note)      # the same
    seller_ids, buyer_ids = _identifier_lines(db, debit_note, customer, org_config)
    if not item_rows:
        item_rows = [(debit_note.reason or "Debit note", "1", debit_note.subtotal, debit_note.tax_amount, debit_note.total_amount)]
    from app.modules.billing.services import uk_vat_document as ukdoc

    seller = ukdoc.seller(db, getattr(debit_note, "organization_id", None), debit_note, org_config)
    word = seller.terms.tax if seller.tax_layout else None      # item 394: a UK or Australian note has the same totals as the invoice
    if Decimal(str(debit_note.tax_amount or 0)) != 0:      # Australia: a debit note that adds GST is an adjustment note
        if seller.au_layout:
            return _au_debit_adjustment_pdf(seller, debit_note, customer, org_config, db, detail_rows[:2], item_rows,
                                            seller_ids, currency, invoice_number)

    return _build_document(
        title="Debit Note",
        document_number=debit_note.debit_note_number,
        accent_color="#B45309",
        org_name=org_name,
        org_address_lines=_org_address_lines(org_config) + seller_ids,
        org_logo_url=logo_for_document(org_config, db),
        customer_name=getattr(customer, "display_name", None) or getattr(customer, "company_name", ""),
        customer_address_lines=[getattr(customer, "billing_address", None), getattr(customer, "billing_country", None),
                                getattr(customer, "email", None)] + buyer_ids,
        detail_rows=detail_rows,
        item_rows=item_rows,
        currency=currency,
        subtotal=debit_note.subtotal,
        discount_amount=None,
        tax_amount=debit_note.tax_amount,
        total_amount=debit_note.total_amount,
        notes=getattr(debit_note, "reason", None),
        footer_text=getattr(org_config, "invoice_footer", None),
        tax_split=tax_split,
        einvoice=einvoice,
        uk_statements=statements or None,
        uk_totals=[(f"Total excluding {word}", _fmt_money(debit_note.subtotal, currency)),
                   (word, _fmt_money(debit_note.tax_amount, currency)),
                   ("Total", _fmt_money(debit_note.total_amount, currency))] if word else None,
    )


def _au_debit_adjustment_pdf(seller, debit_note, customer, org_config, db, detail_rows, item_rows, seller_ids, currency,
                             invoice_number) -> bytes:
    """C7: the Australian adjustment note for a debit note (AU-19 s 4(1)), laid out like the credit note's."""
    from app.modules.billing.models import Invoice
    from app.modules.billing.services import uk_vat_document as ukdoc

    org_id = getattr(debit_note, "organization_id", None)
    original = db.query(Invoice).filter(Invoice.id == debit_note.invoice_id, Invoice.organization_id == org_id).first() \
        if db is not None else None
    number = invoice_number or getattr(original, "invoice_number", None)
    if number:
        detail_rows = detail_rows + [("Original invoice", number)]
    if original is not None and original.issue_date:
        detail_rows = detail_rows + [("Original invoice date", _fmt_date(original.issue_date))]
    terms, word = seller.terms, seller.terms.tax

    labels = _debit_rate_labels(db, debit_note, terms)
    rows = [(desc, qty, labels[n] if n < len(labels) else "", _fmt_money(net, currency),
             _fmt_money(tax, currency), _fmt_money(total, currency))
            for n, (desc, qty, net, tax, total) in enumerate(item_rows)]
    return _build_document(
        title=terms.adjustment_title,
        reference_line=f"Debit note {debit_note.debit_note_number or ''}".strip(),
        document_number="",
        accent_color="#B45309",
        org_name=ukdoc.heading_name(seller) or "Zoiko Billing",
        org_address_lines=ukdoc.seller_block_lines(seller, org_config)
        + ukdoc.without_number(seller_ids, seller.vat_number),
        org_logo_url=logo_for_document(org_config, db),
        customer_name=getattr(customer, "display_name", None) or getattr(customer, "company_name", ""),
        customer_address_lines=[getattr(customer, "billing_address", None), getattr(customer, "billing_country", None),
                                getattr(customer, "email", None)] + ukdoc.buyer_lines(db, org_id, customer, terms),
        detail_rows=detail_rows,
        item_rows=[],
        currency=currency,
        subtotal=None, discount_amount=None, tax_amount=None, total_amount=debit_note.total_amount,
        notes=getattr(debit_note, "reason", None),
        footer_text=getattr(org_config, "invoice_footer", None),
        footer_lines=ukdoc.footer_lines(seller, org_config),
        uk_table=(["Description", "Qty", f"{word} rate", "Net amount", word, "Total"], rows, [62, 14, 22, 24, 24, 24]),
        uk_totals=[(f"Total added excluding {word}", _fmt_money(debit_note.subtotal, currency)),
                   (f"{word} added", _fmt_money(debit_note.tax_amount, currency)),
                   ("Total added", _fmt_money(debit_note.total_amount, currency))],
    )


def _debit_rate_labels(db, debit_note, terms) -> List[str]:
    """The rate label of each debited line, in the order the rows are printed, from the invoice's own tax snapshot."""
    if db is None:
        return []
    from app.modules.billing.debit_note_models import DebitNoteTaxLine
    from app.modules.billing.services.uk_vat_document import governed_rate_label
    from app.modules.tax.quote_models import TaxQuoteLine

    ids = [i for (i,) in db.query(DebitNoteTaxLine.tax_quote_line_id)
           .filter(DebitNoteTaxLine.debit_note_id == debit_note.id,
                   DebitNoteTaxLine.organization_id == debit_note.organization_id).order_by(DebitNoteTaxLine.id)]
    lines = {l.id: l for l in db.query(TaxQuoteLine).filter(TaxQuoteLine.id.in_(ids),
                                                            TaxQuoteLine.organization_id == debit_note.organization_id)}
    return [governed_rate_label(lines[i].outcome, lines[i].effective_rate, terms) for i in dict.fromkeys(ids) if i in lines]


def _money_document_seller(document, org_config, db=None):
    """Heading, seller block and footer of a refund or write-off (item 102): the company that issues it, with the contact
    details and the labelled VAT/GST number its invoices print. Returns (name, lines, footer lines or None, config)."""
    from app.modules.billing.services import uk_vat_document as ukdoc
    from app.modules.billing.services.document_prefs import prefs_from_config

    org_config = issuing_config(db, document, org_config)        # item 77: the company that issues it
    seller = ukdoc.seller(db, getattr(document, "organization_id", None), document, org_config)
    seller_ids = _identifier_lines(db, document, None, org_config)[0]
    if seller.tax_layout:
        return (ukdoc.heading_name(seller) or "Zoiko Billing", ukdoc.seller_block_lines(seller, org_config)
                + ukdoc.without_number(seller_ids, seller.vat_number),
                ukdoc.footer_lines(seller, org_config), org_config)
    value = lambda *names: next((v for v in (getattr(org_config, n, None) for n in names) if v), None)  # noqa: E731
    number = value("gst_number", "vat_number", "business_registration_number")
    label = prefs_from_config(org_config).registration_line   # Tax tab: "GSTIN: ..."
    if not label and number:
        label = ukdoc.seller_label(seller, org_config, number) if seller.local_labels else f"GSTIN: {number}"
    lines = [value("address_line1"), value("address_line2"),
             ", ".join(filter(None, [value("city"), value("state"), value("postal_code")])), value("country"),
             ", ".join(filter(None, [value("billing_email", "email"), value("billing_phone", "phone")])), value("website"), label]
    return value("company_name") or "Zoiko Billing", [ln for ln in lines if ln] + seller_ids, None, org_config


@styled
def generate_refund_pdf(refund, customer, org_config=None, db=None) -> bytes:
    """Render a simple, clean refund receipt PDF. Refunds have no line items
    (a single lump-sum amount, like credit notes) so the "items" table gets
    one synthetic row summarizing the refund."""
    org_name, org_address_lines, footer_lines, org_config = _money_document_seller(refund, org_config, db)
    org_logo_url = logo_for_document(org_config, db)

    customer_address_lines = [
        getattr(customer, "billing_address", None),
        getattr(customer, "billing_country", None),
        getattr(customer, "email", None),
    ]

    currency = _document_currency(refund.currency, org_config)
    refund_type = refund.refund_type
    type_label = (refund_type.value if hasattr(refund_type, "value") else str(refund_type)).replace("_", " ").title()
    refund_status = refund.status
    status_label = (refund_status.value if hasattr(refund_status, "value") else str(refund_status)).replace("_", " ").title()
    refund_method = getattr(refund, "refund_method", None)
    method_label = (refund_method.value if hasattr(refund_method, "value") else str(refund_method)).replace("_", " ").title() if refund_method else None

    detail_rows = [
        ("Refund Date", _fmt_date(refund.completed_at) or _fmt_date(refund.created_at)),
        ("Type", type_label),
        ("Status", status_label),
    ]
    if method_label:
        detail_rows.append(("Method", method_label))
    detail_rows += [(label, value) for label, value in (
        ("Payment refunded", _against_payment(db, refund)), ("Against Invoice", _against_paid_invoices(db, refund)),
        ("Against Credit Note", _credit_note_number(db, refund))) if value]
    if getattr(refund, "reference_number", None):
        detail_rows.append(("Reference #", refund.reference_number))

    item_rows = [
        (refund.reason or "Refund", "1", refund.amount, 0, refund.amount),
    ]

    return _build_document(
        title="Refund Receipt",
        document_number=refund.refund_number or f"#{refund.id}",
        accent_color="#0EA5E9",
        org_name=org_name,
        org_address_lines=org_address_lines,
        org_logo_url=org_logo_url,
        customer_name=getattr(customer, "display_name", None) or getattr(customer, "company_name", ""),
        customer_address_lines=customer_address_lines,
        detail_rows=detail_rows,
        item_rows=item_rows,
        currency=currency,
        subtotal=refund.amount,
        discount_amount=0,
        tax_amount=0,
        total_amount=refund.amount,
        notes=getattr(refund, "reason", None),
        footer_text=getattr(org_config, "invoice_footer", None),
        footer_lines=footer_lines,
    )


@styled
def generate_write_off_pdf(write_off, customer, org_config=None, db=None) -> bytes:
    """Render a simple, clean write-off notice PDF. Write-offs have no line
    items (a single lump-sum amount, like credit notes/refunds) so the
    "items" table gets one synthetic row summarizing the write-off."""
    org_name, org_address_lines, footer_lines, org_config = _money_document_seller(write_off, org_config, db)
    org_logo_url = logo_for_document(org_config, db)

    customer_address_lines = [
        getattr(customer, "billing_address", None),
        getattr(customer, "billing_country", None),
        getattr(customer, "email", None),
    ]

    currency = _document_currency(write_off.currency, org_config)
    write_off_type = write_off.write_off_type
    type_label = (write_off_type.value if hasattr(write_off_type, "value") else str(write_off_type)).replace("_", " ").title()
    wo_status = write_off.status
    status_label = (wo_status.value if hasattr(wo_status, "value") else str(wo_status)).replace("_", " ").title()
    adjustment_type = getattr(write_off, "adjustment_type", None)
    adjustment_label = (adjustment_type.value if hasattr(adjustment_type, "value") else str(adjustment_type)).replace("_", " ").title() if adjustment_type else None

    detail_rows = [
        ("Write-off Date", _fmt_date(write_off.executed_at) or _fmt_date(write_off.created_at)),
        ("Type", type_label),
        ("Status", status_label),
    ]
    if adjustment_label:
        detail_rows.append(("Adjustment Type", adjustment_label))
    against = _against_invoice(db, write_off)
    if against:
        detail_rows.append(("Against Invoice", against))

    item_rows = [
        (write_off.reason or "Write-off", "1", write_off.amount, 0, write_off.amount),
    ]

    return _build_document(
        title="Write-off Notice",
        document_number=write_off.write_off_number or f"#{write_off.id}",
        accent_color="#B45309",
        org_name=org_name,
        org_address_lines=org_address_lines,
        org_logo_url=org_logo_url,
        customer_name=getattr(customer, "display_name", None) or getattr(customer, "company_name", ""),
        customer_address_lines=customer_address_lines,
        detail_rows=detail_rows,
        item_rows=item_rows,
        currency=currency,
        subtotal=write_off.amount,
        discount_amount=0,
        tax_amount=0,
        total_amount=write_off.amount,
        notes=getattr(write_off, "notes", None) or getattr(write_off, "reason", None),
        footer_text=getattr(org_config, "invoice_footer", None),
        footer_lines=footer_lines,
    )


@styled
def generate_quote_pdf(quote, customer, items, org_config=None, db=None, status=None) -> bytes:
    """Render an estimate/quote PDF matching the on-screen invoice preview's
    design language (`_build_quote_document`). `items` is a list of
    QuotationItem rows; `db` is optional and only used to look up product
    codes / HSN for the items table and the org name when unset. `status` is the
    status the reader gets: the email that sends a draft attaches the PDF before
    the quotation is stored as SENT, and must not print "Draft" (as for invoices)."""
    org_config = issuing_config(db, quote, org_config)        # item 77: the company that issues it
    org_name = getattr(org_config, "company_name", None) or ""
    if not org_name and db is not None:
        from app.modules.organizations.models import Organization
        org_id = getattr(org_config, "organization_id", None)
        if org_id:
            row = db.query(Organization.organization_name, Organization.display_name).filter(
                Organization.id == org_id
            ).first()
            if row:
                org_name = row.organization_name or row.display_name or ""
    org_name = org_name or "Zoiko Billing"
    org_logo_url = logo_for_document(org_config, db)

    org_gstin = (getattr(org_config, "gst_number", None) or getattr(org_config, "vat_number", None)
                 or getattr(org_config, "business_registration_number", None))
    org_phone = getattr(org_config, "billing_phone", None) or getattr(org_config, "phone", None)
    org_email = getattr(org_config, "billing_email", None) or getattr(org_config, "email", None)
    org_website = getattr(org_config, "website", None)
    org_lines = [
        getattr(org_config, "address_line1", None),
        getattr(org_config, "address_line2", None),
        ", ".join(filter(None, [
            getattr(org_config, "city", None),
            getattr(org_config, "state", None),
            getattr(org_config, "postal_code", None),
        ])),
        getattr(org_config, "country", None),
    ]
    org_lines = [l for l in org_lines if l]
    if org_email and org_phone:
        org_lines.append(f"{org_email}, {org_phone}")
    elif org_email or org_phone:
        org_lines.append(org_email or org_phone)
    if org_website:
        org_lines.append(org_website)
    from app.modules.billing.services.document_prefs import prefs_from_config

    registration = prefs_from_config(org_config).registration_line   # Tax tab: "GSTIN: ..."
    # UK Part A, G4: a GB seller without a VAT number only gets the wrong 'GSTIN' labels fixed.
    from app.modules.billing.services import uk_vat_document as ukdoc

    q_seller = ukdoc.seller(db, getattr(quote, "organization_id", None), quote, org_config)
    if registration:
        org_lines.append(registration)
    elif org_gstin and q_seller.local_labels:
        org_lines.append(ukdoc.seller_label(q_seller, org_config, org_gstin))
    elif org_gstin:
        org_lines.append(f"GSTIN: {org_gstin}")

    customer_name = getattr(customer, "display_name", None) or getattr(customer, "company_name", "")
    customer_gstin = getattr(customer, "gst_number", None) or getattr(customer, "vat_number", None)
    customer_phone = getattr(customer, "phone", None) or getattr(customer, "mobile", None)
    customer_email = getattr(customer, "email", None)
    customer_lines = [
        getattr(customer, "billing_address", None),
        getattr(customer, "billing_country", None),
    ]
    customer_lines = [l for l in customer_lines if l]
    if customer_email and customer_phone:
        customer_lines.append(f"{customer_email}, {customer_phone}")
    elif customer_email or customer_phone:
        customer_lines.append(customer_email or customer_phone)
    quote_contact_lines = list(customer_lines)
    if customer_gstin and q_seller.local_labels:
        customer_lines.append(ukdoc.buyer_line(q_seller, customer))
    elif customer_gstin:
        customer_lines.append(f"GSTIN: {customer_gstin}")

    currency = _document_currency(quote.currency, org_config)
    status = status or quote.status
    status_label = (status.value if hasattr(status, "value") else str(status)).replace("_", " ").title()

    # Product codes / HSN lookup (optional, requires db) — mirrors the invoice PDF.
    product_lookup = line_codes.product_codes(db, getattr(quote, "organization_id", None), [getattr(i, "product_id", None) for i in items])

    item_rows = []
    for item in items:
        prod = product_lookup.get(getattr(item, "product_id", None), {})
        item_rows.append({
            "code": prod.get("code"),
            "description": item.description,
            "hsn": prod.get("hsn"),
            "qty": str(item.quantity),
            "unit_price": item.unit_price,
            "tax": item.tax_amount,
            "total": item.total_amount,
        })

    terms_source = (getattr(org_config, "invoice_terms_and_conditions", None)
                    or getattr(org_config, "invoice_terms", None)
                    or getattr(quote, "terms", None))
    terms_list = []
    if terms_source:
        terms_list = [t.strip() for t in str(terms_source).splitlines() if t.strip()]

    notes = getattr(quote, "notes", None)
    if not notes:
        notes = f"Thank you for your interest. This is an automatically generated estimate from {org_name}."

    org_footer_lines = [
        _org_legal_entity(org_config, org_name),
        _org_billing_address(org_config),
        getattr(org_config, "billing_phone", None) or getattr(org_config, "phone", None),
    ]

    if q_seller.tax_layout:     # UK, Australia: the company that sells (legal name, address, VAT no. / ABN), not the general settings
        org_lines = ukdoc.seller_block_lines(q_seller, org_config)
        customer_lines = quote_contact_lines + ukdoc.buyer_lines(db, getattr(quote, "organization_id", None), customer,
                                                                 q_seller.terms)
        org_footer_lines = ukdoc.footer_lines(q_seller, org_config)
    vat_held = _governed_quotation_without_tax(db, quote)
    total_shown = quote.total_amount
    if vat_held:
        from decimal import Decimal as _D

        total_shown = _D(str(quote.subtotal or 0)) - _D(str(quote.discount_amount or 0))
        for row in item_rows:
            if row["total"] is not None:
                row["total"] = _D(str(row["total"])) - _D(str(row["tax"] or 0))
    return _build_quote_document(
        vat_held=vat_held,
        tax_word=q_seller.terms.tax if q_seller.tax_layout else None,
        org_name=org_name,
        org_lines=org_lines,
        customer_name=customer_name,
        customer_lines=customer_lines,
        quote_number=quote.quote_number or f"#{quote.id}",
        reference=getattr(quote, "subject", None),
        currency=currency,
        issue_date=_fmt_date(quote.created_at),
        valid_until=_fmt_date(quote.valid_until) or "N/A",
        status_label=status_label,
        item_rows=item_rows,
        subtotal=quote.subtotal,
        discount=quote.discount_amount,
        tax=quote.tax_amount,
        total=total_shown,
        terms_list=terms_list,
        notes=notes,
        org_logo_url=org_logo_url,
        org_footer_lines=org_footer_lines,
        trial=_org_on_trial(db, getattr(quote, "organization_id", None)),
    )
