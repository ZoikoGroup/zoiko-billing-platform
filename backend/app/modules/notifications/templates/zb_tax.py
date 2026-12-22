"""
modules/notifications/templates/zb_tax.py
-----------------------------------------
Render functions for the ZB-TAX-* (governed tax) template family.

ZB-TAX-001 (ZB-TAX-ARCH-001 Phase 8 PR 3): an emergency rollback affected
the organization's tax in a market. Sent to the organization's admins. It
never contains amounts, invoice numbers or customer names: the details are
in the organization's own review items.
"""
from html import escape

from app.modules.notifications.shell_renderer import render_t0_shell

_EYEBROW = "Tax Notice"


def render_zb_tax_001(context: dict):
    subject = "Tax rules were rolled back for one of your markets"
    body = (
        f"<p style=\"margin:0 0 16px 0;\">Hello {escape(str(context['recipient_first_name']))},</p>"
        f"<p style=\"margin:0 0 16px 0;\">Zoiko rolled back the tax rules for "
        f"<strong style=\"color:#FFFFFF;\">{escape(str(context['market_label']))}</strong> "
        f"({escape(str(context['date_range']))}).</p>"
        f"<p style=\"margin:0 0 16px 0;\">{escape(str(context['urgency']))} Draft quotes in this market may need "
        f"re-quoting. Issued invoices are not changed; any that need correcting will be reviewed with you.</p>"
        f"<p style=\"margin:0;\">Open your tax review items to see what is affected in your organization.</p>"
    )
    html = render_t0_shell(eyebrow=_EYEBROW, heading="Tax rules rolled back", body_html=body,
                           cta_label="Open review items", cta_url=context.get("review_url", "#"))
    return subject, html


def render_zb_tax_002(context: dict):
    """Phase 8 PR 4: a retroactive analysis of the organization's issued
    invoices is ready. No amounts: the figures are in the tenant's report."""
    subject = "A retroactive tax analysis of your invoices is ready"
    body = (
        f"<p style=\"margin:0 0 16px 0;\">Hello {escape(str(context['recipient_first_name']))},</p>"
        f"<p style=\"margin:0 0 16px 0;\">We compared your issued invoices for "
        f"<strong style=\"color:#FFFFFF;\">{escape(str(context['date_range']))}</strong> after "
        f"{escape(str(context['trigger']))}.</p>"
        f"<p style=\"margin:0;\">Issued invoices are not changed. Open the retroactive analysis report to see "
        f"which documents differ and what we propose.</p>"
    )
    html = render_t0_shell(eyebrow=_EYEBROW, heading="Retroactive tax analysis ready", body_html=body,
                           cta_label="Open the report", cta_url=context.get("report_url", "#"))
    return subject, html


def render_zb_tax_003(context: dict):
    """T4: an operations alert crossed its threshold. Counts, ages and market codes only; no tenant or customer data."""
    subject = "Operations alert: a health metric crossed its threshold"
    lines = "".join(f"<li style=\"margin:0 0 6px 0;\">{escape(str(x))}</li>" for x in context["alert_lines"])
    body = (
        f"<p style=\"margin:0 0 16px 0;\">Hello {escape(str(context['recipient_first_name']))},</p>"
        f"<p style=\"margin:0 0 16px 0;\">These operations health metrics crossed their alert threshold:</p>"
        f"<ul style=\"margin:0 0 16px 0;padding-left:20px;\">{lines}</ul>"
        f"<p style=\"margin:0;\">You get one notice when a metric starts firing, not one per check.</p>"
    )
    html = render_t0_shell(eyebrow="Operations", heading="Operations alert", body_html=body,
                           cta_label="Open operations health", cta_url=context.get("health_url", "#"))
    return subject, html


RENDERERS = {
    "ZB-TAX-003": render_zb_tax_003,
    "ZB-TAX-001": render_zb_tax_001,
    "ZB-TAX-002": render_zb_tax_002,
}
