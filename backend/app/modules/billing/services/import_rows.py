"""Row filtering shared by the CSV/XLSX import services (customers,
products, tax rates)."""

from typing import Iterable


def is_comment_row(values: Iterable) -> bool:
    """True for a template instruction row: its first non-empty cell starts
    with '#'.

    The downloadable CSV templates end with "# Field: note" lines. The CSV
    reader splits those on commas, so without this check a line like
    "# Billing Country: Optional. e.g. US, IN, CA" was imported as a
    customer named "# Billing Country: ..." with display name "IN".
    """
    for v in values:
        text = "" if v is None else str(v).strip()
        if text:
            return text.startswith("#")
    return False
