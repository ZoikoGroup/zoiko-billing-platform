"""The PDF of a VAT or GST invoice in the design of 1 January 2027 (item 397). It prints the texts of `vat_invoice.view` and
works nothing out itself. A short invoice is one page; a longer one repeats the invoice number and the line headings, and every
page says "Page X of Y"."""
from io import BytesIO
from typing import Any, Dict, Optional

from reportlab.lib.colors import HexColor, white
from reportlab.lib.enums import TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase.pdfmetrics import stringWidth
from reportlab.pdfgen.canvas import Canvas
from reportlab.platypus import (BaseDocTemplate, Frame, HRFlowable, KeepTogether, NextPageTemplate, PageTemplate, Paragraph, Spacer,
                                Table, TableStyle)

NAVY, TEAL, INK = HexColor("#102D44"), HexColor("#0B7A6F"), HexColor("#102D44")
GREY, LINE, ROW = HexColor("#4B5B68"), HexColor("#DDE3E8"), HexColor("#F2F5F9")
MINT, CREAM, BROWN = HexColor("#E6F3F1"), HexColor("#FAF0DA"), HexColor("#6B4400")
MARGIN = 12.7 * mm
WIDTH = A4[0] - 2 * MARGIN
FOOTER = 17 * mm
#: Description, Qty, Net/unit, Gross/unit, Rate, Net, VAT, Gross: the width between the margins, in mm.
COLUMNS = (57.6, 11, 22, 22, 15, 19, 18, 20)


def _style(size: float, color=INK, bold: bool = False, right: bool = False, leading: Optional[float] = None) -> ParagraphStyle:
    return ParagraphStyle(f"v{size}{bold}{right}", fontName="Helvetica-Bold" if bold else "Helvetica", fontSize=size,
                          leading=leading or size * 1.32, textColor=color, alignment=TA_RIGHT if right else 0,
                          splitLongWords=1)


def _p(text: Any, style: ParagraphStyle) -> Paragraph:
    from app.modules.billing.services.pdf_service import _xml

    return Paragraph(_xml(text).replace("\n", "<br/>"), style)


def _plain(*more) -> TableStyle:
    return TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                       ("TOPPADDING", (0, 0), (-1, -1), 0), ("BOTTOMPADDING", (0, 0), (-1, -1), 0), *more])


def _fit(texts, width: float, size: float, bold: bool = False, smallest: float = 5.5) -> float:
    """The largest size, up to `size`, at which every text stays on one line of `width`."""
    font = "Helvetica-Bold" if bold else "Helvetica"
    widest = max((stringWidth(t, font, size) for t in texts), default=0)
    return size if widest <= width else max(smallest, size * width / widest)


class _Pages(Canvas):
    """Writes the foot of every page at the end, when the number of pages is known."""

    def __init__(self, *args, foot: str = "", **kwargs):
        super().__init__(*args, **kwargs)
        self._foot, self._kept = foot, []

    def showPage(self):
        self._kept.append(dict(self.__dict__))
        self._startPage()

    def save(self):
        for number, page in enumerate(self._kept, start=1):
            self.__dict__.update(page)
            self.setStrokeColor(LINE)
            self.setLineWidth(0.75)
            self.line(MARGIN, 13 * mm, A4[0] - MARGIN, 13 * mm)
            self.setFillColor(GREY)
            self.setFont("Helvetica", _fit([self._foot], WIDTH - 25 * mm, 8))
            self.drawString(MARGIN, 8.5 * mm, self._foot)
            self.setFont("Helvetica", 8)
            self.drawRightString(A4[0] - MARGIN, 8.5 * mm, f"Page {number} of {len(self._kept)}")
            super().showPage()
        super().save()


def _banner(text: str) -> Table:
    box = Table([[_p(text, _style(9, BROWN, bold=True))]], colWidths=[WIDTH])
    box.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), CREAM), ("ROUNDEDCORNERS", [4] * 4), ("LEFTPADDING", (0, 0), (-1, -1), 9),
                             ("TOPPADDING", (0, 0), (-1, -1), 5), ("BOTTOMPADDING", (0, 0), (-1, -1), 6)]))
    return box


def _pairs(rows, width: float, size: float = 9) -> Table:
    """Label on the left, bold value on the right."""
    table = Table([[_p(a, _style(size, GREY)), _p(b, _style(size, bold=True, right=True))] for a, b in rows],
                  colWidths=[width * 0.45, width * 0.55])
    table.setStyle(_plain(("BOTTOMPADDING", (0, 0), (-1, -1), 2.4)))
    return table


def _head(v: Dict[str, Any], logo) -> list:
    from app.modules.billing.services.pdf_service import _fetch_logo_flowable

    left_width, right_width = WIDTH * 0.55, WIDTH * 0.45
    picture = _fetch_logo_flowable(logo, max_width_mm=60, max_height_mm=16)
    if picture is not None:
        picture.hAlign = "LEFT"
        left = [picture]
    else:
        brand = v["brand"].upper()
        size = _fit([brand], left_width - 4 * mm, 20, bold=True, smallest=13)
        left = [_p(brand, _style(size, bold=True, leading=size * 1.15)), Spacer(1, 1.2 * mm)]
        left.append(_p(v["brand_country"], _style(9, TEAL, bold=True)))
    right = [_p(v["title"], _style(23, bold=True, right=True, leading=26)),
             _p(v["number"], _style(_fit([v["number"]], right_width, 11.5), GREY, right=True))]
    head = Table([[left, right]], colWidths=[left_width, right_width])
    head.setStyle(_plain())
    out = [head, Spacer(1, 3.5 * mm)]
    if v["test_banner"]:
        out += [_banner(v["test_banner"]), Spacer(1, 4 * mm)]
    else:
        out.append(Spacer(1, 1.5 * mm))
    return out


def _party(label: str, name: str, lines) -> list:
    return [_p(label, _style(8, TEAL, bold=True)), Spacer(1, 1 * mm), _p(name, _style(12, bold=True)), Spacer(1, 0.6 * mm),
            *[_p(line, _style(9, GREY, leading=12.4)) for line in lines if line]]


def _balance_box(v: Dict[str, Any], width: float) -> Table:
    b = v["balance"]
    box = Table([[_p(b["label"], _style(8, white, bold=True))],
                 [_p(b["amount"], _style(_fit([b["amount"]], width - 10 * mm, 25, bold=True), white, bold=True, leading=29))],
                 [_p(b["note"], _style(8.5, white))]], colWidths=[width])
    box.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), NAVY), ("ROUNDEDCORNERS", [5] * 4), ("LEFTPADDING", (0, 0), (-1, -1), 5 * mm),
                             ("RIGHTPADDING", (0, 0), (-1, -1), 5 * mm), ("TOPPADDING", (0, 0), (-1, -1), 1),
                             ("BOTTOMPADDING", (0, 0), (-1, -1), 1), ("TOPPADDING", (0, 0), (-1, 0), 8), ("BOTTOMPADDING", (0, -1), (-1, -1), 8)]))
    return box


def _parties(v: Dict[str, Any]) -> list:
    left, right = WIDTH * 0.567, WIDTH * 0.433
    top = Table([[_party("SUPPLIER", v["supplier"]["name"], v["supplier"]["lines"]),
                  [_p("INVOICE DETAILS", _style(8, TEAL, bold=True)), Spacer(1, 1.6 * mm), _pairs(v["details"], right)]]],
                colWidths=[left, right])
    top.setStyle(_plain(("RIGHTPADDING", (0, 0), (0, 0), 8 * mm)))
    below = Table([[_party("BILL TO", v["bill_to"]["name"], v["bill_to"]["lines"]), _balance_box(v, right)]], colWidths=[left, right])
    below.setStyle(_plain(("RIGHTPADDING", (0, 0), (0, 0), 8 * mm)))
    return [top, Spacer(1, 3 * mm), HRFlowable(width="100%", thickness=0.75, color=LINE), Spacer(1, 4 * mm), below, Spacer(1, 4 * mm)]


def _lines(v: Dict[str, Any]) -> Table:
    keys = ("qty", "net_unit", "gross_unit", "rate", "net", "tax", "gross")
    widths = [w * mm for w in COLUMNS]
    sizes = [7.5 if k == "rate" else _fit([row[k] for row in v["lines"]], w - 2.6 * mm, 8, bold=k == "gross")
             for k, w in zip(keys, widths[1:])]
    data = [[_p(c, _style(8, white, bold=True, right=i > 0)) for i, c in enumerate(v["columns"])]]
    for row in v["lines"]:
        text = [_p(row["title"], _style(9.5, bold=True))]
        text += [_p(t, _style(8, GREY, leading=10.6)) for t in (row["detail"], *row["notes"]) if t]
        data.append([text] + [_p(row[k], _style(size, bold=k == "gross", right=True)) for k, size in zip(keys, sizes)])
    table = Table(data, colWidths=widths, repeatRows=1, hAlign="LEFT")
    table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), NAVY), ("ROUNDEDCORNERS", [4, 4, 0, 0]),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [white, ROW]), ("LINEBELOW", (0, -1), (-1, -1), 0.75, LINE),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("LEFTPADDING", (0, 0), (-1, -1), 1.3 * mm), ("RIGHTPADDING", (0, 0), (-1, -1), 1.3 * mm),
        ("LEFTPADDING", (0, 0), (0, -1), 3 * mm), ("RIGHTPADDING", (-1, 0), (-1, -1), 3 * mm),
        ("TOPPADDING", (0, 0), (-1, -1), 6), ("BOTTOMPADDING", (0, 0), (-1, -1), 7),
    ]))
    return table


def _summary(v: Dict[str, Any], width: float) -> list:
    s = v["summary"]
    data = [[_p(c, _style(8, GREY, bold=True, right=i > 0)) for i, c in enumerate(s["columns"])]]
    data += [[_p(a, _style(9, bold=True)), _p(b, _style(9.5, right=True)), _p(c, _style(9.5, bold=True, right=True))] for a, b, c in s["rows"]]
    table = Table(data, colWidths=[width * 0.36, width * 0.32, width * 0.32], hAlign="LEFT")
    table.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), ROW), ("LINEBELOW", (0, 1), (-1, -1), 0.75, LINE), ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                               ("LEFTPADDING", (0, 0), (-1, -1), 3 * mm), ("RIGHTPADDING", (0, 0), (-1, -1), 3 * mm),
                               ("TOPPADDING", (0, 0), (-1, -1), 5), ("BOTTOMPADDING", (0, 0), (-1, -1), 6)]))
    return [_p(s["title"], _style(10.5, bold=True)), Spacer(1, 2 * mm), table]


def _totals(v: Dict[str, Any], width: float) -> list:
    data, rules = [], []
    for i, row in enumerate(v["totals"]):
        main = row["kind"] == "total"
        label = _style(10 if main else 9, INK if main else GREY, bold=main)
        value = _style(_fit([row["value"]], width * 0.45, 14 if main else 10, bold=True), bold=main or i < len(v["totals"]) - 1, right=True)
        data.append([_p(row["label"], label), _p(row["value"], value)])
        if main:
            rules += [("LINEABOVE", (0, i), (-1, i), 0.75, LINE), ("TOPPADDING", (0, i), (-1, i), 6), ("BOTTOMPADDING", (0, i), (-1, i), 6)]
    table = Table(data, colWidths=[width * 0.55, width * 0.45])
    table.setStyle(_plain(("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("BOTTOMPADDING", (0, 0), (-1, -1), 5), *rules))
    payable = Table([[_p("Balance payable", _style(10.5, TEAL, bold=True)),
                      _p(v["balance_payable"], _style(_fit([v["balance_payable"]], width * 0.5, 16, bold=True), TEAL, bold=True, right=True))]],
                    colWidths=[width * 0.45, width * 0.55])
    payable.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), MINT), ("ROUNDEDCORNERS", [4] * 4), ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                                 ("LEFTPADDING", (0, 0), (-1, -1), 3 * mm), ("RIGHTPADDING", (0, 0), (-1, -1), 3 * mm),
                                 ("TOPPADDING", (0, 0), (-1, -1), 7), ("BOTTOMPADDING", (0, 0), (-1, -1), 9)]))
    return [_p("INVOICE TOTALS", _style(10.5, bold=True)), Spacer(1, 2.5 * mm), table, Spacer(1, 1.5 * mm), payable]


def _payment(v: Dict[str, Any]) -> list:
    p = v["payment"]
    out = [Spacer(1, 5 * mm), HRFlowable(width="100%", thickness=0.75, color=LINE), Spacer(1, 3 * mm),
           _p("PAYMENT & BILLING SUPPORT", _style(9.5, bold=True)), Spacer(1, 1 * mm), _p(p["quote"], _style(9))]
    return [KeepTogether(out)] + [_p(t, _style(9, GREY)) for t in (*p["instructions"], p["support"], v["notes"]) if t]


def render(v: Dict[str, Any], *, logo=None, trial: bool = False, watermark: Optional[str] = None) -> bytes:
    from app.modules.billing.services import pdf_service as shared

    def page(canvas, doc, later: bool):
        canvas.saveState()
        canvas.setFillColor(NAVY)
        canvas.rect(0, A4[1] - 3 * mm, A4[0], 3 * mm, stroke=0, fill=1)
        canvas.restoreState()
        if watermark:
            shared._draw_watermark(canvas, doc, watermark)
        if trial:
            shared._draw_trial_banner(canvas, doc)
        if later:
            canvas.saveState()
            canvas.setFillColor(INK)
            canvas.setFont("Helvetica-Bold", 10)
            canvas.drawString(MARGIN, A4[1] - 15 * mm, f"{v['title']} {v['number']}")
            canvas.setFillColor(BROWN if v["test_banner"] else GREY)
            canvas.setFont("Helvetica-Bold" if v["test_banner"] else "Helvetica", 8.5)
            canvas.drawRightString(A4[0] - MARGIN, A4[1] - 15 * mm, v["test_banner"] or v["supplier"]["name"][:60])
            canvas.restoreState()

    frame = dict(leftPadding=0, rightPadding=0, topPadding=0, bottomPadding=0)
    buffer = BytesIO()
    doc = BaseDocTemplate(buffer, pagesize=A4, title=f"{v['title'].title().replace('Vat', 'VAT')} {v['number']}", author=v["footer"], pageTemplates=[
        PageTemplate("first", [Frame(MARGIN, FOOTER, WIDTH, A4[1] - FOOTER - 11 * mm, **frame)], onPage=lambda c, d: page(c, d, False)),
        PageTemplate("later", [Frame(MARGIN, FOOTER, WIDTH, A4[1] - FOOTER - 19 * mm, **frame)], onPage=lambda c, d: page(c, d, True))])
    left, gap, right = WIDTH * 0.475, WIDTH * 0.073, WIDTH * 0.452
    figures = Table([[_summary(v, left), "", _totals(v, right)]], colWidths=[left, gap, right])
    figures.setStyle(_plain())
    story = [NextPageTemplate("later"), *_head(v, logo), *_parties(v)]
    if v["service_period"]:
        story += [_p(f"Service period: {v['service_period']}", _style(9.5, bold=True)), Spacer(1, 2.5 * mm)]
    story.append(_lines(v))
    if v["statements"]:
        story.append(Spacer(1, 3 * mm))
        story += [_p(t, _style(8.5, GREY)) for t in v["statements"]]
    story += [Spacer(1, 5 * mm), KeepTogether([figures]), *_payment(v)]
    foot = f"{v['footer']}  •  {shared.POWERED_BY}"
    doc.build(story, canvasmaker=lambda *a, **k: _Pages(*a, foot=foot, **k))
    return buffer.getvalue()
