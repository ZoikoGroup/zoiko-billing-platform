"""The tax columns of the product and customer import (item 248, 30 Dec 2026): a product's tax code, and a customer's split
address with the same postcode and state checks as the customer form. Problems are shown in the preview, before anything is saved.
An imported tax code is only a proposal: the Finance Approver decides it."""
from __future__ import annotations

import re
import unicodedata
from typing import List, Optional

from sqlalchemy.orm import Session

ADDRESS = ("address_city", "address_state", "address_postcode")
_POSTCODE = {"AU": r"\d{4}", "GB": r"[A-Z]{1,2}\d[A-Z\d]?\s*\d[A-Z]{2}", "IN": r"[1-9]\d{2}\s?\d{3}"}


def territory_in(mapped: dict, field: str) -> Optional[str]:
    """Item 263: a file may say NF, CX or CC (or the island's name) as the country. The country becomes AU and the code of the
    territory is returned; None for any other country."""
    from app.modules.tax.geo_reference import external_territories

    said = _plain(mapped.get(field))
    for code, (name, _) in external_territories().items():
        if said in (_plain(code), _plain(name), _plain(name.replace("(Keeling) ", ""))):
            mapped[field] = "AU"
            return code
    return None


def _outside_gst(name: str) -> str:
    return (f"{name} is an Australian external territory, outside the area GST applies to. The country is saved as Australia with this territory, and an "
            "invoice on automatic GST for this customer is held.")


def territory_note(code: str) -> str:
    from app.modules.tax.geo_reference import external_territories

    return _outside_gst(external_territories()[code][0])


def _use_territory(mapped: dict, code: str) -> str:
    """Puts the territory in the row's address and returns the note for it."""
    from app.modules.tax.geo_reference import external_territories

    name, postcode = external_territories()[code]
    mapped["address_state"] = code
    mapped["address_postcode"] = mapped.get("address_postcode") or postcode
    mapped["address_city"] = mapped.get("address_city") or name
    return _outside_gst(name)


def states_of_postcode(postcode: str, country: str) -> List[str]:
    from app.modules.tax.geo_reference import external_territories, postcode_reference

    pc = (postcode or "").strip().upper()
    if country == "AU" and re.fullmatch(r"\d{4}", pc):
        island = next((c for c, (_, own) in external_territories().items() if own == pc), None)
        return [island] if island else next((s for a, b, s in postcode_reference()["AU"]["ranges"] if a <= pc <= b), [])
    if country == "GB" and re.fullmatch(_POSTCODE["GB"], pc):
        return postcode_reference()["GB"]["areas"].get(re.match(r"[A-Z]{1,2}", pc)[0], [])
    return []


def _plain(value) -> str:
    text = unicodedata.normalize("NFD", str(value or ""))
    return "".join(c for c in text if not unicodedata.combining(c)).strip().lower()


def _state(country: str, value: str) -> Optional[str]:
    """The code of a state typed by its code or its name, or None."""
    from app.modules.tax.geo_reference import subdivision_names

    names = subdivision_names(country)
    return next((c for c, n in names.items() if _plain(value) in (_plain(c), _plain(n), _plain(f"{country}-{c}"))), None)


def check_address(mapped: dict, territory: Optional[str] = None) -> tuple:
    """(errors, warnings) of one customer row, and its state as a code. Only a row that uses the split columns is checked, so a
    file without them works as before."""
    from app.modules.tax.geo_reference import country_name, external_territories, subdivision_names

    if territory:                                       # the file said NF, CX or CC as the country
        said = _state("AU", mapped.get("address_state") or territory)
        if said != territory:
            return [f"The country is {external_territories()[territory][0]}, but the state is '{mapped['address_state']}'."], []
        note = _use_territory(mapped, territory)
        own = external_territories()[territory][1]
        wrong = str(mapped["address_postcode"]).strip() != own
        return ([f"The postcode of {external_territories()[territory][0]} is {own}."] if wrong else []), [note]
    city, state, postcode = (str(mapped.get(k) or "").strip() for k in ADDRESS)
    country, errors, warnings = mapped.get("billing_country") or "", [], []
    if not (city or state or postcode):
        return errors, warnings
    if not country:
        return ["The address has no country. Add a Billing Country column with a name or 2-letter code."], warnings
    if not str(mapped.get("billing_address") or "").strip():
        errors.append("The address has no street. Fill the Billing Street column.")
    if postcode and country in _POSTCODE and not re.fullmatch(_POSTCODE[country], postcode.upper()):
        errors.append(f"'{postcode}' is not a postcode of {country_name(country)}.")
    names = subdivision_names(country)
    island = next(iter(states_of_postcode(postcode, country)), None) if country == "AU" else None
    # The post office writes "NORFOLK ISLAND NSW 2899" and "... WA 6798": the postcode says it is the territory.
    if island in external_territories() and (not state or _state("AU", state) in ("NSW", "WA", island)):
        warnings.append(_use_territory(mapped, island))
    elif state and _state(country, state) in external_territories() and not postcode:
        warnings.append(_use_territory(mapped, _state(country, state)))
    elif state and names:
        code = _state(country, state)
        if code is None:
            errors.append(f"'{state}' is not a state or region of {country_name(country)}.")
        else:
            mapped["address_state"] = code
            fits = states_of_postcode(postcode, country)
            if fits and code not in fits:
                errors.append(f"Postcode {postcode.upper()} is in {' or '.join(names.get(s, s) for s in fits)}, not {names.get(code, code)}.")
    elif not state and country == "AU":
        warnings.append("The address has no state. Add it so the address is complete.")
    if country in _POSTCODE and not mapped.get("address_postcode"):
        warnings.append("The address has no postcode.")
    return errors, warnings


def address_parts(mapped: dict) -> Optional[dict]:
    """The split address of a checked row, taken out of the row (they are no columns of a customer), or None."""
    city, state, postcode = (str(mapped.pop(k, None) or "").strip() for k in ADDRESS)
    if not (city or state or postcode):
        return None
    return {"line1": str(mapped.get("billing_address") or "").strip(), "city": city, "subdivision_code": state, "postal_code": postcode.upper()}


def printed(parts: dict, country: str) -> str:
    """As the customer form writes it: "12 George St, Sydney, NSW 2000" (a UK address without its nation)."""
    from app.modules.tax.geo_reference import external_territories

    unprinted = country == "GB" or (country == "AU" and parts["subdivision_code"] in external_territories())
    place = " ".join(x for x in ("" if unprinted else parts["subdivision_code"], parts["postal_code"]) if x)
    return ", ".join(x for x in (parts["line1"], parts["city"], place) if x)


def with_address(data: dict, parts: Optional[dict]) -> dict:
    """The customer's fields with the printed address and its parts kept beside it, like the form saves them."""
    if parts is None:
        return data
    text = printed(parts, data.get("billing_country") or "")
    return {**data, "billing_address": text, "custom_fields": {**(data.get("custom_fields") or {}), "billing_address_parts": {**parts, "text": text}}}


def still_to_confirm(mapped: dict) -> Optional[str]:
    """Item 274: what is still missing from the row's tax address after the import, in plain words, or None."""
    from app.modules.tax.geo_reference import country_name

    country = mapped.get("billing_country") or ""
    if not country:
        return "No country: tax can't be worked out until you add it on the customer."
    if country not in _POSTCODE:
        return None
    names = {"address_city": "town", "address_state": "state", "address_postcode": "postcode"}
    missing = [n for k, n in names.items() if not str(mapped.get(k) or "").strip() and not (k == "address_state" and country == "GB")]
    if not missing:
        return None
    text = missing[0] if len(missing) == 1 else f"{', '.join(missing[:-1])} and {missing[-1]}"
    return f"The country is saved as {country_name(country)}. Confirm the {text} afterwards."


def island_in_text(text) -> Optional[str]:
    """The external territory an old one-box address names, by its own postcode at the end or by its name; else None. Without it,
    saving only "Australia" would charge GST where it doesn't apply."""
    from app.modules.tax.geo_reference import external_territories

    said = re.sub(r"[\s,.]*\b(australia|au|aus)$", "", " ".join(_plain(text).split()).rstrip(" ,."))
    last = re.search(r"\b(\d{4})$", said)
    for code, (name, own) in external_territories().items():
        named = any(re.search(rf"\b{re.escape(n)}\b", said) for n in (_plain(name), _plain(name.replace("(Keeling) ", ""))))
        if (last and last[1] == own) or (named and not last):
            return code
    return None


def record_country(db: Session, organization_id: int, actor_id: int, customer, country: str):
    """The country of an address that has no separate fields, for tax (item 274). An address in an external territory keeps it."""
    from app.modules.tax.buyer_evidence_service import BuyerEvidenceService
    from app.modules.tax.enums import AddressRole
    from app.modules.tax.geo_reference import external_territories

    island = island_in_text(customer.billing_address) if country == "AU" else None
    city, postcode = external_territories()[island] if island else (None, None)
    return BuyerEvidenceService(db).record_address(organization_id, actor_id, customer.id, role=AddressRole.BILLING, country_code=country,
                                                   subdivision_code=island, postal_code=postcode, city=city)


def _current_country(db: Session, organization_id: int, customer_id: int) -> Optional[str]:
    from app.modules.tax.enums import AddressRole
    from app.modules.tax.models import CustomerTaxAddress as A

    return db.query(A.country_code).filter(A.organization_id == organization_id, A.customer_id == customer_id, A.role == AddressRole.BILLING,
                                           A.superseded_at.is_(None)).scalar()


def use_old_country(db: Session, organization_id: int, actor_id: int, customer_ids: List[int]) -> dict:
    """Item 274: for customers imported before, the country of the old address becomes the tax address's country. The person saw
    the list and confirmed it. A customer whose tax address already has a country is left alone."""
    from app.modules.auth.country_currency import resolve_country_code
    from app.modules.billing.models import BillingCustomer as C
    from app.modules.tax.geo_reference import country_name

    rows = {c.id: c for c in db.query(C).filter(C.organization_id == organization_id, C.deleted_at.is_(None), C.id.in_(customer_ids))}
    out = []
    for cid in dict.fromkeys(customer_ids):
        customer = rows.get(cid)
        country = resolve_country_code(customer.billing_country) if customer is not None and customer.billing_country else None
        if customer is None:
            out.append({"customer_id": cid, "result": "error", "message": "This customer was not found."})
        elif not country:
            out.append({"customer_id": cid, "result": "error", "message": "The old address has no country. Add it on the customer."})
        elif _current_country(db, organization_id, cid):
            out.append({"customer_id": cid, "result": "skipped", "message": "This customer already has a confirmed country."})
        else:
            row = record_country(db, organization_id, actor_id, customer, country)
            notes = [territory_note(row.subdivision_code)] if row.subdivision_code else []
            out.append({"customer_id": cid, "result": "created", "country": country_name(country), "warnings": notes})
    return {"items": out}


def record_address(db: Session, organization_id: int, actor_id: int, customer, parts: Optional[dict], shipping_territory: Optional[str] = None,
                   country_given: bool = True) -> None:
    """The tax address of an imported customer, recorded like a person's own entry on the customer page: all its fields, or only
    the country when the file has no separate fields (item 274; an address somebody confirmed before in that country stays). A
    delivery address in an external territory is recorded too: the tax rules hold the invoice because of it."""
    from app.modules.tax import country_setup

    if shipping_territory:
        from app.modules.tax.buyer_evidence_service import BuyerEvidenceService
        from app.modules.tax.enums import AddressRole
        from app.modules.tax.geo_reference import external_territories

        BuyerEvidenceService(db).record_address(organization_id, actor_id, customer.id, role=AddressRole.SHIPPING, country_code="AU",
                                                subdivision_code=shipping_territory, city=external_territories()[shipping_territory][0])

    if parts is None:
        from app.modules.auth.country_currency import resolve_country_code

        country = resolve_country_code(customer.billing_country) if country_given and customer.billing_country else None
        if country and _current_country(db, organization_id, customer.id) != country:
            record_country(db, organization_id, actor_id, customer, country)
        return
    result = country_setup.bulk_confirm_addresses(db, organization_id, actor_id, [{**parts, "customer_id": customer.id, "country_code": customer.billing_country}])
    problem = next((r["message"] for r in result["items"] if r["result"] == "error"), None)
    if problem:
        raise ValueError(f"The customer was saved, but not the tax address: {problem}")


def company_codes(db: Session, organization_id: int) -> dict:
    from app.modules.tax.models import SellerLegalEntity as E

    return {e.entity_code.upper(): e.id for e in db.query(E).filter(E.organization_id == organization_id, E.is_active.is_(True))}


def check_company(value, codes: dict) -> tuple:
    """(the id of the organization's own active company, None) or (None, what is wrong)."""
    text = str(value or "").strip()
    if not text:
        return None, None
    if text.upper() in codes:
        return codes[text.upper()], None
    return None, f"Billed by: no active company has the short code '{text}'. Use one of: {', '.join(sorted(codes))}."


# ── products ─────────────────────────────────────────────────────────────

def published(db: Session) -> dict:
    from app.modules.tax import country_setup

    return {c["code"].upper(): c for c in country_setup.published_tax_codes(db)}


def check_tax_code(value, codes: dict) -> tuple:
    """(the published code, None) or (None, what is wrong)."""
    text = str(value or "").strip()
    if not text:
        return None, None
    found = codes.get(text.upper())
    if found:
        return found["code"], None
    return None, f"Unknown tax code '{text}'. " + (f"Use one of: {', '.join(sorted(codes))}." if codes else "No tax codes are published yet.")


def send_tax_codes(db: Session, organization_id: int, actor_id: int, chosen: list) -> int:
    """`chosen` = [(product id, tax code)]. Goes to the Finance Approver as one request per 200 products."""
    from app.modules.tax import product_tax_codes

    codes, sent = published(db), 0
    items = [{"product_id": pid, "tax_code_id": codes[code.upper()]["tax_code_id"]} for pid, code in chosen if code.upper() in codes]
    for at in range(0, len(items), 200):
        sent += product_tax_codes.propose(db, organization_id, actor_id, items[at:at + 200], reason="Imported with the product list")["sent"]
    return sent
