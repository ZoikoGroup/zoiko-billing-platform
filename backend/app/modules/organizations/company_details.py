"""Item 382: the company's details are typed once. My Organization, Billing Settings and the record of the organization's own company
each keep them for their own readers (no shared table), and one save writes them all, or none, with one audit row.

  * A save in one place reaches the places that said the same before, and fills one that was empty. A place that said something else
    is never overwritten: `view` shows it and a person chooses once (`choose`).
  * A tax number reaches the places that already have one, and never fills an empty box: a document prints each box it finds filled,
    so the same number would be printed twice.
  * Only the default company, in the organization's own country, shares its details. Any other company keeps its own.
  * Issued documents keep what they were issued with (item 358); a number that comes from a registration stays locked (item 319).
  * Emails and the country are not shared here: a billing email may be another mailbox, and a company's country has its own rules."""
import hashlib
import json
import re
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from app.core.exceptions import BadRequestException, ConflictException

ORGANIZATION, SETTINGS, COMPANY = "organization", "billing_settings", "company"
PLACES = {ORGANIZATION: "My Organization", SETTINGS: "Billing Settings", COMPANY: "Company record"}
LABELS = {"name": "Company name", "legal_name": "Legal name", "company_number": "Company number", "tax_number": "Tax number",
          "address": "Address", "phone": "Phone", "website": "Website"}
_COLUMNS = {
    "name": {ORGANIZATION: ("organization_name",), SETTINGS: ("company_name",), COMPANY: ("display_name",)},
    "legal_name": {ORGANIZATION: ("legal_name",), COMPANY: ("legal_name",)},
    "company_number": {ORGANIZATION: ("registration_number",), SETTINGS: ("business_registration_number",), COMPANY: ("registration_number",)},
    "tax_number": {ORGANIZATION: ("tax_no",), SETTINGS: ("tax_number",), COMPANY: ("primary_tax_id",)},
    "phone": {ORGANIZATION: ("phone",), SETTINGS: ("billing_phone",), COMPANY: ("contact_phone",)},
    "website": {ORGANIZATION: ("website",), SETTINGS: ("website",)},
}
# The box of Billing Settings that holds the country's own number, beside the general one.
_TAX_BOX = {"GB": "vat_number", "IN": "gst_number", "AU": "business_registration_number"}
_ADDRESS = {ORGANIZATION: ("address", "city", "state", "postal_code"),
            SETTINGS: ("address_line1", "address_line2", "city", "state", "postal_code"),
            COMPANY: ("address_line1", "address_line2", "city", "postal_code")}
_LONGEST = {"phone": 30, "website": 500, "company_number": 100, "name": 200, "legal_name": 255}
#: What a Billing Admin sees but only an Org Admin changes, in Billing Settings.
SETTINGS_FIELDS = {"company_name": "Company name", "billing_phone": "Phone", "website": "Website", "address_line1": "Address", "address_line2": "Address",
                   "city": "City", "state": "State or region", "postal_code": "Postcode", "country": "Country", "tax_number": "Tax number",
                   "business_registration_number": "Company number", "vat_number": "VAT number", "gst_number": "GST number"}
ONLY_ADMIN = "Only an Organization Admin can change the company's details"


def _text(value: Any) -> str:
    return str(value or "").strip()


class _Records:
    """The three records of one organization. `company` is None when the default company is in another country, or there is none."""

    def __init__(self, db: Session, organization_id: int):
        from app.modules.tax import address_copies

        self.db, self.id = db, organization_id
        entity, org, cfg = address_copies._sources(db, organization_id)
        from app.core.company_numbers import country_code

        self.country = country_code(getattr(org, "country", None) or getattr(cfg, "country", None))
        linked = entity is not None and (not entity.country_code or not self.country or entity.country_code == self.country)
        self.rows = {ORGANIZATION: org, SETTINGS: cfg, COMPANY: entity if linked else None}

    def columns(self, key: str, place: str) -> tuple:
        if key == "company_number" and place == SETTINGS and self.country == "AU":
            return ()                                                        # that box is the ABN in Australia
        base = _COLUMNS[key].get(place, ())
        if key == "tax_number" and place == SETTINGS and self.country in _TAX_BOX:
            return (_TAX_BOX[self.country], *base)
        return base

    def value(self, key: str, place: str) -> str:
        row = self.rows[place]
        return next((_text(getattr(row, c)) for c in self.columns(key, place) if _text(getattr(row, c))), "") if row is not None else ""

    def shape(self, place: str) -> Optional[dict]:
        from app.modules.tax.address_copies import _company, _shape

        row = self.rows[place]
        if row is None:
            return None
        if place == COMPANY:
            return _company(row)
        if place == ORGANIZATION:
            return _shape(row.address, None, row.city, row.state, row.postal_code, row.country)
        return _shape(row.address_line1, row.address_line2, row.city, row.state, row.postal_code, row.country)

    def tax_is_registered(self) -> bool:
        from app.modules.tax import number_fill

        return self.rows[COMPANY] is not None and number_fill.from_registration(self.rows[COMPANY])


def _same(key: str, one: Any, two: Any, country: Optional[str]) -> bool:
    a, b = _text(one), _text(two)
    if key == "phone":
        return re.sub(r"\D", "", a) == re.sub(r"\D", "", b)
    if key == "website":
        a, b = (re.sub(r"^https?://(www\.)?", "", x.lower()).rstrip("/") for x in (a, b))
    elif key in ("tax_number", "company_number"):
        from app.modules.tax.number_fill import _key

        return _key(a, country) == _key(b, country)
    return a == b


def _blank(shape: dict) -> bool:
    return not any(shape[k] for k in ("address_line1", "address_line2", "city", "postal_code"))


def _write(records: _Records, place: str, values: Dict[str, Any], actor_id: Optional[int]) -> Dict[str, tuple]:
    """Set the columns that change on one record: {column: (old, new)}."""
    row, done = records.rows[place], {}
    for column, value in values.items():
        value = _text(value) or None
        if (getattr(row, column) or None) != value:
            done[column] = (getattr(row, column), value)
            setattr(row, column, value)
    if done and place != ORGANIZATION:
        row.updated_by = actor_id
    if done and place == COMPANY:
        row.version = (row.version or 1) + 1
        if "primary_tax_id" in done and row.primary_tax_id and not row.primary_tax_id_type:
            from app.modules.billing.utils.country_tax_profiles import get_country_tax_profile

            profile = get_country_tax_profile(row.country_code or records.country)
            row.primary_tax_id_type = "ABN" if records.country == "AU" else (profile.tax_id_label if profile else None)
    return done


def _address_columns(place: str, shape: dict, *, street: bool = True) -> dict:
    parts = {"city": shape["city"], "postal_code": shape["postal_code"]}
    if place != COMPANY:                                    # the company's region is a code with its own rules
        parts["state"] = shape["state"]
    if street:
        if place == ORGANIZATION:
            parts["address"] = ", ".join(filter(None, (shape["address_line1"], shape["address_line2"])))
        else:
            parts.update(address_line1=shape["address_line1"], address_line2=shape["address_line2"])
            if len(shape["address_line1"]) > 255 or len(shape["address_line2"]) > 255:
                raise BadRequestException("The street address is too long. Use at most 255 characters.")
    return parts


def _fits(key: str, value: str) -> None:
    if len(value) > _LONGEST.get(key, 10_000):
        raise BadRequestException(f"{LABELS[key]} is too long. Use at most {_LONGEST[key]} characters.")


def _tell(also: Dict[str, List[str]], place: str, key: str) -> None:
    also.setdefault(PLACES[place], [])
    if LABELS[key] not in also[PLACES[place]]:
        also[PLACES[place]].append(LABELS[key])


def follow(db: Session, organization_id: int, actor_id: Optional[int], place: str, before: Dict[str, Any], after: Dict[str, Any],
           *, entity_id: Optional[int] = None) -> Dict[str, List[str]]:
    """Bring the other places along with a save of one record. `before` and `after`: that record's own columns. Nothing is committed:
    the caller's one commit saves everything or nothing. Returns what else changed, {"Billing Settings": ["Phone"]}, for its audit row."""
    changed = {c: v for c, v in after.items() if _text(before.get(c)) != _text(v)}
    if not changed:
        return {}
    with db.no_autoflush:
        records = _Records(db, organization_id)
        if place == COMPANY and (records.rows[COMPANY] is None or records.rows[COMPANY].id != entity_id):
            return {}                                                             # another company's own details
        also: Dict[str, List[str]] = {}
        todo: Dict[str, dict] = {p: {} for p in PLACES}
        for key in _COLUMNS:
            mine = [c for c in records.columns(key, place) if c in changed]
            if not mine:
                continue
            # A box that was empty beside a filled one of the same number (Billing Settings has two): the filled one is the old value.
            old, new = _text(before.get(mine[0])) or records.value(key, place), _text(changed[mine[0]])
            if key == "legal_name" and not new:
                continue                                                          # a company always keeps its legal name
            _fits(key, new)
            if key == "tax_number" and place == SETTINGS and records.tax_is_registered() \
                    and not _same(key, new, records.rows[COMPANY].primary_tax_id, records.country):
                from app.modules.tax import number_fill

                number_fill.refuse_change(True)
            for other in PLACES:
                if records.rows[other] is None:
                    continue
                for column in records.columns(key, other):
                    if other == place and column in changed:
                        continue
                    current = getattr(records.rows[other], column)
                    if (not _text(current) and new and key != "tax_number") or (_text(current) and _same(key, current, old, records.country)):
                        if _text(current) != new:
                            todo[other][column] = new
                            if other != place:
                                _tell(also, other, key)
        if set(changed) & set(_ADDRESS[place]):
            _follow_address(records, place, before, changed, todo, also)
        for other, values in todo.items():
            if values:
                _write(records, other, values, actor_id)
    return also


def _follow_address(records: _Records, place: str, before: dict, changed: dict, todo: dict, also: dict) -> None:
    from app.core.company_numbers import country_code
    from app.modules.tax.address_copies import _key, _same_country, _shape

    row = records.rows[place]
    # My Organization may be moving to another country in this same save; Billing Settings then takes the new country right after.
    moving_from = country_code(before["country"]) if place == ORGANIZATION and before.get("country") else None
    was = {c: before[c] if c in before else getattr(row, c) for c in _ADDRESS[place]}
    now = {c: changed[c] if c in changed else getattr(row, c) for c in _ADDRESS[place]}

    def shape(v):
        return _shape(v.get("address", v.get("address_line1")), v.get("address_line2"), v.get("city"), v.get("state"), v.get("postal_code"), "")

    old, new = shape(was), shape(now)
    street = any(c in changed for c in ("address", "address_line1", "address_line2"))
    for other in PLACES:
        theirs = records.shape(other) if other != place else None
        if theirs is None:
            continue
        here = not records.country or _same_country(theirs["country"], records.country)
        if not here and not (other == SETTINGS and moving_from and _same_country(theirs["country"], moving_from)):
            continue
        blank = _blank(theirs)
        if not blank and _key({**theirs, "country": ""}) != _key(old):
            continue
        values = _address_columns(other, new, street=street or blank)
        if any(_text(getattr(records.rows[other], c)) != _text(v) for c, v in values.items()):
            todo[other].update(values)
            _tell(also, other, "address")


def for_settings(db: Session, current, data: Dict[str, Any], *, may_edit: bool) -> None:
    """Someone who is not an Org Admin sends the form back with the company's details in it: the same values are taken out, and a
    changed one is refused by name. Nothing else of the save is touched."""
    if may_edit:
        return
    refused = []
    for column, label in SETTINGS_FIELDS.items():
        if column in data and _text(data.pop(column)) != _text(getattr(current, column, None)):
            refused.append(label)
    if refused:
        from app.core.exceptions import ForbiddenException

        raise ForbiddenException(f"{ONLY_ADMIN}: {', '.join(dict.fromkeys(refused)).lower()}. Nothing was saved.")


# ── where they already differ: show it, and let a person choose once ─────────────────────────────────────────────────

def _options(records: _Records) -> Dict[str, List[dict]]:
    """{field: [{"places": [...], "raw": value, "text": what is shown}]} with more than one option."""
    from app.modules.tax.address_copies import _key, _line, _same_country
    from app.modules.tax.identifier_crypto import mask_or_none

    out = {}
    for key in _COLUMNS:
        found = []
        for place in PLACES:
            row = records.rows[place]
            for column in records.columns(key, place) if row is not None else ():
                raw = _text(getattr(row, column))
                if not raw:
                    continue
                hit = next((o for o in found if _same(key, o["raw"], raw, records.country)), None)
                if hit is None:
                    found.append({"places": [place], "raw": raw, "text": mask_or_none(raw) if key == "tax_number" else raw})
                elif place not in hit["places"]:
                    hit["places"].append(place)
        if len(found) > 1:
            out[key] = found
    found = []
    for place in PLACES:
        shape = records.shape(place)
        if shape is None or _blank(shape) or (records.country and not _same_country(shape["country"], records.country)):
            continue
        k = _key({**shape, "country": ""})
        hit = next((o for o in found if o["key"] == k), None)
        if hit is None:
            found.append({"places": [place], "raw": shape, "key": k, "text": _line(shape)})
        else:
            hit["places"].append(place)
    if len(found) > 1 or (found and _without_address(records)):
        out["address"] = found
    return out


def _without_address(records: _Records) -> List[str]:
    """The places with no address at all, beside one that has it (item 346)."""
    return [PLACES[p] for p in PLACES if (shape := records.shape(p)) is not None and _blank(shape)]


def _version(options: dict) -> str:
    said = {k: [[o["places"], o["raw"]] for o in v] for k, v in options.items()}
    return hashlib.sha256(json.dumps(said, sort_keys=True).encode()).hexdigest()[:16]


def view(db: Session, organization_id: int) -> dict:
    """What differs, for the box on the three pages. Read only; a tax number is masked."""
    records = _Records(db, organization_id)
    options = _options(records)
    locked = "tax_number" in options and records.tax_is_registered()
    fields = []
    for key in LABELS:
        if key not in options:
            continue
        rows = []
        for n, o in enumerate(options[key]):
            may = not (key == "tax_number" and locked) or _same(key, o["raw"], records.rows[COMPANY].primary_tax_id, records.country)
            rows.append({"option": n, "text": o["text"], "places": [PLACES[p] for p in o["places"]], "can_choose": may})
        fields.append({"key": key, "label": LABELS[key], "options": rows, "empty": _without_address(records) if key == "address" else [],
                       "note": "This number comes from the company's registration, so it is the only one you can choose." if key == "tax_number" and locked else None})
    company = records.rows[COMPANY]
    return {"fields": fields, "version": _version(options), "shared_company_id": company.id if company is not None else None,
            "tax_number_from_registration": records.tax_is_registered()}


def settings_changed(organization_id: int) -> None:
    """After the commit: this organization's Billing Settings are read again. Kept here because tax code uses no shared cache."""
    from app.core import cache_service

    cache_service.invalidate_billing_config(organization_id)


def choose(db: Session, organization_id: int, actor_id: int, *, version: str, choices: Dict[str, int]) -> dict:
    """Write the chosen value of each field in every place, in one commit with one audit row. `version`: the differences the person saw."""
    from app.core import company_numbers
    from app.modules.billing.models import BillingAuditAction
    from app.modules.billing.services.audit_service import BillingAuditService
    from app.modules.tax import number_fill
    from app.modules.tax.identifier_crypto import mask_or_none

    records = _Records(db, organization_id)
    options = _options(records)
    if version != _version(options):
        raise ConflictException("The company's details have changed since you opened them. Look again, then choose.", error_code="DETAILS_CHANGED")
    if not choices or any(k not in options or not 0 <= n < len(options[k]) for k, n in choices.items()):
        raise BadRequestException("Choose one of the values shown.")
    old, new = {}, {}
    try:
        for key, n in choices.items():
            raw = options[key][n]["raw"]
            if key == "address":
                wanted = {p: _address_columns(p, raw) for p in PLACES if records.rows[p] is not None}
            else:
                _fits(key, raw)
                if key == "tax_number":
                    if records.tax_is_registered() and not _same(key, raw, records.rows[COMPANY].primary_tax_id, records.country):
                        number_fill.refuse_change(True)
                    raw = company_numbers.checked(db, organization_id, raw, records.country, state=getattr(records.rows[ORGANIZATION], "state", None))
                elif key == "company_number":
                    raw = company_numbers.checked(db, organization_id, raw, records.country, company=True)
                elif key == "website":
                    from app.modules.billing.services.settings_service import validate_website

                    if validate_website(raw):
                        raise BadRequestException("This website is not a full address. Correct it first, for example https://example.com.")
                wanted = {p: {c: raw for c in records.columns(key, p) if key != "tax_number" or _text(getattr(records.rows[p], c))}
                          for p in PLACES if records.rows[p] is not None}
            for place, values in wanted.items():
                for column, (a, b) in _write(records, place, values, actor_id).items():
                    hide = mask_or_none if key == "tax_number" else (lambda v: v)
                    name = f"{PLACES[place]}: {column.replace('_', ' ')}"
                    old[name], new[name] = hide(a), hide(b)
        if new:
            BillingAuditService(db).log_no_commit(organization_id, actor_id, BillingAuditAction.UPDATE, "Organization", organization_id, old_values=old,
                                                  new_values={**new, "note": "One value was chosen for company details that differed."})
        db.commit()
    except Exception:
        db.rollback()
        raise
    settings_changed(organization_id)
    return view(db, organization_id)
