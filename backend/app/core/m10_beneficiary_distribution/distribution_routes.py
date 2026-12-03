"""Module 10 endpoints, phase 2 (distribution, release, void, walk-ins).

    POST  /distributions                         rep: start on a Confirmed delivery
    GET   /distributions                         list (rep: own barangay), filters + paging
    GET   /distributions/{id}                    stock, pack, estimate, counts
    PUT   /distributions/{id}/pack               rep: the default family pack
    GET   /distributions/{id}/find               rep: by reference (QR) or name (+ sitio)
    POST  /distributions/{id}/walk-in            rep: register a walk-in family
    POST  /distributions/{id}/releases           rep: release goods to a family
    GET   /distributions/{id}/releases           releases, voided too, newest first
    POST  /releases/{id}/void                    rep: cancel a release; same day, reason required
    GET   /releases/{id}/signature | /photo      rep of that barangay, CSWS Main Office, Administrator
    PATCH /beneficiaries/{id}/phone              rep: add a phone later (audited)

Phase 3:
    GET   /distributions/{id}/report             the generated distribution report
    POST  /distributions/{id}/submit             rep (Ongoing or Needs clarification)
    POST  /distributions/{id}/review             CSWS Main Office: Accepted / Needs clarification
    POST  /distributions/{id}/resume             rep: Accepted + held leftovers -> Ongoing (before hold_until)
    POST  /distributions/{id}/return-leftovers   rep: Accepted + held leftovers -> send back to CSWS
    GET   /distributions/{id}/proof-photo        rep of that barangay, CSWS Main Office, Administrator
    GET   /distribution-returns                  CSWS Main Office, Administrator
    POST  /distribution-returns/{id}/confirm     CSWS Main Office: counted quantities
    GET   /beneficiary-complaints                CSWS Main Office only
    POST  /beneficiary-complaints/{id}/resolve   CSWS Main Office only

Readers: the rep (own barangay), CSWS Main Office, the Administrator.
"""
from typing import Optional

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, Response
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from core.m1_user_management.auth import require_role
from core.m10_beneficiary_distribution import distributions as dist
from core.m10_beneficiary_distribution import households as hh
from core.m10_beneficiary_distribution.models import BeneficiaryRelease, Distribution
from core.m10_beneficiary_distribution import lookup, messages, reports
from core.m10_beneficiary_distribution.models import BeneficiaryComplaint, DistributionReturn
from core.m10_beneficiary_distribution.schemas import (
    ConfirmReturnIn, PackIn, PhoneIn, ReasonIn, ReleaseIn, ResolveIn, ReviewIn, StartIn, SubmitIn,
    WalkInIn,
)
from core.shared.database import get_db
from core.shared.pagination import PageParams, paginate_query, set_total_header
from core.shared.upload_model import Upload
from core.shared.uploads import EXTENSION, local_path

router = APIRouter(prefix="/distributions", tags=["distributions"])
release_router = APIRouter(prefix="/releases", tags=["distributions"])
phone_router = APIRouter(prefix="/beneficiaries", tags=["beneficiaries"])
return_router = APIRouter(prefix="/distribution-returns", tags=["distributions"])
complaint_router = APIRouter(prefix="/beneficiary-complaints", tags=["beneficiaries"])

# The CSWS Disaster Unit has no access here (manuscript 4.2: it does not
# handle physical goods); it gets counts on its dashboard in phase 4.
READERS = ("barangay_receiving_rep", "csws_main_office", "admin")
REP = ("barangay_receiving_rep",)
CSWS = ("csws_main_office",)


@router.post("", status_code=201)
def start_distribution(payload: StartIn, db: Session = Depends(get_db),
                       user=Depends(require_role(*REP))):
    d = dist.start(db, user, payload.delivery_id)
    db.commit()
    return dist.view(db, d)


@router.get("")
def list_distributions(
    response: Response,
    delivery_id: Optional[int] = None,
    report_id: Optional[int] = None,
    status: Optional[str] = Query(None, max_length=30),
    page: PageParams = Depends(),
    db: Session = Depends(get_db),
    user=Depends(require_role(*READERS)),
):
    from core.m1_user_management.auth import barangay_scope
    q = db.query(Distribution)
    own = barangay_scope(user)
    if own is not None:
        q = q.filter(Distribution.barangay_id == own)
    if delivery_id is not None:
        q = q.filter(Distribution.delivery_id == delivery_id)
    if report_id is not None:
        q = q.filter(Distribution.report_id == report_id)
    if status:
        q = q.filter(Distribution.status == status)
    rows, total = paginate_query(q, page, Distribution.started_at.desc(), Distribution.distribution_id.desc())
    set_total_header(response, page, total)
    return dist.views(db, rows)


@router.get("/{distribution_id}")
def get_distribution(distribution_id: int, db: Session = Depends(get_db),
                     user=Depends(require_role(*READERS))):
    return dist.view(db, dist.scoped(db, user, distribution_id))


@router.put("/{distribution_id}/pack")
def set_pack(distribution_id: int, payload: PackIn, db: Session = Depends(get_db),
             user=Depends(require_role(*REP))):
    d = dist.scoped(db, user, distribution_id, lock=True)
    dist.set_pack(db, user, d, payload.items, payload.large_family_from)
    db.commit()
    db.refresh(d)
    return dist.view(db, d)


@router.get("/{distribution_id}/find")
def find_household(distribution_id: int, ref: Optional[str] = Query(None, max_length=40),
                   q: Optional[str] = Query(None, max_length=100), sitio_id: Optional[int] = None,
                   db: Session = Depends(get_db), user=Depends(require_role(*REP))):
    d = dist.scoped(db, user, distribution_id)
    return dist.find(db, user, d, ref, q, sitio_id)


@router.post("/{distribution_id}/walk-in", status_code=201)
def walk_in(distribution_id: int, payload: WalkInIn, background: BackgroundTasks,
            db: Session = Depends(get_db), user=Depends(require_role(*REP))):
    d = dist.scoped(db, user, distribution_id)
    h, pin = dist.walk_in(db, user, d, payload)
    db.commit()
    messages.after_commit(db, background)
    db.refresh(h)
    if h.flagged:
        message = ("Saved, but this family may be a duplicate of an earlier registration. "
                   "Merge it, or mark it Not a duplicate, before releasing goods.")
    else:
        message = "Registered and verified. You can release goods now."
    if pin:
        message += (" Give the family this 6-digit PIN: with their reference number it lets them "
                    "check their relief status. It is shown only once.")
    return {"household": hh.view(db, h), "lookup_pin": pin, "message": message}


@router.post("/{distribution_id}/releases", status_code=201)
def create_release(distribution_id: int, payload: ReleaseIn, response: Response,
                   background: BackgroundTasks, db: Session = Depends(get_db),
                   user=Depends(require_role(*REP))):
    """201 for a new release; 200 with the same release when the app sends
    a request again (same client_ref) after a dropped connection."""
    r, new = dist.record_release(db, user, distribution_id, payload)
    db.commit()
    messages.after_commit(db, background)
    db.refresh(r)
    if not new:
        response.status_code = 200
    return dist.release_views(db, [r])[0]


@router.get("/{distribution_id}/releases")
def list_releases(distribution_id: int, response: Response, page: PageParams = Depends(),
                  db: Session = Depends(get_db), user=Depends(require_role(*READERS))):
    d = dist.scoped(db, user, distribution_id)
    q = db.query(BeneficiaryRelease).filter(BeneficiaryRelease.distribution_id == d.distribution_id)
    rows, total = paginate_query(q, page, BeneficiaryRelease.released_at.desc(),
                                 BeneficiaryRelease.release_id.desc())
    set_total_header(response, page, total)
    return dist.release_views(db, rows)


@release_router.post("/{release_id}/void")
def void_release(release_id: int, payload: ReasonIn, background: BackgroundTasks,
                 db: Session = Depends(get_db), user=Depends(require_role(*REP))):
    """Cancel a release (shown as "Cancel this release" in the app)."""
    r = dist.void_release(db, user, release_id, payload.reason)
    db.commit()
    messages.after_commit(db, background)
    db.refresh(r)
    return dist.release_views(db, [r])[0]


def _serve(db: Session, file_id: Optional[str]) -> FileResponse:
    up = db.query(Upload).filter(Upload.file_id == file_id).first() if file_id else None
    path = local_path(db, up) if up is not None else None
    if path is None:
        raise HTTPException(status_code=404, detail="File not found")
    return FileResponse(path, media_type=up.content_type, headers={
        "Content-Disposition": f'inline; filename="{up.file_id}.{EXTENSION[up.content_type]}"',
        "X-Content-Type-Options": "nosniff",
        "Content-Security-Policy": "default-src 'none'; sandbox",
        "Cache-Control": "private, no-store",
    })


@release_router.get("/{release_id}/signature")
def release_signature(release_id: int, db: Session = Depends(get_db),
                      user=Depends(require_role(*READERS))):
    return _serve(db, dist.release_scoped(db, user, release_id).signature_file_id)


@release_router.get("/{release_id}/photo")
def release_photo(release_id: int, db: Session = Depends(get_db),
                  user=Depends(require_role(*READERS))):
    return _serve(db, dist.release_scoped(db, user, release_id).photo_file_id)


@phone_router.patch("/{household_id}/phone")
def add_phone(household_id: int, payload: PhoneIn, db: Session = Depends(get_db),
              user=Depends(require_role(*REP))):
    h = hh.scoped(db, user, household_id)
    hh.set_phone(db, user, h, payload.phone)
    db.commit()
    db.refresh(h)
    return hh.view(db, h)


# ---------------------------------------------------------------------------
# Phase 3: report, review, resume, returns, complaints
# ---------------------------------------------------------------------------
@router.get("/{distribution_id}/report")
def distribution_report(distribution_id: int, db: Session = Depends(get_db),
                        user=Depends(require_role(*READERS))):
    return reports.report(db, dist.scoped(db, user, distribution_id))


@router.post("/{distribution_id}/submit")
def submit_distribution(distribution_id: int, payload: SubmitIn, db: Session = Depends(get_db),
                        user=Depends(require_role(*REP))):
    d = dist.scoped(db, user, distribution_id, lock=True)
    reports.submit(db, user, d, payload)
    db.commit()
    db.refresh(d)
    return reports.report(db, d)


@router.post("/{distribution_id}/review")
def review_distribution(distribution_id: int, payload: ReviewIn, db: Session = Depends(get_db),
                        user=Depends(require_role(*CSWS))):
    d = dist.scoped(db, user, distribution_id, lock=True)
    reports.review(db, user, d, payload)
    db.commit()
    db.refresh(d)
    return reports.report(db, d)


@router.post("/{distribution_id}/resume")
def resume_distribution(distribution_id: int, db: Session = Depends(get_db),
                        user=Depends(require_role(*REP))):
    d = dist.scoped(db, user, distribution_id, lock=True)
    reports.resume(db, user, d)
    db.commit()
    db.refresh(d)
    return reports.report(db, d)


@router.post("/{distribution_id}/return-leftovers")
def return_leftovers(distribution_id: int, db: Session = Depends(get_db),
                     user=Depends(require_role(*REP))):
    d = dist.scoped(db, user, distribution_id, lock=True)
    reports.return_leftovers(db, user, d)
    db.commit()
    db.refresh(d)
    return reports.report(db, d)


@router.get("/{distribution_id}/proof-photo")
def proof_photo(distribution_id: int, db: Session = Depends(get_db),
                user=Depends(require_role(*READERS))):
    return _serve(db, dist.scoped(db, user, distribution_id).proof_photo_file_id)


@return_router.get("")
def list_returns(response: Response, status: Optional[str] = Query(None, max_length=20),
                 page: PageParams = Depends(), db: Session = Depends(get_db),
                 user=Depends(require_role("csws_main_office", "admin"))):
    q = db.query(DistributionReturn)
    if status:
        q = q.filter(DistributionReturn.status == status)
    rows, total = paginate_query(q, page, DistributionReturn.created_at.desc(),
                                 DistributionReturn.return_id.desc())
    set_total_header(response, page, total)
    return [reports.return_view(db, r) for r in rows]


@return_router.post("/{return_id}/confirm")
def confirm_return(return_id: int, payload: ConfirmReturnIn, db: Session = Depends(get_db),
                   user=Depends(require_role(*CSWS))):
    r = reports.confirm_return(db, user, return_id, payload.items)
    db.commit()
    db.refresh(r)
    return reports.return_view(db, r)


@complaint_router.get("")
def list_complaints(response: Response, status: Optional[str] = Query(None, max_length=20),
                    barangay_id: Optional[int] = None, report_id: Optional[int] = None,
                    page: PageParams = Depends(), db: Session = Depends(get_db),
                    user=Depends(require_role(*CSWS))):
    from core.m10_beneficiary_distribution.models import BeneficiaryHousehold
    q = db.query(BeneficiaryComplaint).join(
        BeneficiaryHousehold, BeneficiaryHousehold.household_id == BeneficiaryComplaint.household_id)
    if status:
        q = q.filter(BeneficiaryComplaint.status == status)
    if barangay_id is not None:
        q = q.filter(BeneficiaryHousehold.barangay_id == barangay_id)
    if report_id is not None:
        q = q.filter(BeneficiaryHousehold.report_id == report_id)
    rows, total = paginate_query(q, page, BeneficiaryComplaint.created_at.desc(),
                                 BeneficiaryComplaint.complaint_id.desc())
    set_total_header(response, page, total)
    return lookup.complaint_views(db, rows)


@complaint_router.post("/{complaint_id}/resolve")
def resolve_complaint(complaint_id: int, payload: ResolveIn, background: BackgroundTasks,
                      db: Session = Depends(get_db), user=Depends(require_role(*CSWS))):
    from core.m4_donation_management.donation_expiry import now_utc
    from core.shared.audit import log_action
    c = (db.query(BeneficiaryComplaint).filter(BeneficiaryComplaint.complaint_id == complaint_id)
         .with_for_update().populate_existing().first())
    if c is None:
        raise HTTPException(status_code=404, detail="Complaint not found")
    if c.status == "Resolved":
        raise HTTPException(status_code=409, detail="This complaint is already resolved.")
    c.status = "Resolved"
    c.resolution_note = payload.resolution_note
    c.resolved_at = now_utc()
    c.resolved_by_user_id = user.user_id
    db.flush()
    log_action(db, user, "RESOLVE COMPLAINT", "beneficiary_complaints", c.complaint_id,
               old={"status": "Open"}, new={"status": "Resolved"})
    lookup.answered(db, c)
    db.commit()
    messages.after_commit(db, background)
    db.refresh(c)
    return lookup.complaint_views(db, [c])[0]
