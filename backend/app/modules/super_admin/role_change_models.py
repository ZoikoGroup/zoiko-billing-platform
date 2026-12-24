"""Pending platform-role changes (24 Dec 2026): a grant of a sensitive platform role, proposed by one Platform Administrator and
approved by a DIFFERENT one. See role_change_service for the rules."""
from sqlalchemy import JSON, Column, DateTime, ForeignKey, Integer, String, Text

from app.database import Base

PENDING, APPROVED, REJECTED, WITHDRAWN = "pending", "approved", "rejected", "withdrawn"


class PlatformRoleChangeRequest(Base):
    __tablename__ = "platform_role_change_requests"

    id = Column(Integer, primary_key=True)
    target_user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    grant_roles = Column(JSON, nullable=False)                # sensitive platform role values to add on approval
    gates = Column(JSON, nullable=True)                       # the release_signatory gate list to set on approval (None = unchanged)
    remove_on_approval = Column(JSON, nullable=False, default=list)   # roles removed only at approval (never leave a user with none)
    reason = Column(Text, nullable=True)
    status = Column(String(12), nullable=False, index=True)
    requested_by = Column(Integer, ForeignKey("users.id", ondelete="RESTRICT"), nullable=False)
    requested_at = Column(DateTime(timezone=True), nullable=False)
    decided_by = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    decided_at = Column(DateTime(timezone=True), nullable=True)
    decision_reason = Column(Text, nullable=True)
