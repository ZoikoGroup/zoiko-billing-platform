"""
app/modules/tax/rule_packs/in_gst_v2.py
---------------------------------------
India GST on domestic services, version 2 (India B5, 29 Dec 2026). DRAFT for the Tax Lead. Everything version 1 decides,
decided the same way, plus digital services (such as SaaS) sold within India, the sources it rests on, and one clearly
named place for the open question on place of supply. Version 1 stays in code and is not changed.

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
is NOT FOUND in the originals held (each State sets it), so a supply within a State is held until that row is published.

Rounding: PER_LINE, HALF_UP, to 2 decimals, as version 1: a proposal. FORM GST INV-01 asks for "Amount of IGST payable per
item (rounded off to 2 decimals)" (IN-15 p.14). CGST Act s 170 (IN-01a p.119) says the tax "shall be rounded off to the nearest
rupee". Whether s 170 reaches the invoice is for the Tax Lead (DECISIONS.md, DEC-2026-12-29-IN-B5).

Place of supply (OPEN, Tax Lead): IGST Act s 12(2), IN-01g p.10: "The place of supply of services, except the services
specified in sub-sections (3) to (14),- (a) made to a registered person shall be the location of such person; (b) made to any
person other than a registered person shall be,- (i) the location of the recipient where the address on record exists; and
(ii) the location of the supplier of services in other cases."
  SUPPLY_ADDRESS       the recorded supply address (service location, else billing), for every buyer. Version 1's behaviour.
  REGISTERED_LOCATION  a buyer with a GSTIN: the State of that registration; any other buyer: the supply address.
The choice is REGISTERED_BUYER_PLACE_OF_SUPPLY below and nothing else. The special cases of s 12(3) to (14) (immovable
property, events, training, transport, telecommunication and others) are not covered by either reading.
"""
from dataclasses import replace

from app.modules.tax.engines import EngineRequest, LineResult
from app.modules.tax.enums import SupplyCategory, TransactionClass
from app.modules.tax.india_gst import state_code
from app.modules.tax.rule_packs.in_gst import IndiaGstDomesticServices

SUPPLY_ADDRESS, REGISTERED_LOCATION = "SUPPLY_ADDRESS", "REGISTERED_LOCATION"

#: (source register reference, revision held, PDF page, what this pack takes from it)
SOURCE_REFERENCES = (
    ("IN-01a", "CGST Act 2017, CBIC text to 28 September 2022", "13, 14, 19, 119", "s 2(103), s 2(114), s 9(1), s 170"),
    ("IN-01g", "IGST Act 2017, CBIC text to 27 March 2020", "7, 8, 10", "s 5(1), s 7(3), s 8(2), s 12(2)"),
    ("IN-04", "Notification 11/2017-Central Tax (Rate), 28 June 2017", "9, 14", "CGST rate, serials 21(ii) and 22; start date"),
    ("IN-09", "Notification 8/2017-Integrated Tax (Rate), 28 June 2017", "9, 14", "IGST rate, serials 21(ii) and 22; start date"),
    ("IN-10", "Notification 11/2017-Union Territory Tax (Rate), 28 June 2017", "9, 14",
     "UTGST rate, serials 21(ii) and 22; start date"),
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

    #: THE place-of-supply choice for a buyer with a GSTIN. Open question for the Tax Lead; the default is today's behaviour.
    REGISTERED_BUYER_PLACE_OF_SUPPLY = SUPPLY_ADDRESS

    @classmethod
    def coverage(cls) -> dict:
        data = super().coverage()
        data["registered_buyer_place_of_supply"] = cls.REGISTERED_BUYER_PLACE_OF_SUPPLY
        return data

    def _registered_state(self, buyer: dict) -> tuple:
        """(state code, problem). (None, None) = no GSTIN on record, so the supply address decides."""
        registrations = [r for r in buyer.get("gst_registrations") or [] if r.get("state_code")]
        states = {r["state_code"] for r in registrations}
        if not states:
            return None, None
        if len(states) > 1:
            return None, "the buyer has GSTINs in more than one State, and nothing says which one receives the supply"
        state = states.pop()
        address = ((buyer.get("place_of_supply") or {}).get("address") or {}).get("subdivision_code")
        if state != state_code(address) and not any(r.get("verified") for r in registrations):
            return None, "the buyer's GSTIN is in another State than the supply address, and the GSTIN is not verified"
        return state, None

    def determine(self, request: EngineRequest) -> LineResult:
        # Refusals are decided on the facts as recorded, before any State is replaced.
        if (self.REGISTERED_BUYER_PLACE_OF_SUPPLY == REGISTERED_LOCATION and not self._unapproved_supply(request)
                and not self._outside(request)):
            buyer = (request.facts or {}).get("buyer") or {}
            state, problem = self._registered_state(buyer)
            if problem:
                return LineResult.not_determined("REGISTERED_LOCATION_UNRESOLVED", f"{self.code}: {problem}.")
            if state:
                place = {"role": "GST_REGISTRATION", "address": {"country_code": self.country, "subdivision_code": state}}
                request = replace(request, facts={**request.facts, "buyer": {**buyer, "place_of_supply": place}})
        return super().determine(request)
