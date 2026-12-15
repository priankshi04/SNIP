import uuid

from sqlalchemy import (Column,DateTime,ForeignKey,String,Uuid,Index,func)

from app.database.base import Base
class SessionRefreshToken(Base):
    __tablename__ = "session_refresh_tokens"

    id = Column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)

    session_id = Column(
        Uuid(as_uuid=True),
        ForeignKey("user_sessions.id", ondelete="CASCADE"),
        nullable=False,
        index=True
    )

    token_hash = Column(String(128), nullable=False, unique=True)

    expires_at = Column(DateTime(timezone=True), nullable=False)

    used_at = Column(DateTime(timezone=True), nullable=True)

    revoked_at = Column(DateTime(timezone=True), nullable=True)

    replaced_by_token_id = Column(
        Uuid(as_uuid=True),
        ForeignKey("session_refresh_tokens.id", ondelete="SET NULL"),
        nullable=True
    )

    created_at = Column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now()
    )

    __table_args__ = (
        Index("ix_refresh_tokens_session_expiry", "session_id", "expires_at"),
    )
