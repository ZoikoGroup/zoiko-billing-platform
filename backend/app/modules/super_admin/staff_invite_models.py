"""Invite Zoiko staff (22 Dec 2026): a request, made by one Platform Administrator and approved by a DIFFERENT one."""
from sqlalchemy import JSON, Boolean, Column, DateTime, ForeignKey, Integer, String, Text

from app.database import Base

PENDING, APPROVED, REJECTED, WITHDRAWN, EXPIRED = "pending", "approved", "rejected", "withdrawn", "expired"


def is_invited_staff(db, user_id) -> bool:
    """True when this account was created by an approved staff invite. Only those accounts are held at the MFA set-up page;
    super admins that existed before the invite feature are asked to enrol but never locked out."""
    return db.query(PlatformStaffInvite.id).filter(PlatformStaffInvite.user_id == user_id).first() is not None


class PlatformStaffInvite(Base):
    __tablename__ = "platform_staff_invites"

    id = Column(Integer, primary_key=True)
    email = Column(String(255), nullable=False, index=True)
    first_name = Column(String(100), nullable=False)
    last_name = Column(String(100), nullable=False)
    roles = Column(JSON, nullable=False)                      # platform role values, primary first
    reason = Column(Text, nullable=False)
    status = Column(String(12), nullable=False, index=True)
    requested_by = Column(Integer, ForeignKey("users.id", ondelete="RESTRICT"), nullable=False)
    requested_at = Column(DateTime(timezone=True), nullable=False)
    decided_by = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    decided_at = Column(DateTime(timezone=True), nullable=True)
    decision_reason = Column(Text, nullable=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)   # the account made on approval
    email_sent = Column(Boolean, nullable=True)
