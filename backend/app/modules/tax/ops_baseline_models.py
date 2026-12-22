"""Operations baseline (T4, 22 Dec 2026): platform tables, aggregate numbers only (no tenant, customer or amount)."""
from sqlalchemy import JSON, Boolean, Column, Date, DateTime, Float, Integer, String, Text, UniqueConstraint

from app.database import Base


class OpsBaselineSample(Base):
    """One number per day per scope per metric: the day's worst (highest) value seen by the recorder."""
    __tablename__ = "ops_baseline_samples"
    __table_args__ = (UniqueConstraint("day", "scope", "metric", name="uq_ops_baseline_sample"),)

    id = Column(Integer, primary_key=True)
    day = Column(Date, nullable=False, index=True)
    scope = Column(String(40), nullable=False)
    metric = Column(String(60), nullable=False)
    value = Column(Float, nullable=True)                     # NULL = could not be measured that day
    recorded_at = Column(DateTime(timezone=True), nullable=False)


class OpsThresholdSetting(Base):
    """A threshold a person accepted (with MFA). Never written by the recorder or the proposal."""
    __tablename__ = "ops_threshold_settings"
    __table_args__ = (UniqueConstraint("scope", "metric", name="uq_ops_threshold_setting"),)

    id = Column(Integer, primary_key=True)
    scope = Column(String(40), nullable=False)
    metric = Column(String(60), nullable=False)
    value = Column(Float, nullable=False)
    basis = Column(JSON, nullable=False)                     # days, samples, p95, factor, previous value
    reason = Column(Text, nullable=False)
    accepted_by = Column(Integer, nullable=False)
    accepted_at = Column(DateTime(timezone=True), nullable=False)


class OpsAlertState(Base):
    """Dedupe: one row per (scope, metric). A notice goes out when it starts firing, not on every run."""
    __tablename__ = "ops_alert_state"
    __table_args__ = (UniqueConstraint("scope", "metric", name="uq_ops_alert_state"),)

    id = Column(Integer, primary_key=True)
    scope = Column(String(40), nullable=False)
    metric = Column(String(60), nullable=False)
    active = Column(Boolean, nullable=False, default=False)
    firing_since = Column(DateTime(timezone=True), nullable=True)
    last_notified_at = Column(DateTime(timezone=True), nullable=True)
    last_value = Column(Float, nullable=True)
