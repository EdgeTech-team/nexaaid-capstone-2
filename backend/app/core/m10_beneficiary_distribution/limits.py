"""Public registration limit per connection (same pattern as guest donations,
NF-005 / D2 in core/m1_user_management/auth.py: server memory, no table).

At most BENEFICIARY_MAX_PER_IP_HOUR (default 20) public registrations an
hour from one client address. The default is higher than the guest
donations' 5 because a whole evacuation centre often shares one
connection. request.client.host is already the trusted end of
X-Forwarded-For (core/shared/client_ip.py), so a forged header cannot reset
it. Walk-ins entered by a Barangay Receiving Representative never count.
The counter is separate from the guest donation counter, so families
registering never use up a donor's allowance (or the other way round).
"""
import os
import threading
import time

from fastapi import HTTPException, status

WINDOW_SECONDS = 60 * 60
_lock = threading.Lock()
_submits: dict = {}


def max_per_ip_hour() -> int:
    try:
        value = int(os.getenv("BENEFICIARY_MAX_PER_IP_HOUR", 20))
    except ValueError:
        return 20
    return value if value > 0 else 20


def _recent(key: str) -> list:
    cutoff = time.time() - WINDOW_SECONDS
    recent = [t for t in _submits.get(key, ()) if t > cutoff]
    if recent:
        _submits[key] = recent
    else:
        _submits.pop(key, None)
    return recent


def check(ip) -> None:
    """429 when this address already sent the hour's registrations."""
    key = ip or "unknown"
    with _lock:
        recent = _recent(key)
    if len(recent) >= max_per_ip_hour():
        wait = int(recent[0] + WINDOW_SECONDS - time.time()) + 1
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=("Too many registrations from this connection. "
                    f"Try again in {(wait + 59) // 60} minute(s), or ask your barangay "
                    "to register your family."),
            headers={"Retry-After": str(wait)},
        )


def record(ip) -> None:
    key = ip or "unknown"
    with _lock:
        if len(_submits) > 10_000:          # keep memory small
            for k in list(_submits):
                _recent(k)
        _submits[key] = _recent(key) + [time.time()]


def clear() -> None:
    """Forget every count (tests)."""
    with _lock:
        _submits.clear()
