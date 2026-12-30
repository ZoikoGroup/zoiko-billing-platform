"""
app/modules/tax/engines.py
--------------------------
Determination engines (ZB-TAX-ARCH-001 Phase 3a, §08.1 step 4-5, §09.2-9.3).

An engine decides, per line, the legal outcome and which tax components
apply at which rates. It does NOT do money arithmetic: the determination
service applies rates to taxable bases with one shared, audited money path
(discount allocation, inclusive extraction, rounding), so every engine
reconciles the same way.

Engine kinds:
  * TenantConfigEngine — the tenant's own approved rate (TENANT_CONFIG_APPROVED),
    always labelled "tenant-configured, not verified by Zoiko".
  * RulePackEngine     — a native rule pack: code registered in RULE_PACKS AND an
    ACTIVE tax_rule_pack_versions row. Phase 3b registers the UK and Australia
    packs (app.modules.tax.rule_packs); they stay unusable until published.
    Test-only packs live under tests/ and are injected through the resolver —
    never registered here.
  * ProviderEngine     — wraps a ProviderAdapter (PROVIDER_APPROVED). PROVIDERS is
    empty in Phase 3a; tests inject a fake adapter.

Every engine declares the context facts it requires (required_facts):
only issues on those facts block a quote; the rest are warnings.
"""
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import Callable, Optional

from app.modules.tax.enums import (
    EngineKind,
    RemoteCommitState,
    RoundingMode,
    RoundingRule,
    SupplyCategory,
    TaxOperatingMode,
    TaxOutcome,
    TransactionClass,
)
from app.modules.tax.tenant_tax_service import TENANT_CONFIG_LABEL

#: Context facts every governed quote needs to route a line to an engine at all.
ROUTING_FACTS = frozenset({
    "TAX_DATE_MISSING", "CURRENCY_MISSING", "SELLER_ENTITY_MISSING", "SELLER_ENTITY_INACTIVE", "NO_LINES",
    "LINE_PRODUCT_MISSING", "PRODUCT_CLASSIFICATION_MISSING", "CUSTOMER_MISSING", "BUYER_COUNTRY_MISSING",
    "JURISDICTION_NOT_IN_REGISTRY", "PRICING_MODE_MIXED",
    # Phase 4c: raised only for resolved-address countries (US).
    "BUYER_STREET_ADDRESS_MISSING", "ADDRESS_NOT_RESOLVED", "ADDRESS_AMBIGUOUS", "ADDRESS_RESOLUTION_STALE",
    # Goods are supplied where they are shipped: no ship-to, no jurisdiction.
    "SHIPPING_ADDRESS_MISSING",
})

#: Countries whose tax is sub-national: the buyer's state or province is a
#: required fact there (a postal code alone never resolves the jurisdiction).
SUBNATIONAL_COUNTRIES = frozenset({"CA", "US"})

#: Context codes about activations: the determination service re-resolves
#: activations per line itself, so these are reported as warnings only.
ACTIVATION_FACTS = frozenset({"NO_ACTIVATION", "NO_EFFECTIVE_ACTIVATION", "ACTIVATION_NOT_EFFECTIVE"})


@dataclass(frozen=True)
class LineInput:
    line_id: int
    line_number: int
    product_id: Optional[int]
    tax_code: Optional[str]
    supply_category: Optional[SupplyCategory]
    registry_product_scope: Optional[str]
    transaction_class: Optional[TransactionClass]
    is_tax_inclusive: bool


@dataclass
class ComponentResult:
    component_code: str
    rate_percent: Decimal
    rate_source: str                       # REGISTRY | TENANT_CONFIG | PROVIDER
    label: Optional[str] = None
    jurisdiction_id: Optional[int] = None
    tax_type_id: Optional[int] = None
    rate_version_id: Optional[int] = None
    activation_id: Optional[int] = None
    reporting_code: Optional[str] = None
    is_reverse_charge: bool = False
    #: The provider's own amount for this component (provider engines only),
    #: checked against its line total (REVIEW_REQUIRED on mismatch).
    provider_tax_amount: Optional[Decimal] = None


@dataclass
class LineResult:
    outcome: TaxOutcome
    explanation_code: str
    components: list = field(default_factory=list)
    legal_reason: Optional[str] = None
    # What a provider reports back, compared with our context (Phase 4a-1):
    provider_tax_date: Optional[date] = None
    provider_currency: Optional[str] = None
    provider_line_tax: Optional[Decimal] = None
    reason_code: Optional[str] = None          # canonical REASON_CODES key for untaxed lines
    applied_jurisdiction_ids: Optional[list] = None
    #: India only: the GST State the tax was worked out for, and a note for the person who issues the invoice.
    place_of_supply_state: Optional[str] = None
    review_note: Optional[str] = None

    @classmethod
    def not_determined(cls, code: str, reason: str) -> "LineResult":
        return cls(outcome=TaxOutcome.NOT_DETERMINED, explanation_code=code, legal_reason=reason)


@dataclass
class EngineRequest:
    """What an engine may look at for one line. Facts come from the Phase 2
    context builder; activations are the ones in effect for this line."""
    db: object
    tax_date: date
    currency: str
    facts: dict
    line: LineInput
    activations: list
    business_buyer: Optional[bool]          # True / False (consumer treatment) / None (unresolved)
    # Phase 7 PR 2: the regression runner lays a candidate (staged) rate over
    # the published ones through this; None = the published registry.
    rate_lookup: Optional[object] = None


class TaxEngine(ABC):
    kind: EngineKind
    name: str
    version: str
    rounding_rule: RoundingRule = RoundingRule.PER_LINE
    #: Must be declared (F4): an engine without a rounding mode cannot quote.
    rounding_mode: Optional[RoundingMode] = None
    required_facts: frozenset = ROUTING_FACTS
    #: Whether the engine's legal rules treat a buyer without business
    #: evidence as a consumer (charging tax). Engines that don't declare it
    #: refuse lines whose buyer status is unresolved (T08: never 0% by default).
    unresolved_buyer_as_consumer: bool = False
    is_remote: bool = False

    @property
    def identity(self) -> tuple:
        return (self.kind, self.name, self.version, self.rounding_rule, self.rounding_mode)

    @abstractmethod
    def determine(self, request: EngineRequest) -> LineResult:
        ...


# ── Tenant-configured rates ─────────────────────────────────────────────

#: The tenant-config engine's declared rounding mode: the same as the org's
#: own billing arithmetic (legacy money rounding), so governed and legacy figures for a
#: tenant-configured rate agree. A declaration, recorded on every quote.
TENANT_CONFIG_ROUNDING_MODE = RoundingMode.HALF_UP


class TenantConfigEngine(TaxEngine):
    kind = EngineKind.TENANT_CONFIG
    name = "tenant-config"
    version = "1"

    def __init__(self, rounding_rule: RoundingRule = RoundingRule.PER_LINE,
                 rounding_mode: RoundingMode = TENANT_CONFIG_ROUNDING_MODE):
        self.rounding_rule = rounding_rule
        self.rounding_mode = rounding_mode

    def determine(self, request: EngineRequest) -> LineResult:
        components = []
        for activation in request.activations:
            rate = activation.tenant_rate_percent
            if rate is None or Decimal(rate) <= 0:
                return LineResult.not_determined(
                    "TENANT_RATE_NOT_POSITIVE",
                    "A tenant-configured rate must be positive; zero-rating or exemption needs a rule pack "
                    "or provider with a recorded legal reason.",
                )
            components.append(ComponentResult(
                component_code=f"TENANT-CONFIG:{activation.id}", rate_percent=Decimal(rate),
                rate_source="TENANT_CONFIG", label=TENANT_CONFIG_LABEL, jurisdiction_id=activation.jurisdiction_id,
                tax_type_id=activation.tax_type_id, activation_id=activation.id,
            ))
        if not components:
            return LineResult.not_determined("NO_EFFECTIVE_ACTIVATION", "No tenant-configured activation applies.")
        citation = "; ".join(sorted({a.tenant_source_citation for a in request.activations if a.tenant_source_citation}))
        return LineResult(outcome=TaxOutcome.STANDARD, explanation_code="TENANT_CONFIGURED_RATE",
                          components=components, legal_reason=f"{TENANT_CONFIG_LABEL}: {citation}")


# ── Native rule packs ───────────────────────────────────────────────────

class RulePack(ABC):
    """Code for one native rule pack version. Registering it in RULE_PACKS is
    necessary but not sufficient: the matching tax_rule_pack_versions row must
    be ACTIVE (maker-checker approved, golden tests signed off)."""
    code: str
    version: str
    rounding_rule: RoundingRule = RoundingRule.PER_LINE
    #: Required declaration (F4); a pack that leaves it None cannot quote.
    rounding_mode: Optional[RoundingMode] = None
    required_facts: frozenset = ROUTING_FACTS
    unresolved_buyer_as_consumer: bool = False

    @abstractmethod
    def determine(self, request: EngineRequest) -> LineResult:
        ...


class RulePackEngine(TaxEngine):
    kind = EngineKind.NATIVE_RULE_PACK

    def __init__(self, pack: RulePack):
        self.pack = pack
        self.name = pack.code
        self.version = pack.version
        # Phase 8 PR 1: the approved registry row and code hash, recorded on
        # every quote (None for test-only packs injected by tests).
        self.rule_pack_version_id = getattr(pack, "registry_version_id", None)
        self.rule_pack_code_hash = getattr(pack, "registry_code_hash", None)
        self.rounding_rule = pack.rounding_rule
        self.rounding_mode = pack.rounding_mode
        self.required_facts = pack.required_facts
        self.unresolved_buyer_as_consumer = pack.unresolved_buyer_as_consumer

    def determine(self, request: EngineRequest) -> LineResult:
        # India SAC digits by turnover band (flag india_sac_digits_by_turnover, default OFF): a request-scoped policy read by
        # india_gst.check_hsn_sac. None (the normal case) leaves every result exactly as before.
        facts = request.facts or {}
        if (facts.get("seller_entity") or {}).get("country_code") != "IN":
            return self.pack.determine(request)
        from app.modules.tax import india_gst

        with india_gst.sac_policy(india_gst.sac_policy_for(request.db, facts, request.line)):
            return self.pack.determine(request)


#: code -> the newest RulePack class of that code (the catalogue a reviewer
#: registers from), filled by app.modules.tax.rule_packs (native packs only;
#: see registered_rule_packs()).
RULE_PACKS: dict = {}
#: (code, version) -> RulePack class: every version shipped in code (Phase 8
#: PR 2). Effective-dated packs keep each live version side by side.
RULE_PACK_VERSIONS: dict = {}


def _version_key(version) -> tuple:
    return tuple((0, int(p)) if p.isdigit() else (1, p) for p in str(version).split("."))


def register_rule_pack(cls, catalogue_default: bool = True) -> None:
    """catalogue_default=False (P2-4): registrable by its exact version, but the catalogue default for the
    code stays the version already there until a reviewed change promotes it."""
    RULE_PACK_VERSIONS[(cls.code, cls.version)] = cls
    newest = RULE_PACKS.get(cls.code)
    if not catalogue_default and newest is not None:
        return
    if newest is None or _version_key(cls.version) >= _version_key(newest.version):
        RULE_PACKS[cls.code] = cls


def registered_rule_packs() -> dict:
    """RULE_PACKS with the native packs loaded."""
    import app.modules.tax.rule_packs  # noqa: F401  (registers the packs)

    return RULE_PACKS


def rule_pack_class(code: str, version: str):
    """The class of that exact pack version in the running code, or None."""
    packs = registered_rule_packs()
    cls = RULE_PACK_VERSIONS.get((code, version))
    if cls is None:
        newest = packs.get(code)
        cls = newest if newest is not None and getattr(newest, "version", None) == version else None
    return cls


def pack_in_range(row, tax_date) -> bool:
    """Whether a rule-pack version's [valid_from, valid_to) contains the tax
    date. Without a tax date, only the open-ended (current) version."""
    if tax_date is None:
        return row.valid_to is None
    return (row.valid_from is None or row.valid_from <= tax_date) and (row.valid_to is None or tax_date < row.valid_to)


# ── Providers (contract in provider_contract.py) ────────────────────────

from app.modules.tax.provider_contract import (  # noqa: E402  (re-exported)
    ProviderAdapter,
    ProviderError,
    ProviderRateLimited,
    ProviderTimeout,
)


class ProviderEngine(TaxEngine):
    kind = EngineKind.PROVIDER
    is_remote = True

    def __init__(self, adapter: ProviderAdapter):
        self.adapter = adapter
        self.name = adapter.name
        self.version = adapter.version
        self.rounding_rule = adapter.rounding_rule
        self.rounding_mode = adapter.rounding_mode
        # Routing facts are always required, whatever the adapter declares.
        self.required_facts = frozenset(adapter.required_facts or ()) | ROUTING_FACTS
        self.unresolved_buyer_as_consumer = adapter.unresolved_buyer_as_consumer

    def determine(self, request: EngineRequest) -> LineResult:
        return self.adapter.determine(request)


#: name -> ProviderAdapter instance. Empty in Phase 3a (no provider contract yet).
PROVIDERS: dict = {}


# ── Resolution ──────────────────────────────────────────────────────────

class EngineResolver:
    """Maps an effective activation to its engine. The lookups are
    injectable so tests can supply a test-only pack or fake provider without
    registering either in the application."""

    def __init__(self, db, *, rule_pack_lookup: Optional[Callable] = None,
                 provider_lookup: Optional[Callable] = None,
                 tenant_rounding: RoundingRule = RoundingRule.PER_LINE):
        self.db = db
        self.rule_pack_lookup = rule_pack_lookup or self._registered_rule_pack
        self.provider_lookup = provider_lookup or self._connection_adapter
        self.tenant_rounding = tenant_rounding

    def _registered_rule_pack(self, activation, tax_date=None) -> Optional[RulePack]:
        from app.modules.tax.enums import PlatformVersionStatus
        from app.modules.tax.policy_models import TaxRulePackVersion

        from app.modules.tax.policy_models import code_version_of
        from app.modules.tax.policy_service import source_dependency_status
        from app.modules.tax.rule_pack_integrity import (
            CODE_MISSING, MATCH, RulePackIntegrityError, RulePackRolledBack, integrity_of,
        )

        jurisdiction = activation.jurisdiction.code if activation.jurisdiction else None
        tax_type = activation.tax_type.code if activation.tax_type else None

        def covers(row) -> bool:
            return any(m.get("jurisdiction_code") == jurisdiction and m.get("tax_type") == tax_type
                       for m in row.markets or [])

        # Phase 8 PR 3: a tax date in a rolled-back version's range fails
        # closed (RULE_PACK_ROLLED_BACK); it never falls back to another version.
        if tax_date is not None:
            for row in self.db.query(TaxRulePackVersion).filter(
                    TaxRulePackVersion.status == PlatformVersionStatus.ROLLED_BACK):
                if covers(row) and pack_in_range(row, tax_date):
                    raise RulePackRolledBack(row.code, row.version)
        failure = None
        for row in self.db.query(TaxRulePackVersion).filter(TaxRulePackVersion.status == PlatformVersionStatus.ACTIVE):
            if not any(m.get("jurisdiction_code") == jurisdiction and m.get("tax_type") == tax_type
                       for m in row.markets or []):
                continue
            # Phase 8 PR 2: the version in force is the one whose date range
            # contains the quote's tax date (effective-dated, like rates).
            if not pack_in_range(row, tax_date):
                continue
            # Phase 8 PR 1: the running code must be the approved code. A
            # missing pack, another version, or a different hash fails closed.
            state = integrity_of(row)
            pack_cls = rule_pack_class(row.code, code_version_of(row))
            if state["integrity"] != MATCH or pack_cls is None:
                failure = failure or RulePackIntegrityError(row.code, row.version,
                                                            state["integrity"] if pack_cls else CODE_MISSING)
                continue
            # P2-3: several packs may cover one market for different transaction classes (EU OSS vs reverse
            # charge): a pack that declares route_by_class is chosen only for its own classes.
            if getattr(pack_cls, "route_by_class", False) and                     getattr(activation, "transaction_class", None) not in pack_cls.transaction_classes:
                continue
            # The published declaration must still match the code (no drift).
            declared_mode = pack_cls.rounding_mode.name if pack_cls.rounding_mode else None
            if (row.rounding_rule, row.rounding_mode) != (pack_cls.rounding_rule.name, declared_mode):
                continue
            # T16: a source whose usage rights were revoked (or that lost its
            # approval) freezes the pack at use time; no fallback.
            if not all(source_dependency_status(self.db, ref)["approved"] for ref in getattr(pack_cls, "source_refs", ())):
                continue
            pack = pack_cls()
            pack.registry_version_id, pack.registry_code_hash = row.id, row.code_hash
            return pack
        if failure is not None:
            raise failure
        return None

    def _connection_adapter(self, activation):
        """The adapter of the activation's approved, usable provider
        connection (Phase 4a-2), or None: fail closed."""
        from app.modules.tax.connection_service import ProviderConnectionService

        return ProviderConnectionService(self.db).adapter_for_id(getattr(activation, "provider_connection_id", None))

    def _connection_problem(self, activation) -> Optional[str]:
        from app.modules.tax.connection_service import ProviderConnectionService
        from app.modules.tax.provider_models import TaxProviderConnection

        connection_id = getattr(activation, "provider_connection_id", None)
        connection = self.db.get(TaxProviderConnection, connection_id) if connection_id else None
        return ProviderConnectionService(self.db).usable_problem(connection)

    def engine_for(self, activation, tax_date=None) -> tuple:
        """(engine or None, reason when None). The tax date picks the native
        pack version in force (Phase 8 PR 2)."""
        if activation.mode == TaxOperatingMode.TENANT_CONFIG_APPROVED:
            return TenantConfigEngine(self.tenant_rounding), None
        if activation.mode == TaxOperatingMode.NATIVE_RULEPACK_APPROVED:
            if self.rule_pack_lookup == self._registered_rule_pack:
                pack = self._registered_rule_pack(activation, tax_date)
            else:
                pack = self.rule_pack_lookup(activation)
            if pack is None:
                return None, "No approved native rule pack covers this market."
            return RulePackEngine(pack), None
        if activation.mode == TaxOperatingMode.PROVIDER_APPROVED:
            adapter = self.provider_lookup(activation)
            if adapter is None:
                problem = self._connection_problem(activation) if self.provider_lookup == self._connection_adapter \
                    else None
                return None, f"No tax provider is available for this market ({problem or 'not configured'})."
            return ProviderEngine(adapter), None
        return None, f"{activation.mode.name} does not calculate tax."
