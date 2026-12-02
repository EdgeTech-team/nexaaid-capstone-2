"""Module 10 notifications.

New registrations: the Barangay Receiving Representative(s) of that
barangay get one grouped notice per report, following the guest-donation
pattern (core/m4_donation_management/guest_limits.notify_csws_grouped): at
most one new notice (and push) per NOTICE_MINUTES per rep and report; while
it is unread, later registrations update it ("3 new families registered for
#12 Flood - Banilad") without another push. No names or numbers in the text
(RA 10173). The notice links to the report (entity_type
"beneficiary_report", entity_id = report_id); the app opens the
Beneficiaries list for that report filtered to Pending.
"""
from datetime import timedelta

from sqlalchemy.orm import Session

from core.m4_donation_management.donation_expiry import now_utc
from core.m8_delivery_tracking.delivery_views import report_labels
from core.notifications.notification_model import Notification
from core.notifications.notifications import notify, user_ids_with_role

REGISTERED = "beneficiaries_registered"
ENTITY_REPORT = "beneficiary_report"
NOTICE_MINUTES = 10
REP_ROLE = "Barangay Receiving Representative"
MESSAGE = "Tap to review the Pending households before the distribution."


def _title(count: int, label: str) -> str:
    families = "1 new family" if count == 1 else f"{count} new families"
    return f"{families} registered for {label}"


def _count(title: str) -> int:
    head = (title or "").split(" ", 1)[0]
    return int(head) if head.isdigit() else 1


def families_registered(db: Session, report_id: int, barangay_id: int) -> None:
    label = report_labels(db, [report_id]).get(report_id) or f"report #{report_id}"
    since = now_utc() - timedelta(minutes=NOTICE_MINUTES)
    for uid in user_ids_with_role(db, [REP_ROLE], barangay_id=barangay_id):
        recent = (db.query(Notification)
                  .filter(Notification.user_id == uid, Notification.type == REGISTERED,
                          Notification.entity_type == ENTITY_REPORT,
                          Notification.entity_id == report_id,
                          Notification.is_read.is_(False), Notification.sent_at >= since)
                  .order_by(Notification.notification_id.desc())
                  .first())
        if recent is not None:
            recent.title = _title(_count(recent.title) + 1, label)
            continue
        notify(db, uid, REGISTERED, _title(1, label), MESSAGE, ENTITY_REPORT, report_id)
