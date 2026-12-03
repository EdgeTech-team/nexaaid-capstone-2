"""Rate limits counted in the database (table rate_limit_hits).

    Limit("beneficiary-lookup-ip", 20, 15 * 60).check(db, ip)   # 429 when used up
    Limit(...).hit(db, ip)                                         # count one more

hit() writes in its own short transaction (a fresh session), so a failed
try still counts when the request itself is rolled back after the 404.
Keys never hold a name or phone number (RA 10173): a reference number or a
client address only.
"""
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Optional

from fastapi import HTTPException, status
from sqlalchemy import func
from sqlalchemy.orm import Session

import core.shared.database as database
from core.shared.rate_limit_model import RateLimitHit
from core.shared.uploads import register_retention_job

KEEP = timedelta(days=1)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _utc(value: datetime) -> datetime:
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


@dataclass(frozen=True)
class Limit:
    name: str
    max_hits: int
    window_seconds: int
    message: str = "Too many tries. Try again in {minutes} minute(s)."

    def key(self, part: Optional[str]) -> str:
        return f"{self.name}:{(part or 'unknown').strip().upper()[:100]}"

    def _recent(self, db: Session, part: Optional[str]):
        since = _now() - timedelta(seconds=self.window_seconds)
        return (db.query(func.count(RateLimitHit.hit_id), func.min(RateLimitHit.at))
                .filter(RateLimitHit.key == self.key(part), RateLimitHit.at > since).one())

    def used_up(self, db: Session, part: Optional[str]) -> Optional[int]:
        """Seconds to wait when the limit is used up, else None."""
        count, oldest = self._recent(db, part)
        if count < self.max_hits:
            return None
        return max(int((_utc(oldest) + timedelta(seconds=self.window_seconds) - _now()).total_seconds()) + 1, 1)

    def check(self, db: Session, part: Optional[str]) -> None:
        wait = self.used_up(db, part)
        if wait is not None:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail=self.message.format(minutes=(wait + 59) // 60),
                headers={"Retry-After": str(wait)},
            )

    def hit(self, part: Optional[str]) -> None:
        """Count one more, committed at once in its own session."""
        s = database.SessionLocal()
        try:
            s.add(RateLimitHit(key=self.key(part), at=_now()))
            s.commit()
        finally:
            s.close()

    def hit_in(self, db: Session, part: Optional[str]) -> None:
        """Count one more inside the caller's transaction (kept only when
        the request succeeds, e.g. a registration)."""
        db.add(RateLimitHit(key=self.key(part), at=_now()))


def purge_old_hits(db: Session) -> int:
    """Delete counts older than a day (no limit looks back that far)."""
    return (db.query(RateLimitHit).filter(RateLimitHit.at < _now() - KEEP)
            .delete(synchronize_session=False))


register_retention_job("old_rate_limit_hits", purge_old_hits)
