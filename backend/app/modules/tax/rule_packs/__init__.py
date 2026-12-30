"""
app/modules/tax/rule_packs
--------------------------
Native rule packs (ZB-TAX-ARCH-001 Phase 3b). Per §14, native packs cover the
UK and Australia simple cases only; the US and Canada are specialist-provider
markets (Phase 4) and have no native pack, Ontario included.

The rounding declarations are proposals for the tax lead to confirm at
sign-off (TAX_PHASE3B.md checklist); a pack cannot be used before its
registry row is published.

Each pack lives in its own module (Phase 8 PR 1): a pack's code hash covers
the modules that define it, so this file only registers them. A new version
of a pack goes in a new module next to the old one (Phase 8 PR 2: packs are
effective-dated, so every ACTIVE version must stay in the running code).
"""
from app.modules.tax.engines import register_rule_pack
from app.modules.tax.rule_packs.au_gst import AuGstDomesticServices
from app.modules.tax.rule_packs.eu_vat import EuB2bReverseCharge, EuOssB2cDigitalServices
from app.modules.tax.rule_packs.au_gst_v2 import AuGstDomesticServicesV2
from app.modules.tax.rule_packs.au_gst_v3 import AuGstDomesticServicesV3
from app.modules.tax.rule_packs.gb_vat import UkVatDomesticServices
from app.modules.tax.rule_packs.gb_vat_v2 import UkVatDomesticServicesV2
from app.modules.tax.rule_packs.gb_vat_v3 import UkVatDomesticServicesV3
from app.modules.tax.rule_packs.in_gst import IndiaGstDomesticServices
from app.modules.tax.rule_packs.in_gst_v2 import IndiaGstDomesticServicesV2

NATIVE_PACKS = (UkVatDomesticServices, AuGstDomesticServices, IndiaGstDomesticServices, EuOssB2cDigitalServices,
                EuB2bReverseCharge)

for _pack in NATIVE_PACKS:
    register_rule_pack(_pack)

# P2-4: version 2 packs (treatment categories), registered by exact version only; the catalogue default for
# these codes stays version 1 until the Tax Lead approves the treatments and a reviewed change promotes them.
for _pack in (UkVatDomesticServicesV2, AuGstDomesticServicesV2):
    register_rule_pack(_pack, catalogue_default=False)

# UK Part B, B5/B6: version 3 (digital services within the UK, Northern Ireland services, Channel Islands/Gibraltar held),
# registered by exact version only. Not the catalogue default. The UK pilot uses it (team decision,
# 28 Dec 2026), so retention.json lists it; it still decides nothing until the in-app two-person approval publishes it.
register_rule_pack(UkVatDomesticServicesV3, catalogue_default=False)

# Australia pilot (28 Dec 2026): version 3 (digital services within Australia, external territories held), registered the
# same way. It decides nothing until the in-app two-person approval publishes it.
register_rule_pack(AuGstDomesticServicesV3, catalogue_default=False)

# India B5 (29 Dec 2026): version 2 (digital services, source references, one place for the place-of-supply choice), DRAFT.
# Registered the same way. Not in retention.json, so it cannot be published until a reviewed change adds it there.
register_rule_pack(IndiaGstDomesticServicesV2, catalogue_default=False)
