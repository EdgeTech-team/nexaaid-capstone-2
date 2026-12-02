"""Module 10: "Check my relief status" and "Report a problem" (no account).

A family proves who it is with its reference number and the phone number it
registered with, or the 6-digit lookup PIN a walk-in without a phone got.
Every failure (unknown or malformed reference, wrong or malformed phone,
wrong PIN) gets the same 404 and counts as a wrong try: 5 in 15 minutes for
one reference lock it (429), using the login counter of
core/m1_user_management/auth.py (F-02 / F-17). The status lookup and the
complaint form share that count.

The answer is about this household only: never another family's name,
phone or reference (a merged duplicate's reason is reworded so the kept
record's reference does not show).
"""
from fastapi import HTTPException
from sqlalchemy.orm import Session

from core.m1_user_management.auth import _check_login_cooldown, _record_login_failure
from core.m4_donation_management.physical_donation_schema import normalize_ph_mobile
from core.m8_delivery_tracking.delivery_views import report_labels
from core.m10_beneficiary_distribution import distributions as dist
from core.m10_beneficiary_distribution import households as hh
from core.m10_beneficiary_distribution import notices
from core.m10_beneficiary_distribution.models import (
    BeneficiaryComplaint, BeneficiaryHousehold, BeneficiaryRelease,
)
from core.reference_data.barangay_model import Barangay

FAILED = "We could not find a registration with that reference number and phone number or PIN."
DUPLICATE_REASON = ("This registration was a duplicate of another registration of your household, "
                    "which is the one kept. Contact your barangay if this is wrong.")


def max_open_complaints() -> int:
    """BENEFICIARY_MAX_OPEN_COMPLAINTS (default 3) open complaints per household."""
    import os
    try:
        value = int(os.getenv("BENEFICIARY_MAX_OPEN_COMPLAINTS", 3))
    except ValueError:
        return 3
    return value if value > 0 else 3


def _key(reference: str) -> str:
    return f"beneficiary-lookup:{(reference or '').strip().upper()[:40]}"


def _phone(raw):
    try:
        return normalize_ph_mobile(raw)
    except ValueError:
        return None


def identify(db: Session, proof) -> BeneficiaryHousehold:
    key = _key(proof.reference_no)
    _check_login_cooldown(key, "relief status")
    h = hh.by_reference(db, proof.reference_no)
    if proof.phone is not None:
        phone = _phone(proof.phone)
        ok = h is not None and phone is not None and h.phone == phone
    else:
        ok = h is not None and hh.pin_matches(h.lookup_pin_hash, proof.pin)
    if not ok:
        _record_login_failure(key)
        raise HTTPException(status_code=404, detail=FAILED)
    return h


def status(db: Session, h: BeneficiaryHousehold) -> dict:
    releases = (db.query(BeneficiaryRelease)
                .filter(BeneficiaryRelease.household_id == h.household_id,
                        BeneficiaryRelease.voided_at.is_(None))
                .order_by(BeneficiaryRelease.released_at, BeneficiaryRelease.release_id).all())
    views = dist.release_views(db, releases)
    complaints = (db.query(BeneficiaryComplaint)
                  .filter(BeneficiaryComplaint.household_id == h.household_id)
                  .order_by(BeneficiaryComplaint.complaint_id).all())
    reason = None
    if h.status == "Rejected":
        reason = DUPLICATE_REASON if h.duplicate_of_household_id else h.rejection_reason
    b = db.get(Barangay, h.barangay_id)
    return {
        "reference_no": h.reference_no,
        # The family's QR (its reference only), to save as an image.
        "qr_image_base64": hh.qr_b64(h.reference_no),
        "status": h.status,
        "rejection_reason": reason,
        "registered_at": h.created_at,
        "report_label": report_labels(db, [h.report_id]).get(h.report_id),
        "barangay_name": b.barangay_name if b else None,
        "releases": [{
            "release_no": v["release_no"],
            "released_at": v["released_at"],
            "items": [{"item_name": i["item_name"], "unit": i["unit"], "quantity": i["quantity"]}
                      for i in v["items"]],
            "receiver_name": v["receiver_name"],
            "recorded_by": v["released_by"],
        } for v in views],
        "complaints": [{"reference_no": c.reference_no, "complaint_type": c.complaint_type,
                        "status": c.status, "created_at": c.created_at,
                        "resolution_note": c.resolution_note} for c in complaints],
    }


def complain(db: Session, h: BeneficiaryHousehold, p) -> BeneficiaryComplaint:
    open_count = db.query(BeneficiaryComplaint).filter(
        BeneficiaryComplaint.household_id == h.household_id,
        BeneficiaryComplaint.status == "Open").count()
    cap = max_open_complaints()
    if open_count >= cap:
        raise HTTPException(
            status_code=429,
            detail=(f"You already have {cap} open complaint{'s' if cap != 1 else ''}. "
                    "CSWS Main Office is reviewing them; you'll see the answer here. "
                    "For urgent concerns, contact the CSWS office."),
        )
    c = BeneficiaryComplaint(household_id=h.household_id, complaint_type=p.complaint_type,
                             note=p.note, status="Open")
    db.add(c)
    db.flush()
    db.refresh(c)
    notices.complaint_received(db, c, h)
    return c


# ---------------------------------------------------------------------------
# CSWS Main Office
# ---------------------------------------------------------------------------
def complaint_views(db: Session, rows) -> list:
    rows = list(rows)
    homes = {h.household_id: h for h in db.query(BeneficiaryHousehold).filter(
        BeneficiaryHousehold.household_id.in_({c.household_id for c in rows} or {-1}))}
    views = {v["household_id"]: v for v in hh.views(db, homes.values())}
    people = dist._people(db, {c.resolved_by_user_id for c in rows})
    out = []
    for c in rows:
        v = views.get(c.household_id, {})
        out.append({
            "complaint_id": c.complaint_id,
            "reference_no": c.reference_no,
            "complaint_type": c.complaint_type,
            "note": c.note,
            "status": c.status,
            "created_at": c.created_at,
            "resolution_note": c.resolution_note,
            "resolved_at": c.resolved_at,
            "resolved_by": people.get(c.resolved_by_user_id),
            "household": {k: v.get(k) for k in (
                "household_id", "reference_no", "first_name", "family_name", "phone", "status",
                "barangay_id", "barangay_name", "sitio_name", "report_id", "report_label")},
        })
    return out
