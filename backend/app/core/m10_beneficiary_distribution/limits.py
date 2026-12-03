"""Module 10 rate limits, counted in the database (core/shared/rate_limits.py)
so they hold across server restarts and more than one server copy.

Public registration
    At most BENEFICIARY_MAX_PER_IP_HOUR (default 20) registrations an hour
    from one client address. Higher than the guest donations' 5 because a
    whole evacuation centre often shares one connection. request.client.host
    is already the trusted end of X-Forwarded-For (core/shared/client_ip.py),
    so a forged header cannot reset it. Walk-ins entered by a Barangay
    Receiving Representative never count.

"Check my relief status" and "Report a problem" (wrong tries)
    per reference and connection  5 in 15 minutes: that connection waits
    per connection                20 in 15 minutes, whatever the reference:
                                  stops someone trying many families
    per reference                 30 in an hour from all connections: stops
                                  slow guessing of a 6-digit PIN
    One person typing a wrong number can no longer lock a family out for
    everyone: the 5-try lock is per connection. Every failure answers the
    same 404 (never says whether the reference exists).
"""
import os
from typing import Optional

from sqlalchemy.orm import Session

from core.shared.rate_limits import Limit

WINDOW_SECONDS = 60 * 60


def max_per_ip_hour() -> int:
    try:
        value = int(os.getenv("BENEFICIARY_MAX_PER_IP_HOUR", 20))
    except ValueError:
        return 20
    return value if value > 0 else 20


def _registrations() -> Limit:
    return Limit("beneficiary-register", max_per_ip_hour(), WINDOW_SECONDS,
                 "Too many registrations from this connection. Try again in {minutes} minute(s), "
                 "or ask your barangay to register your family.")


def check(db: Session, ip: Optional[str]) -> None:
    """429 when this address already sent the hour's registrations."""
    _registrations().check(db, ip)


def record(db: Session, ip: Optional[str]) -> None:
    """Count a registration (kept with the registration's own commit)."""
    _registrations().hit_in(db, ip)


# ---------------------------------------------------------------------------
# Wrong tries on the status page
# ---------------------------------------------------------------------------
_TRIES = "Too many wrong tries. Try again in {minutes} minute(s), or ask your barangay."
LOOKUP_REF_IP = Limit("beneficiary-lookup-ref-ip", 5, 15 * 60, _TRIES)
LOOKUP_IP = Limit("beneficiary-lookup-ip", 20, 15 * 60, _TRIES)
LOOKUP_REF = Limit("beneficiary-lookup-ref", 30, 60 * 60, _TRIES)


def _ref(reference: str) -> str:
    return (reference or "").strip().upper()[:40]


def check_lookup(db: Session, reference: str, ip: Optional[str]) -> None:
    ref = _ref(reference)
    LOOKUP_REF_IP.check(db, f"{ref}|{ip}")
    LOOKUP_IP.check(db, ip)
    LOOKUP_REF.check(db, ref)


def wrong_try(reference: str, ip: Optional[str]) -> None:
    ref = _ref(reference)
    LOOKUP_REF_IP.hit(f"{ref}|{ip}")
    LOOKUP_IP.hit(ip)
    LOOKUP_REF.hit(ref)
