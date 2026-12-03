"""Module 10: text messages to the family (table beneficiary_messages).

Why: the family hears about every release made in its name, so goods
handed to the wrong person, or a release cancelled to free stock, are
noticed by the family itself and reported ("Report a problem").

    queue(db, h, kind, text)   inside the request's transaction
    send_pending(ids)          after the commit (FastAPI BackgroundTasks)
    retry_failed(db)           retention job: Pending and Failed, 3 tries

Kinds: registered, verified, rejected, released, release_cancelled,
complaint_answered. The phone is read from the household at send time and
never copied into the message row; walk-ins without a phone are Skipped.
Texts stay short (one or two SMS) and plain.
"""
from datetime import timedelta
from typing import Iterable, List

from sqlalchemy.orm import Session

import core.shared.database as database
from core.m4_donation_management.donation_expiry import now_utc
from core.m10_beneficiary_distribution.models import BeneficiaryHousehold, BeneficiaryMessage
from core.shared import sms
from core.shared.uploads import register_retention_job

MAX_ATTEMPTS = 3
STALE_PENDING = timedelta(minutes=10)
SITE = "nexaaid1.netlify.app"


def queue(db: Session, h: BeneficiaryHousehold, kind: str, text: str) -> BeneficiaryMessage:
    m = BeneficiaryMessage(household_id=h.household_id, kind=kind, body=f"NexaAid: {text}",
                           status="Pending", attempts=0)
    db.add(m)
    db.flush()
    db.info.setdefault("beneficiary_sms", []).append(m.message_id)
    return m


def after_commit(db: Session, background) -> None:
    """Send what this request queued, once its commit is done (FastAPI
    BackgroundTasks: the answer does not wait for the SMS gateway)."""
    ids = db.info.pop("beneficiary_sms", [])
    if ids and background is not None:
        background.add_task(send_pending, ids)


def _send_one(db: Session, m: BeneficiaryMessage) -> None:
    h = db.get(BeneficiaryHousehold, m.household_id)
    phone = h.phone if h is not None and h.anonymized_at is None else None
    status, error = sms.send(phone, m.body)
    m.attempts = (m.attempts or 0) + 1
    m.status = status
    m.last_error = error
    if status == "Sent":
        m.sent_at = now_utc()


def send_pending(ids: Iterable[int]) -> None:
    """Send these messages now (after the request committed)."""
    ids: List[int] = [i for i in ids if i]
    if not ids:
        return
    db = database.SessionLocal()
    try:
        for m in db.query(BeneficiaryMessage).filter(BeneficiaryMessage.message_id.in_(ids),
                                                      BeneficiaryMessage.status == "Pending"):
            _send_one(db, m)
        db.commit()
    finally:
        db.close()


def retry_failed(db: Session) -> int:
    """Pending ones left behind (server stopped) and Failed ones with tries
    left. A Pending text younger than STALE_PENDING is still waiting for its
    own request's background send: left alone, so it is never sent twice."""
    stale = now_utc() - STALE_PENDING
    rows = (db.query(BeneficiaryMessage)
            .filter(BeneficiaryMessage.attempts < MAX_ATTEMPTS,
                    (BeneficiaryMessage.status == "Failed")
                    | ((BeneficiaryMessage.status == "Pending") & (BeneficiaryMessage.created_at < stale)))
            .order_by(BeneficiaryMessage.message_id).limit(100).all())
    for m in rows:
        _send_one(db, m)
    return len(rows)


register_retention_job("beneficiary_messages_sent", retry_failed, in_requests=False)


# ---------------------------------------------------------------------------
# The texts
# ---------------------------------------------------------------------------
def _goods(items) -> str:
    parts = []
    for i in items:
        unit = f" {i['unit']}" if i.get("unit") else ""
        parts.append(f"{i['quantity']}{unit} {i['item_name'] or 'item'}")
    return ", ".join(parts)


def registered(db, h):
    return queue(db, h, "registered",
                 f"Your family is registered. Reference no. {h.reference_no}. Your barangay will "
                 f"check it. See your status at {SITE}.")


def verified(db, h):
    return queue(db, h, "verified",
                 f"Your family ({h.reference_no}) was checked by your barangay. Bring your "
                 "QR or reference no. when goods are given out.")


def rejected(db, h):
    return queue(db, h, "rejected",
                 f"Your registration {h.reference_no} was not accepted. See the reason at {SITE} "
                 "or ask your barangay.")


def released(db, h, release_no: str, items, receiver: str):
    return queue(db, h, "released",
                 f"{release_no}: {_goods(items)} given to {receiver} for {h.reference_no}. "
                 f"Not you or wrong amount? Tap Report a problem at {SITE}.")


def release_cancelled(db, h, release_no: str, reason: str):
    return queue(db, h, "release_cancelled",
                 f"Release {release_no} for {h.reference_no} was cancelled by the barangay. "
                 f"Reason: {reason[:80]}. If you did receive the goods, this is fine. "
                 f"Questions? Tap Report a problem at {SITE}.")


def complaint_answered(db, h, complaint_no: str):
    return queue(db, h, "complaint_answered",
                 f"CSWS answered your report {complaint_no}. See the answer at {SITE} "
                 "(My relief status).")
