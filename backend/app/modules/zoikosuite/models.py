"""ZoikoSuite integration records (Billing side only). Additive tables; nothing here talks to ZoikoSuite.

Part 7: ``zs_effects`` (one row per financial effect, identity = effect_id), ``zs_effect_key_map`` (old export key to
effect_id, so history stays traceable) and ``zs_exceptions`` (conflict quarantine).
"""
from sqlalchemy import JSON, Column, DateTime, ForeignKey, Index, Integer, String, Text, UniqueConstraint, func

from app.database import Base


class ZoikoSuiteEffect(Base):
    __tablename__ = "zs_effects"

    id = Column(Integer, primary_key=True, index=True)
    organization_id = Column(Integer, ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False, index=True)
    effect_id = Column(String(64), nullable=False)
    effect_kind = Column(String(40), nullable=False)
    source_type = Column(String(30), nullable=False)
    source_id = Column(Integer, nullable=False)
    seller_entity_id = Column(Integer, nullable=True)
    financial_revision = Column(Integer, nullable=False, default=1)
    payload_hash = Column(String(64), nullable=False)
    payload = Column(JSON, nullable=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    __table_args__ = (UniqueConstraint("organization_id", "effect_id", name="uq_zs_effect_org_effect"),
                      Index("ix_zs_effect_source", "organization_id", "source_type", "source_id"))


class ZoikoSuiteEffectKeyMap(Base):
    __tablename__ = "zs_effect_key_map"

    id = Column(Integer, primary_key=True, index=True)
    organization_id = Column(Integer, ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False, index=True)
    legacy_key = Column(String(64), nullable=False)
    effect_id = Column(String(64), nullable=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    __table_args__ = (UniqueConstraint("organization_id", "legacy_key", name="uq_zs_keymap_org_key"),)


class ZoikoSuiteException(Base):
    """Exceptions queue. A CONFLICT (same effect, different content) waits here for a person; it is never reposted."""
    __tablename__ = "zs_exceptions"

    id = Column(Integer, primary_key=True, index=True)
    organization_id = Column(Integer, ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False, index=True)
    effect_id = Column(String(64), nullable=False, index=True)
    kind = Column(String(30), nullable=False)                    # CONFLICT, ...
    status = Column(String(20), nullable=False, default="OPEN")  # OPEN, RESOLVED
    detail = Column(JSON, nullable=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    resolved_by = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    resolved_at = Column(DateTime(timezone=True), nullable=True)
    resolution_note = Column(Text, nullable=True)
