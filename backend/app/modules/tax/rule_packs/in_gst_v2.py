"""
app/modules/tax/rule_packs/in_gst_v2.py
---------------------------------------
India GST on domestic services, version 2 (India B5, 29 Dec 2026). DRAFT for the Tax Lead. Everything version 1 decides,
decided the same way, plus digital services (such as SaaS) sold within India, the sources it rests on, and the place of
supply of a buyer with a GSTIN. Version 1 stays in code and is not changed.

Levy (page numbers are PDF pages of the files named in SOURCE_REFERENCES):
  CGST Act s 9(1), IN-01a p.19: "there shall be levied a tax called the central goods and services tax on all intra-State
  supplies of goods or services or both". IGST Act s 5(1), IN-01g p.7: "... the integrated goods and services tax on all
  inter-State supplies of goods or services or both".
Which one: IGST Act s 7(3), IN-01g p.8 (different States, different Union territories, or a State and a Union territory:
  inter-State) and s 8(2), IN-01g p.8 (same State or same Union territory: intra-State).
State or Union territory: CGST Act s 2(103), IN-01a p.13: "'State' includes a Union territory with Legislature"; s 2(114),
  IN-01a p.14, lists the Union territories: Andaman and Nicobar Islands, Lakshadweep, Dadra and Nagar Haveli and Daman and
  Diu, Ladakh, Chandigarh, Other territory. Those pay UTGST instead of SGST.

Rates: never in code. They are read from the published STANDARD rows of IN-CGST, IN-SGST, IN-UTGST and IN-IGST. The SGST rate
is NOT FOUND in the originals held (each State sets it), so a supply within a State is held until that row is published. The
rows start on 22 September 2025, the date of the newest amendment held that touches serial 21(ii) (15/2025, p.1 and p.5), so an
earlier tax date is held too (Tax Lead, decision 6).

Which services: only Heading 9983 at serial 21(ii), "Other professional, technical and business services other than (i) above and
serial number 38 below" (IN-04-amend-2 p.5). Held, because no current rate is confirmed for them (Tax Lead, 30 Dec 2026):
  - Heading 9984 (serial 22: telecommunication, broadcasting, online content), until the current text of all three notifications
    is captured; and every other heading, for the same reason;
  - 998363, sale of advertising space in print media (IN-29 p.10), which is serial 21(i) at another rate (IN-04 p.9).
Serial 38 (renewable energy plants) can't be told from the service code: the setup page keeps such companies out of the pilot.

Rounding: PER_LINE, HALF_UP, to 2 decimals. FORM GST INV-01 asks for "Amount of IGST payable per item (rounded off to 2
decimals)" (IN-15 p.14). CGST Act s 170 (IN-01a p.119), "rounded off to the nearest rupee", is about amounts payable, not
invoice lines (Tax Lead, decision 2).

Place of supply: IGST Act s 12(2), IN-01g p.10: "The place of supply of services, except the services
specified in sub-sections (3) to (14),- (a) made to a registered person shall be the location of such person; (b) made to any
person other than a registered person shall be,- (i) the location of the recipient where the address on record exists; and
(ii) the location of the supplier of services in other cases."
A buyer with a GSTIN: the State of that GSTIN, only when it is verified, otherwise the line is held. When the supply address is
in another State the GSTIN's State is used and the invoice carries a review flag (Tax Lead, decision 1). Any other buyer: the
recorded supply address (service location, else billing). The special cases of s 12(3) to (14) (immovable property, events,
training, transport, telecommunication and others) are not covered.

The Tax Lead's decisions (DECISIONS.md, DEC-2026-12-29-IN-B5) are DRAFT until an Indian chartered accountant confirms them.
"""
from dataclasses import replace

from app.modules.tax.engines import EngineRequest, LineResult
from app.modules.tax.enums import SupplyCategory, TransactionClass
from app.modules.tax.india_gst import STATES, state_code
from app.modules.tax.rule_packs.in_gst import IndiaGstDomesticServices

#: (source register reference, revision held, PDF page, what this pack takes from it)
SOURCE_REFERENCES = (
    ("IN-01a", "CGST Act 2017, CBIC text to 28 September 2022", "13, 14, 19, 119", "s 2(103), s 2(114), s 9(1), s 170"),
    ("IN-01g", "IGST Act 2017, CBIC text to 27 March 2020", "7, 8, 10", "s 5(1), s 7(3), s 8(2), s 12(2)"),
    ("IN-04", "Notification 11/2017-Central Tax (Rate), 28 June 2017", "9", "CGST rate, serial 21(ii)"),
    ("IN-09", "Notification 8/2017-Integrated Tax (Rate), 28 June 2017", "9", "IGST rate, serial 21(ii)"),
    ("IN-10", "Notification 11/2017-Union Territory Tax (Rate), 28 June 2017", "9",
     "UTGST rate, serial 21(ii)"),
    ("IN-11", "Notification 78/2020-Central Tax, 15 October 2020", "1", "digits of the service code"),
    ("IN-15", "Notification 60/2020-Central Tax, FORM GST INV-01", "14", "tax amounts to 2 decimals"),
    ("IN-21", "CGST Rules 2017, CBIC text to 26 December 2022", "43", "rule 46, contents of a tax invoice"),
)


class IndiaGstDomesticServicesV2(IndiaGstDomesticServices):
    version = "2"
    source_refs = tuple(ref for ref, *_ in SOURCE_REFERENCES)
    summary = ("India GST on standard-rated services and digital services supplied by an Indian seller entity to a place of "
               "supply in India, priced in INR: CGST + SGST/UTGST within a State or Union territory, IGST between them. Needs "
               "a SAC on the line. Exports, SEZ, OIDAR, goods and other currencies are held.")
    supply_categories = frozenset({SupplyCategory.SERVICES, SupplyCategory.DIGITAL})
    transaction_classes = frozenset({TransactionClass.B2B_SERVICES, TransactionClass.B2C_SERVICES,
                                     TransactionClass.B2B_DIGITAL, TransactionClass.B2C_DIGITAL})

    CONFIRMED_HEADING = "9983"
    PRINT_MEDIA_ADVERTISING = "998363"

    @classmethod
    def coverage(cls) -> dict:
        data = super().coverage()
        data["service_codes"] = f"Heading {cls.CONFIRMED_HEADING} only, except {cls.PRINT_MEDIA_ADVERTISING}"
        data["registered_buyer_place_of_supply"] = "State of the buyer's verified GSTIN"
        return data

    @staticmethod
    def _registered_state(buyer: dict) -> tuple:
        """(state code, problem). (None, None) = no GSTIN on record, so the supply address decides."""
        registrations = buyer.get("gst_registrations") or []
        if not registrations:
            return None, None
        if len({r["state_code"] for r in registrations if r.get("state_code")}) > 1:
            return None, "the buyer has GSTINs in more than one State, and nothing says which one receives the supply"
        state = next((r["state_code"] for r in registrations if r.get("verified") and r.get("state_code")), None)
        if state is None:
            return None, ("the buyer's GSTIN is not verified. Check it on the official GST portal and record the result in Tax "
                          "governance > Customer tax evidence")
        return state, None

    def _unconfirmed_rate(self, request: EngineRequest):
        """Why no current rate is confirmed for this service code, or None. A missing or malformed code is refused later."""
        entry = next((l for l in (request.facts or {}).get("lines") or [] if l.get("line_id") == request.line.line_id), {}) or {}
        sac = str(entry.get("hsn_sac") or "").strip()
        if not (sac.isdigit() and len(sac) in (4, 6) and sac.startswith("99")):
            return None
        if sac[:4] != self.CONFIRMED_HEADING:
            return f"no current rate is confirmed for service code {sac} (Heading {sac[:4]}); only Heading {self.CONFIRMED_HEADING} is"
        if sac == self.PRINT_MEDIA_ADVERTISING:
            return f"service code {sac}, advertising space in print media, has another rate, which is not approved"
        return None

    def determine(self, request: EngineRequest) -> LineResult:
        # Refusals are decided on the facts as recorded, before any State is replaced.
        if self._unapproved_supply(request) or self._outside(request):
            return super().determine(request)
        unconfirmed = self._unconfirmed_rate(request)
        if unconfirmed:
            return LineResult.not_determined("SERVICE_RATE_NOT_CONFIRMED", f"{self.code}: {unconfirmed}.")
        buyer = (request.facts or {}).get("buyer") or {}
        address = state_code(((buyer.get("place_of_supply") or {}).get("address") or {}).get("subdivision_code"))
        state, problem = self._registered_state(buyer)
        if problem:
            return LineResult.not_determined("BUYER_GSTIN_UNRESOLVED", f"{self.code}: {problem}.")
        if state:
            place = {"role": "GST_REGISTRATION", "address": {"country_code": self.country, "subdivision_code": state}}
            request = replace(request, facts={**request.facts, "buyer": {**buyer, "place_of_supply": place}})
        result = super().determine(request)
        if result.components:
            result.place_of_supply_state = state or address
            if state and address and state != address:
                result.review_note = (
                    f"Check the place of supply: the customer's GSTIN is registered in {STATES[state][1]}, but the supply address is "
                    f"in {STATES[address][1]}. GST was worked out for {STATES[state][1]}, the State of the GSTIN.")
        return result
