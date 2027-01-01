"""The invoice inside the email of a UK VAT or Australian GST invoice (item 397): the PDF's layout, simplified. It prints the texts
of `billing/services/vat_invoice.view`, so every amount is the one on the PDF and on the customer's page."""
from html import escape
from typing import Any, Dict, Iterable

_FONT = "font-family:'Inter','Segoe UI',Arial,sans-serif;"
_TABLE = f'role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" style="border-collapse:collapse;{_FONT}"'
_INK, _GREY, _TEAL = "color:#102D44;", "color:#4B5B68;", "color:#0B7A6F;"
_LINE = "border-bottom:1px solid #DDE3E8;"


def _label(text: str) -> str:
    return f'<div class="dark-teal" style="{_TEAL}font-size:11px;font-weight:700;letter-spacing:0.4px;padding-bottom:5px;">{escape(text)}</div>'


def _heading(text: str) -> str:
    return f'<div class="dark-text" style="{_INK}font-size:14px;font-weight:700;padding:22px 0 8px;">{escape(text)}</div>'


def _party(label: str, name: str, lines: Iterable[str]) -> str:
    rows = "".join(f'<div class="dark-muted" style="{_GREY}font-size:13px;line-height:19px;">{escape(t)}</div>' for t in lines if t)
    return f'{_label(label)}<div class="dark-text" style="{_INK}font-size:15px;font-weight:700;line-height:22px;">{escape(name)}</div>{rows}'


def _pair(label: str, value: str, *, strong: bool = False) -> str:
    size = "font-size:17px;font-weight:700;" if strong else "font-size:13px;font-weight:600;"
    top = "border-top:1px solid #DDE3E8;padding:9px 0;" if strong else "padding:4px 0;"
    return (f'<tr><td class="dark-{"text" if strong else "muted"} dark-border" style="{_INK if strong else _GREY}font-size:13px;'
            f'{"font-weight:700;" if strong else ""}{top}padding-right:12px;">{escape(label)}:</td>'
            f'<td class="dark-text dark-border" align="right" style="{_INK}{size}{top}white-space:nowrap;">{escape(value)}</td></tr>')


def _line(row: Dict[str, Any], word: str, shaded: bool) -> str:
    grey = "".join(f'<div class="dark-muted" style="{_GREY}font-size:12px;line-height:17px;">{escape(t)}</div>' for t in (
        row["detail"], *row["notes"], f'Qty {row["qty"]} × {row["gross_unit"]}, {word} {row["rate"]}', f'Net {row["net"]}, {word} {row["tax"]}') if t)
    shade = ' bgcolor="#F2F5F9" class="dark-row"' if shaded else ""
    return (f'<tr{shade}><td style="padding:11px 12px;"><div class="dark-text" style="{_INK}font-size:14px;font-weight:700;line-height:20px;">'
            f'{escape(row["title"])}</div>{grey}</td><td class="dark-text" align="right" valign="top" style="{_INK}font-size:14px;font-weight:700;'
            f'line-height:20px;padding:11px 12px;white-space:nowrap;">{escape(row["gross"])}</td></tr>')


def invoice_html(v: Dict[str, Any]) -> str:
    word = v["tax_word"]
    out = [f'<table {_TABLE}><tr><td class="dark-text" style="{_INK}font-size:22px;font-weight:800;line-height:28px;">{escape(v["title"])}</td></tr>'
           f'<tr><td class="dark-muted" style="{_GREY}font-size:14px;padding-bottom:14px;">{escape(v["number"])}</td></tr></table>']
    if v["test_banner"]:
        out.append('<div style="background-color:#FAF0DA;color:#6B4400;border-radius:6px;padding:10px 14px;margin-bottom:16px;'
                   f'font-size:13px;font-weight:700;{_FONT}">{escape(v["test_banner"])}</div>')
    b = v["balance"]
    out.append(f'<div style="background-color:#102D44;color:#FFFFFF;border-radius:8px;padding:16px 20px;margin-bottom:18px;{_FONT}">'
               f'<div style="font-size:11px;font-weight:700;letter-spacing:0.4px;">{escape(b["label"])}</div>'
               f'<div style="font-size:28px;font-weight:800;line-height:36px;">{escape(b["amount"])}</div>'
               f'<div style="font-size:13px;">{escape(b["note"])}</div></div>')
    details = "".join(_pair(*row) for row in v["details"])
    out.append(f'<table {_TABLE}><tr><td class="stack" width="52%" valign="top" style="padding-bottom:16px;">'
               f'{_party("SUPPLIER", v["supplier"]["name"], v["supplier"]["lines"])}</td>'
               f'<td class="stack" width="48%" valign="top" style="padding:0 0 16px 20px;">{_label("INVOICE DETAILS")}<table {_TABLE}>{details}</table></td></tr></table>')
    out.append(_party("BILL TO", v["bill_to"]["name"], v["bill_to"]["lines"]))
    if v["service_period"]:
        out.append(f'<div class="dark-text" style="{_INK}font-size:13px;font-weight:700;padding-top:16px;">Service period: {escape(v["service_period"])}</div>')
    head = (f'<tr><td bgcolor="#102D44" style="color:#FFFFFF;font-size:12px;font-weight:700;padding:10px 12px;border-radius:6px 0 0 0;">Description</td>'
            '<td bgcolor="#102D44" align="right" style="color:#FFFFFF;font-size:12px;font-weight:700;padding:10px 12px;border-radius:0 6px 0 0;">Gross</td></tr>')
    lines = "".join(_line(row, word, n % 2 == 1) for n, row in enumerate(v["lines"]))
    out.append(f'<div style="padding-top:14px;"><table {_TABLE}>{head}{lines}</table></div>')
    out += [f'<div class="dark-muted" style="{_GREY}font-size:12px;padding-top:10px;">{escape(t)}</div>' for t in v["statements"]]

    s = v["summary"]
    cells = [f'<td class="dark-muted" {"" if i == 0 else "align=right"} style="{_GREY}font-size:12px;font-weight:700;padding:8px 12px;">{escape(c)}</td>'
             for i, c in enumerate(s["columns"])]
    rows = [f'<tr>{"".join(cells)}</tr>'.replace("<tr>", '<tr bgcolor="#F2F5F9" class="dark-row">')]
    for row in s["rows"]:
        rows.append("<tr>" + "".join(
            f'<td class="dark-text dark-border" {"" if i == 0 else "align=right"} style="{_INK}font-size:13px;font-weight:{400 if i == 1 else 700};padding:9px 12px;{_LINE}">'
            f'{escape(c)}</td>' for i, c in enumerate(row)) + "</tr>")
    out.append(f'{_heading(s["title"])}<table {_TABLE}>{"".join(rows)}</table>')
    out.append(f'{_heading("INVOICE TOTALS")}<table {_TABLE}>{"".join(_pair(t["label"], t["value"], strong=t["kind"] == "total") for t in v["totals"])}</table>')
    out.append(f'<div style="height:8px;line-height:8px;font-size:1px;">&nbsp;</div><table {_TABLE}><tr><td bgcolor="#E6F3F1" class="dark-teal dark-mint" style="{_TEAL}font-size:14px;font-weight:700;padding:13px 14px;border-radius:6px 0 0 6px;">'
               f'Balance payable:</td><td bgcolor="#E6F3F1" class="dark-teal dark-mint" align="right" style="{_TEAL}font-size:20px;font-weight:800;padding:13px 14px;'
               f'border-radius:0 6px 6px 0;white-space:nowrap;">{escape(v["balance_payable"])}</td></tr></table>')
    p = v["payment"]
    out.append(_heading("PAYMENT & BILLING SUPPORT"))
    out += [f'<div class="dark-muted" style="{_GREY}font-size:13px;line-height:20px;">{escape(t)}</div>' for t in (p["quote"], *p["instructions"], p["support"]) if t]
    return "".join(out)
