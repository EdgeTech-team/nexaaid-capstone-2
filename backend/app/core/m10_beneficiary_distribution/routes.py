"""Module 10 endpoints, phase 1 (registration and verification).

Public (landing page, no account)
    POST /public/beneficiaries                 register a household
    GET  /public/beneficiaries/reports         open reports of a barangay, for the form

Staff
    GET  /beneficiaries                        list (rep: own barangay), filters + paging
    GET  /beneficiaries/counts                 registered / verified / affected_families
    GET  /beneficiaries/{id}                   one household
    GET  /beneficiaries/{id}/id-photo          the ID photo (private, no-store)
    POST /beneficiaries/{id}/verify            rep, both checks confirmed
    POST /beneficiaries/{id}/reject            rep, reason required
    POST /beneficiaries/{id}/reopen            rep (Rejected -> Pending)
    POST /beneficiaries/{id}/merge             rep: keep another, reject this one
    POST /beneficiaries/{id}/not-duplicate     rep: clear the duplicate flag
    POST /beneficiaries/reports/{rid}/close    CSWS Main Office
    POST /beneficiaries/reports/{rid}/reopen   CSWS Main Office
"""
import secrets
from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, BackgroundTasks, Depends, Query, Request, Response
from sqlalchemy.orm import Session

from core.m1_user_management.auth import require_role
from core.m2_disaster_reporting.report_model import DisasterReport
from core.m8_delivery_tracking.delivery_views import report_labels
from core.m10_beneficiary_distribution import households as hh
from core.m10_beneficiary_distribution import limits, lookup, messages, notices
from core.m10_beneficiary_distribution import retention  # noqa: F401  (registers the ID-photo clean-up)
from core.m10_beneficiary_distribution.models import BeneficiaryHousehold, BeneficiaryReportClosure
from core.m10_beneficiary_distribution.schemas import (
    ComplaintIn, FamilyProofIn, HouseholdStatus, MergeIn, ReasonIn, RegistrationIn, VerifyChecksIn,
)
from core.shared.database import get_db
from core.shared.pagination import PageParams, paginate_query, set_total_header

public_router = APIRouter(prefix="/public/beneficiaries", tags=["beneficiaries (public)"])
router = APIRouter(prefix="/beneficiaries", tags=["beneficiaries"])

# Lists and counts: the rep (own barangay), CSWS Main Office and the
# Administrator, and the CSWS Disaster Unit for monitoring (manuscript 4.1
# "affectee-related summaries", 4.2). Nobody but the rep acts on them.
READERS = ("barangay_receiving_rep", "csws_main_office", "csws_disaster_unit", "admin")
# ID photos: only the rep of that barangay and CSWS Main Office.
PHOTO_READERS = ("barangay_receiving_rep", "csws_main_office")
REP = ("barangay_receiving_rep",)
CSWS = ("csws_main_office",)

REGISTERED = ("Your family is registered. Your barangay will verify it before the "
              "distribution. Keep your reference number.")
LOOKUP_HINT = ("Check your relief status on the NexaAid home page with this reference "
               "number and your phone number.")


# ---------------------------------------------------------------------------
# Public
# ---------------------------------------------------------------------------
@public_router.post("", status_code=201)
def register_household(payload: RegistrationIn, request: Request, background: BackgroundTasks,
                       db: Session = Depends(get_db)):
    """Landing page registration. Answers only with the new reference
    number: never anything about another family (not even whether a
    similar name was found)."""
    ip = _ip(request)
    limits.check(db, ip)                                   # 429 per connection
    if (payload.website or "").strip():                    # bot trap: answer as if saved
        limits.record(db, ip)
        db.commit()
        year = datetime.now(timezone.utc).year
        fake = f"BEN-{year}-{secrets.randbelow(10**6):06d}"
        return {"reference_no": fake, "status": "Pending", "message": REGISTERED,
                "lookup_hint": LOOKUP_HINT, "qr_image_base64": hh.qr_b64(fake)}
    hh.open_report(db, payload.report_id, payload.barangay_id)
    hh.check_sitio(db, payload.barangay_id, payload.sitio_id)
    photo = hh.claim_id_photo(db, payload.id_photo)
    h = hh.create_household(db, payload, photo, phone=payload.phone)
    notices.families_registered(db, h.report_id, h.barangay_id)
    messages.registered(db, h)
    limits.record(db, ip)
    db.commit()
    messages.after_commit(db, background)
    db.refresh(h)
    return {"reference_no": h.reference_no, "status": h.status,
            "message": REGISTERED, "lookup_hint": LOOKUP_HINT,
            "qr_image_base64": hh.qr_b64(h.reference_no)}


@public_router.get("/reports")
def open_reports(barangay_id: int, db: Session = Depends(get_db)):
    """The reports a family of [barangay_id] can register under: validated,
    not deleted, beneficiary list not closed. Newest first."""
    closed = {rid for (rid,) in db.query(BeneficiaryReportClosure.report_id)
              .filter(BeneficiaryReportClosure.closed_at.isnot(None))}
    reports = (db.query(DisasterReport)
               .filter(DisasterReport.barangay_id == barangay_id,
                       DisasterReport.status == "Validated",
                       DisasterReport.deleted_at.is_(None))
               .order_by(DisasterReport.created_at.desc(), DisasterReport.report_id.desc()).all())
    reports = [r for r in reports if r.report_id not in closed]
    labels = report_labels(db, {r.report_id for r in reports})
    return [{"report_id": r.report_id, "label": labels.get(r.report_id), "created_at": r.created_at}
            for r in reports]


def _ip(request: Request):
    return request.client.host if request.client else None


@public_router.post("/status")
def relief_status(payload: FamilyProofIn, request: Request, db: Session = Depends(get_db)):
    """"Check my relief status": reference number + phone, or + PIN. A POST,
    so the phone number never lands in an access log's query string."""
    return lookup.status(db, lookup.identify(db, payload, _ip(request)))


@public_router.post("/complaints", status_code=201)
def report_problem(payload: ComplaintIn, request: Request, db: Session = Depends(get_db)):
    """"Report a problem": goes to CSWS Main Office only, never the barangay."""
    h = lookup.identify(db, payload, _ip(request))
    c = lookup.complain(db, h, payload)
    db.commit()
    return {"complaint_id": c.complaint_id, "reference_no": c.reference_no, "status": c.status,
            "message": "Thank you. CSWS Main Office will look into it. Check your relief status for updates."}


# ---------------------------------------------------------------------------
# Staff: fixed paths first, then /{household_id}
# ---------------------------------------------------------------------------
@router.get("")
def list_households(
    response: Response,
    report_id: Optional[int] = None,
    sitio_id: Optional[int] = None,
    status: Optional[HouseholdStatus] = None,
    flagged: Optional[bool] = None,
    q: Optional[str] = Query(None, max_length=100),
    page: PageParams = Depends(),
    db: Session = Depends(get_db),
    user=Depends(require_role(*READERS)),
):
    # RA 10173 promise on the form: ID photos past their retention period go
    # whenever staff open this list too, not only on public uploads or the
    # donation expiry job (so it never depends on public traffic).
    if retention.purge_id_photos(db):
        db.commit()
    query = hh.list_query(db, user, report_id, sitio_id, status, flagged, q)
    rows, total = paginate_query(query, page, BeneficiaryHousehold.created_at.desc(),
                                 BeneficiaryHousehold.household_id.desc())
    set_total_header(response, page, total)
    return hh.views(db, rows)


@router.get("/counts")
def household_counts(report_id: Optional[int] = None, db: Session = Depends(get_db),
                     user=Depends(require_role(*READERS))):
    return hh.counts(db, user, report_id)


@router.post("/reports/{report_id}/close")
def close_list(report_id: int, db: Session = Depends(get_db), user=Depends(require_role(*CSWS))):
    row = hh.close_list(db, user, report_id)
    db.commit()
    return {**hh.closure_view(row),
            "message": "The beneficiary list is closed. ID photos will be deleted after the retention period."}


@router.post("/reports/{report_id}/reopen")
def reopen_list(report_id: int, db: Session = Depends(get_db), user=Depends(require_role(*CSWS))):
    row, deleted = hh.reopen_list(db, user, report_id)
    db.commit()
    if deleted == 0:
        note = "No ID photos were deleted."
    elif deleted == 1:
        note = "1 ID photo was already deleted and stays deleted."
    else:
        note = f"{deleted} ID photos were already deleted and stay deleted."
    return {**hh.closure_view(row), "id_photos_deleted": deleted,
            "message": f"Registrations are open again and the retention clock stopped. {note}"}


@router.get("/{household_id}")
def get_household(household_id: int, db: Session = Depends(get_db),
                  user=Depends(require_role(*READERS))):
    return hh.view(db, hh.scoped(db, user, household_id))


@router.get("/{household_id}/id-photo")
def household_id_photo(household_id: int, db: Session = Depends(get_db),
                       user=Depends(require_role(*PHOTO_READERS))):
    return hh.id_photo_response(db, hh.scoped(db, user, household_id))


def _act(db, user, household_id, action, *args, background=None):
    h = hh.scoped(db, user, household_id)
    action(db, user, h, *args)
    db.commit()
    messages.after_commit(db, background)
    db.refresh(h)
    return hh.view(db, h)


@router.post("/{household_id}/verify")
def verify_household(household_id: int, payload: VerifyChecksIn, background: BackgroundTasks,
                     db: Session = Depends(get_db), user=Depends(require_role(*REP))):
    """Both checks must be confirmed (see hh.verify)."""
    return _act(db, user, household_id, hh.verify, payload, background=background)


@router.post("/{household_id}/reject")
def reject_household(household_id: int, payload: ReasonIn, background: BackgroundTasks,
                     db: Session = Depends(get_db), user=Depends(require_role(*REP))):
    return _act(db, user, household_id, hh.reject, payload.reason, background=background)


@router.post("/{household_id}/reopen")
def reopen_household(household_id: int, db: Session = Depends(get_db),
                     user=Depends(require_role(*REP))):
    return _act(db, user, household_id, hh.reopen)


@router.post("/{household_id}/merge")
def merge_household(household_id: int, payload: MergeIn, db: Session = Depends(get_db),
                    user=Depends(require_role(*REP))):
    return _act(db, user, household_id, hh.merge, payload.keep_household_id)


@router.post("/{household_id}/not-duplicate")
def not_duplicate(household_id: int, db: Session = Depends(get_db),
                  user=Depends(require_role(*REP))):
    return _act(db, user, household_id, hh.not_duplicate)
