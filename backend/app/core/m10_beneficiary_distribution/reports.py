"""Module 10: the distribution report, CSWS Main Office review, resume, returns.

Status flow
-----------
Ongoing --submit--> Submitted --review--> Accepted
                        ^          \\----> Needs clarification --submit--^
Accepted + "Held for next round" + stock left --resume--> Ongoing

Releases, voids, the family pack and walk-ins only while Ongoing. Needs
clarification changes only the remarks, the leftover choice and the proof
photo (phase 2 review, item 4).

Leftovers
---------
Held for next round  the barangay keeps them; after Accepted it may resume.
Return to CSWS       a Pending return holds the per-item balance (it leaves
                     the barangay's balance at once). CSWS Main Office
                     confirms it AFTER accepting the report, with what it
                     counted (a reason when different); only then are the
                     goods added back to the report's inventory through m5's
                     add_to_stock (row lock, F-06). Changing the choice before
                     acceptance cancels the pending return. Until confirmed,
                     everything shows "Return pending".
"""
from typing import Optional

from fastapi import HTTPException
from sqlalchemy import func
from sqlalchemy.orm import Session

from core.m4_donation_management.donation_expiry import now_utc
from core.m5_inventory.inventory import add_to_stock
from core.m10_beneficiary_distribution import distributions as dist
from core.m10_beneficiary_distribution import households as hh
from core.m10_beneficiary_distribution import notices
from core.m10_beneficiary_distribution.models import (
    BeneficiaryHousehold, BeneficiaryRelease, Distribution, DistributionReturn,
    DistributionReturnItem,
)
from core.shared.audit import log_action
from core.shared.upload_model import Upload, UploadBlob
from core.shared.uploads import LABEL, PURPOSES, sniff

RETURN_ENTITY = "distribution_returns"
RETURN_LABELS = {"Pending": "Return pending", "Confirmed": "Returned", "Cancelled": "Return cancelled"}


# ---------------------------------------------------------------------------
# Returns
# ---------------------------------------------------------------------------
def pending_return(db: Session, distribution_id: int) -> Optional[DistributionReturn]:
    return (db.query(DistributionReturn)
            .filter(DistributionReturn.distribution_id == distribution_id,
                    DistributionReturn.status == "Pending").first())


def latest_return(db: Session, distribution_id: int) -> Optional[DistributionReturn]:
    """The return the report shows: the pending one, else the newest confirmed."""
    return (pending_return(db, distribution_id)
            or db.query(DistributionReturn)
            .filter(DistributionReturn.distribution_id == distribution_id,
                    DistributionReturn.status == "Confirmed")
            .order_by(DistributionReturn.return_id.desc()).first())


def return_view(db: Session, r: Optional[DistributionReturn]) -> Optional[dict]:
    if r is None:
        return None
    items = dist._items(db, {i.item_id for i in r.items})
    people = dist._people(db, [r.confirmed_by_user_id])
    return {
        "return_id": r.return_id,
        "distribution_id": r.distribution_id,
        "report_id": r.report_id,
        "status": r.status,
        "label": RETURN_LABELS[r.status],
        "created_at": r.created_at,
        "confirmed_at": r.confirmed_at,
        "confirmed_by": people.get(r.confirmed_by_user_id),
        "items": [{"item_id": i.item_id,
                   "item_name": items[i.item_id].item_name if i.item_id in items else None,
                   "unit": items[i.item_id].unit_of_measure if i.item_id in items else None,
                   "expected_quantity": i.expected_quantity,
                   "counted_quantity": i.counted_quantity,
                   "discrepancy_reason": i.discrepancy_reason} for i in r.items],
    }


def confirm_return(db: Session, user, return_id: int, counts) -> DistributionReturn:
    r = (db.query(DistributionReturn).filter(DistributionReturn.return_id == return_id)
         .with_for_update().populate_existing().first())       # one confirmation at a time
    if r is None:
        raise HTTPException(status_code=404, detail="Return not found")
    if r.status != "Pending":
        raise HTTPException(status_code=409, detail=f"This return is already {r.status.lower()}.")
    if r.distribution.status != "Accepted":
        raise HTTPException(status_code=409,
                            detail="Accept the distribution report first, then confirm the returned goods.")
    lines = {i.item_id: i for i in r.items}
    if {c.item_id for c in counts} != set(lines):
        raise HTTPException(status_code=422, detail="Count every returned item once.")
    for c in counts:
        if c.counted_quantity != lines[c.item_id].expected_quantity and not c.reason:
            raise HTTPException(status_code=422,
                                detail="Give a reason for every item counted differently from what was sent back.")
    added = {}
    for c in sorted(counts, key=lambda c: c.item_id):          # F-06: same lock order everywhere
        line = lines[c.item_id]
        line.counted_quantity = c.counted_quantity
        line.discrepancy_reason = c.reason if c.counted_quantity != line.expected_quantity else None
        if c.counted_quantity > 0:
            add_to_stock(db, c.item_id, r.report_id, c.counted_quantity)
        added[str(c.item_id)] = c.counted_quantity
    r.status = "Confirmed"
    r.confirmed_at = now_utc()
    r.confirmed_by_user_id = user.user_id
    db.flush()
    log_action(db, user, "CONFIRM RETURN", RETURN_ENTITY, r.return_id,
               old={"status": "Pending"},
               new={"status": "Confirmed", "distribution_id": r.distribution_id,
                    "report_id": r.report_id, "added_to_inventory": added,
                    "expected": {str(i): l.expected_quantity for i, l in lines.items()}})
    notices.return_confirmed(db, r.distribution)
    return r


def _leftover(db: Session, d: Distribution, current: Optional[DistributionReturn]) -> dict:
    """item_id -> what is left over, counting a pending return as still the
    barangay's (the choice is being made again)."""
    left = dist.balance(db, d)
    for line in (current.items if current is not None else ()):
        left[line.item_id] = left.get(line.item_id, 0) + line.expected_quantity
    return {i: q for i, q in left.items() if q > 0}


def _cancel(db: Session, user, r: DistributionReturn) -> None:
    r.status = "Cancelled"
    r.cancelled_at = now_utc()
    db.flush()
    log_action(db, user, "CANCEL RETURN", RETURN_ENTITY, r.return_id,
               old={"status": "Pending"}, new={"status": "Cancelled"})


def _set_return(db: Session, user, d: Distribution, left: dict,
                current: Optional[DistributionReturn]) -> None:
    """Make the pending return match the leftover choice: keep, replace or
    create it for "Return to CSWS" with stock left; cancel it otherwise."""
    wanted = d.leftover_action == "Return to CSWS" and bool(left)
    if current is not None:
        same = {i.item_id: i.expected_quantity for i in current.items} == left
        if wanted and same:
            return
        _cancel(db, user, current)
    if not wanted:
        return
    r = DistributionReturn(distribution_id=d.distribution_id, report_id=d.report_id, status="Pending",
                           created_by_user_id=user.user_id, created_at=now_utc())
    r.items = [DistributionReturnItem(item_id=i, expected_quantity=q) for i, q in sorted(left.items())]
    db.add(r)
    db.flush()
    log_action(db, user, "RECORD RETURN", RETURN_ENTITY, r.return_id,
               new={"distribution_id": d.distribution_id, "items": {str(i): q for i, q in left.items()}})


# ---------------------------------------------------------------------------
# The report
# ---------------------------------------------------------------------------
def report(db: Session, d: Distribution) -> dict:
    base = dist.view(db, d)
    live = (db.query(BeneficiaryRelease)
            .filter(BeneficiaryRelease.distribution_id == d.distribution_id).all())
    kept = [r for r in live if r.voided_at is None]
    voided = [r for r in live if r.voided_at is not None]
    served = {r.household_id for r in kept}
    refs = {h.household_id: h.reference_no for h in db.query(BeneficiaryHousehold).filter(
        BeneficiaryHousehold.household_id.in_({r.household_id for r in live} or {-1}))}
    waiting = (db.query(BeneficiaryHousehold)
               .filter(BeneficiaryHousehold.report_id == d.report_id,
                       BeneficiaryHousehold.barangay_id == d.barangay_id,
                       BeneficiaryHousehold.status == "Verified")
               .order_by(BeneficiaryHousehold.family_name_norm, BeneficiaryHousehold.first_name_norm,
                         BeneficiaryHousehold.household_id).all())
    not_served = [h for h in waiting if h.household_id not in served]
    sitio_rows = {v["household_id"]: v for v in hh.views(db, not_served)}
    walk_ins = (db.query(func.count(BeneficiaryHousehold.household_id))
                .filter(BeneficiaryHousehold.registered_distribution_id == d.distribution_id).scalar() or 0)
    people = dist._people(db, [d.submitted_by_user_id, d.reviewed_by_user_id])
    return {
        **{k: base[k] for k in ("distribution_id", "delivery_id", "report_id", "report_label",
                                "barangay_id", "barangay_name", "status", "started_at",
                                "families_served", "affected_families", "registered", "verified")},
        "items": base["stock"],
        "leftover_total": sum(max(s["balance"], 0) for s in base["stock"]),
        "walk_ins": walk_ins,
        "proxies": sum(1 for r in kept if r.receiver_type != "Head"),
        "overrides": [{"release_no": r.release_no, "household_reference_no": refs.get(r.household_id),
                       "reason": r.override_reason, "released_at": r.released_at}
                      for r in kept if r.is_override],
        "void_count": len(voided),
        "voids": [{"release_no": r.release_no, "household_reference_no": refs.get(r.household_id),
                   "reason": r.void_reason, "voided_at": r.voided_at} for r in voided],
        "not_served": [{"household_id": h.household_id, "reference_no": h.reference_no,
                        "first_name": h.first_name, "family_name": h.family_name,
                        "sitio_name": sitio_rows[h.household_id]["sitio_name"]} for h in not_served],
        "remarks": d.remarks,
        "has_proof_photo": d.proof_photo_file_id is not None,
        "leftover_action": d.leftover_action,
        "submitted_at": d.submitted_at,
        "submitted_by": people.get(d.submitted_by_user_id),
        "reviewed_at": d.reviewed_at,
        "reviewed_by": people.get(d.reviewed_by_user_id),
        "review_note": d.review_note,
        "return": return_view(db, latest_return(db, d.distribution_id)),
    }


# ---------------------------------------------------------------------------
# Submit, review, resume
# ---------------------------------------------------------------------------
def _proof_photo(db: Session, d: Distribution, file_id: str, user) -> str:
    if file_id == d.proof_photo_file_id:
        return file_id                                   # the same photo as before
    up = db.query(Upload).filter(Upload.file_id == file_id).first()
    again = "Please take the photo again."
    if up is None or up.purpose != "distribution_proof" or up.owner_user_id != user.user_id:
        raise HTTPException(status_code=422, detail=f"The proof photo was not found. {again}")
    blob = db.get(UploadBlob, up.upload_id)
    if blob is None or sniff(blob.data) not in PURPOSES["distribution_proof"].types:
        kinds = " or ".join(sorted(LABEL[t] for t in PURPOSES["distribution_proof"].types))
        raise HTTPException(status_code=422, detail=f"The proof photo must be a {kinds} image. {again}")
    used = db.query(Distribution.distribution_id).filter(
        Distribution.proof_photo_file_id == file_id,
        Distribution.distribution_id != d.distribution_id).first()
    if used is not None:
        raise HTTPException(status_code=422, detail=f"This photo was already used for another report. {again}")
    return file_id


def submit(db: Session, user, d: Distribution, p) -> None:
    if d.status not in ("Ongoing", "Needs clarification"):
        raise HTTPException(status_code=409, detail=f"This distribution is {d.status}; it cannot be submitted now.")
    current = pending_return(db, d.distribution_id)
    left = _leftover(db, d, current)
    if left and p.leftover_action is None:
        raise HTTPException(status_code=422,
                            detail="Stock is left over. Choose \"Held for next round\" or \"Return to CSWS\".")
    old = d.status
    d.remarks = p.remarks
    if p.proof_photo_file_id:
        d.proof_photo_file_id = _proof_photo(db, d, p.proof_photo_file_id, user)
    d.leftover_action = p.leftover_action if left else None
    _set_return(db, user, d, left, current)
    d.status = "Submitted"
    d.submitted_at = now_utc()
    d.submitted_by_user_id = user.user_id
    db.flush()
    log_action(db, user, "SUBMIT DISTRIBUTION", dist.DIST_ENTITY, d.distribution_id,
               old={"status": old},
               new={"status": "Submitted", "leftover_action": d.leftover_action,
                    "families_served": dist.families_served(db, d.distribution_id)})
    notices.distribution_submitted(db, d)


def review(db: Session, user, d: Distribution, p) -> None:
    if d.status != "Submitted":
        raise HTTPException(status_code=409, detail=f"Only a submitted report can be reviewed (this one is {d.status}).")
    if p.decision == "Needs clarification" and not p.note:
        raise HTTPException(status_code=422, detail="Tell the barangay what needs clarification.")
    d.status = p.decision
    d.review_note = p.note
    d.reviewed_at = now_utc()
    d.reviewed_by_user_id = user.user_id
    db.flush()
    log_action(db, user, "REVIEW DISTRIBUTION", dist.DIST_ENTITY, d.distribution_id,
               old={"status": "Submitted"}, new={"status": d.status, "note": p.note})
    notices.distribution_reviewed(db, d)


def resume(db: Session, user, d: Distribution) -> None:
    if d.status != "Accepted" or d.leftover_action != "Held for next round":
        raise HTTPException(
            status_code=409,
            detail="Only an accepted distribution whose leftover is held for the next round can resume.",
        )
    if sum(q for q in dist.balance(db, d).values() if q > 0) == 0:
        raise HTTPException(status_code=409, detail="Nothing is left to hand out.")
    d.status = "Ongoing"
    d.leftover_action = None
    db.flush()
    log_action(db, user, "RESUME DISTRIBUTION", dist.DIST_ENTITY, d.distribution_id,
               old={"status": "Accepted", "leftover_action": "Held for next round"},
               new={"status": "Ongoing"})
    notices.distribution_resumed(db, d)
