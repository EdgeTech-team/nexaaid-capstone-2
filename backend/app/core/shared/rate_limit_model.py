"""One counted event for a rate limit (a wrong try, a registration).

Kept in the database, not in server memory, so the limits hold when the
server restarts or sleeps (Render free tier) and when more than one copy of
the server runs. Rows older than a day are deleted by the retention job
(core/shared/rate_limits.py)."""
from sqlalchemy import TIMESTAMP, Column, Index, Integer, String, func

from core.shared.database import Base


class RateLimitHit(Base):
    __tablename__ = "rate_limit_hits"
    __table_args__ = (Index("ix_rate_limit_hits_key_at", "key", "at"),)

    hit_id = Column(Integer, primary_key=True)
    # e.g. "beneficiary-lookup-ip:203.0.113.5" (never a name or phone number)
    key = Column(String(120), nullable=False)
    at = Column(TIMESTAMP(timezone=True), nullable=False, server_default=func.now())
