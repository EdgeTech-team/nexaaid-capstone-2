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


# ---------------------------------------------------------------------------
# Distribution reports (phase 3). Ids and places only, never family names.
# ---------------------------------------------------------------------------
CSWS_ROLE = "CSWS Main Office"
ENTITY_DISTRIBUTION = "distribution"


def _place(db: Session, d) -> str:
    return report_labels(db, [d.report_id]).get(d.report_id) or f"report #{d.report_id}"


def distribution_submitted(db: Session, d) -> None:
    for uid in user_ids_with_role(db, [CSWS_ROLE]):
        notify(db, uid, "distribution_submitted", "Distribution report submitted",
               f"Distribution #{d.distribution_id} ({_place(db, d)}) is ready for review.",
               ENTITY_DISTRIBUTION, d.distribution_id)


def distribution_resumed(db: Session, d) -> None:
    for uid in user_ids_with_role(db, [CSWS_ROLE]):
        notify(db, uid, "distribution_resumed", "Distribution resumed",
               f"The barangay resumed distribution #{d.distribution_id} ({_place(db, d)}) "
               "to hand out the held leftovers. It will be submitted again.",
               ENTITY_DISTRIBUTION, d.distribution_id)


def distribution_reviewed(db: Session, d) -> None:
    reps = user_ids_with_role(db, [REP_ROLE], barangay_id=d.barangay_id)
    if d.status == "Accepted":
        event, title = "distribution_accepted", "Distribution report accepted"
        body = f"CSWS Main Office accepted the report of distribution #{d.distribution_id} ({_place(db, d)})."
    else:
        event, title = "distribution_needs_clarification", "Distribution report needs clarification"
        body = (f"CSWS Main Office asks about distribution #{d.distribution_id} ({_place(db, d)}): "
                f"{d.review_note}")
    for uid in reps:
        notify(db, uid, event, title, body, ENTITY_DISTRIBUTION, d.distribution_id)


def return_confirmed(db: Session, d) -> None:
    for uid in user_ids_with_role(db, [REP_ROLE], barangay_id=d.barangay_id):
        notify(db, uid, "distribution_return_confirmed", "Returned goods received",
               f"CSWS Main Office counted the leftover returned from distribution "
               f"#{d.distribution_id} ({_place(db, d)}).", ENTITY_DISTRIBUTION, d.distribution_id)


def leftovers_sent_back(db: Session, d) -> None:
    for uid in user_ids_with_role(db, [CSWS_ROLE]):
        notify(db, uid, "distribution_leftovers_returned", "Leftovers coming back",
               f"The barangay is sending back the held leftovers of distribution "
               f"#{d.distribution_id} ({_place(db, d)}). Count them when they arrive.",
               ENTITY_DISTRIBUTION, d.distribution_id)


def complaint_received(db: Session, complaint, household) -> None:
    """CSWS Main Office only, never the barangay (spec section 6)."""
    from core.reference_data.barangay_model import Barangay
    b = db.get(Barangay, household.barangay_id)
    for uid in user_ids_with_role(db, [CSWS_ROLE]):
        notify(db, uid, "beneficiary_complaint", "Problem reported by a family",
               f"{complaint.complaint_type} ({b.barangay_name if b else 'barangay'}), "
               f"complaint {complaint.reference_no}.",
               "beneficiary_complaint", complaint.complaint_id)
