import uuid

from sqlalchemy import Column, DateTime, ForeignKey, String, Uuid, Index, func

from app.database.base import Base
class UserSession(Base):
    __tablename__ = "user_sessions"

    id = Column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)

    user_id = Column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True
    )

    expires_at = Column(DateTime(timezone=True), nullable=False)

    last_activity_at = Column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now()
    )

    user_agent = Column(String(500), nullable=True)

    ip_address = Column(String(45), nullable=True)

    revoked_at = Column(DateTime(timezone=True), nullable=True)

    created_at = Column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now()
    )

    __table_args__ = (
        Index("ix_user_sessions_user_revoked", "user_id", "revoked_at"),
    )
