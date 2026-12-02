"""
app/modules/tax/verification_models.py
P1-9 authority-lookup attempt rows (tenant). Models only, so app.database can import it without a cycle.
"""
from sqlalchemy import Column, DateTime, ForeignKey, Integer, String

from app.database import Base


class VerificationAttempt(Base):
    __tablename__ = "tax_verification_attempts"

    id              = Column(Integer, primary_key=True, index=True)
    organization_id = Column(Integer, ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False, index=True)
    service         = Column(String(20), nullable=False, index=True)
    outcome         = Column(String(20), nullable=False)
    code            = Column(String(40), nullable=False)
    created_at      = Column(DateTime(timezone=True), nullable=False, index=True)
