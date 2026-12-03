"""Module 10: distributions (one per Confirmed delivery) and releases to families.

The stock rule (HARD RULE)
--------------------------
For every item of a distribution:

    released = sum(beneficiary_release_items.quantity) over releases not voided
    received = sum over the delivery's lines of what the barangay counted
               (receipt_items.received_quantity; the sent quantity for an
               old receipt saved before counting started)
    released <= received, always

Concurrency: every release and void first locks the distribution row
(SELECT ... FOR UPDATE, as m5's lock_stock_row does for a report's stock,
F-06) and only then adds up what was released. Two reps releasing the last
sack at the same moment run one after the other; the second sees the first
one's release and is refused. Lock order everywhere: distribution, then
household.

Once per family per day
-----------------------
A family that already received goods today (Philippine calendar day, UTC+8,
from ANY delivery) gets 409 with who received them, when, and who recorded
it. The rep may "give again" with a written reason (is_override) and a
photo. The partial unique index uq_beneficiary_releases_daily (household,
release_day) backs this up in the database.

Cancel a release (the code says "void"): the same calendar day, reason
required, while the distribution is Ongoing. The row stays; the quantities
count as available again because cancelled releases are left out of
"released". The family gets a text message about it.

Proof: the receiver signs; a photo is also required when someone other
than the head or a listed claimant receives, and when goods are given
again. Every release texts the family (messages.py).

Retries: a release carries the app's client_ref; sending it again (bad
connection) returns the release already saved instead of a second one.
"""
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace
from typing import Optional

from fastapi import HTTPException
from fastapi.encoders import jsonable_encoder
from sqlalchemy import func, or_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from core.m1_user_management.auth import barangay_scope
from core.m1_user_management.user_rbac_model import User
from core.m2_disaster_reporting.report_model import DisasterReport
from core.m4_donation_management.donation_expiry import now_utc, utc
from core.m8_delivery_tracking.delivery_model import Delivery
from core.m8_delivery_tracking.delivery_views import report_labels
from core.m10_beneficiary_distribution import households as hh
from core.m10_beneficiary_distribution import messages
from core.m10_beneficiary_distribution.models import (
    BeneficiaryClaimant, BeneficiaryHousehold, BeneficiaryRelease, BeneficiaryReleaseItem,
    Distribution, DistributionPackItem, DistributionReturn, DistributionReturnItem,
)
from core.reference_data.barangay_model import Barangay
from core.reference_data.item_model import Item
from core.shared.audit import log_action
from core.shared.upload_model import Upload, UploadBlob
from core.shared.uploads import LABEL, PURPOSES, sniff

PH_TIME = timezone(timedelta(hours=8))


def ph_today() -> date:
    """Today in the Philippines: the day of the once-a-day rule."""
    return datetime.now(PH_TIME).date()


def ph_day(moment: datetime) -> date:
    return utc(moment).astimezone(PH_TIME).date()
RELEASE_ENTITY = "beneficiary_releases"
DIST_ENTITY = "distributions"
NOT_FOUND = "Distribution not found"


# ---------------------------------------------------------------------------
# Loading, with the barangay scope
# ---------------------------------------------------------------------------
def scoped(db: Session, user, distribution_id: int, lock: bool = False) -> Distribution:
    q = db.query(Distribution).filter(Distribution.distribution_id == distribution_id)
    if lock:
        q = q.with_for_update().populate_existing()
    d = q.first()
    own = barangay_scope(user)
    if d is None or (own is not None and d.barangay_id != own):
        raise HTTPException(status_code=404, detail=NOT_FOUND)
    return d


def _ongoing(d: Distribution, what: str) -> None:
    if d.status != "Ongoing":
        raise HTTPException(status_code=409,
                            detail=f"This distribution is {d.status}; {what} only while it is Ongoing.")


# ---------------------------------------------------------------------------
# Stock
# ---------------------------------------------------------------------------
def received(db: Session, delivery: Delivery) -> dict:
    """item_id -> what the barangay counted for this delivery."""
    out = defaultdict(int)
    for line in delivery.items:
        got = line.receipt_item.received_quantity if line.receipt_item is not None else line.quantity
        out[line.item_id] += got
    return dict(out)


def released(db: Session, distribution_id: int) -> dict:
    """item_id -> what releases not voided gave out."""
    rows = (db.query(BeneficiaryReleaseItem.item_id, func.sum(BeneficiaryReleaseItem.quantity))
            .join(BeneficiaryRelease, BeneficiaryRelease.release_id == BeneficiaryReleaseItem.release_id)
            .filter(BeneficiaryRelease.distribution_id == distribution_id,
                    BeneficiaryRelease.voided_at.is_(None))
            .group_by(BeneficiaryReleaseItem.item_id).all())
    return {i: int(q or 0) for i, q in rows}


def returned(db: Session, distribution_id: int) -> dict:
    """item_id -> leftover sent back to CSWS (pending or confirmed returns;
    a cancelled one does not count). It leaves the barangay's balance as
    soon as the report says "Return to CSWS"."""
    rows = (db.query(DistributionReturnItem.item_id, func.sum(DistributionReturnItem.expected_quantity))
            .join(DistributionReturn, DistributionReturn.return_id == DistributionReturnItem.return_id)
            .filter(DistributionReturn.distribution_id == distribution_id,
                    DistributionReturn.status != "Cancelled")
            .group_by(DistributionReturnItem.item_id).all())
    return {i: int(q or 0) for i, q in rows}


def balance(db: Session, d: Distribution) -> dict:
    """item_id -> what the barangay still holds from this delivery."""
    got, out, back = received(db, d.delivery), released(db, d.distribution_id), returned(db, d.distribution_id)
    return {i: got[i] - out.get(i, 0) - back.get(i, 0) for i in got}


def _items(db: Session, ids) -> dict:
    ids = set(ids)
    return {i.item_id: i for i in db.query(Item).filter(Item.item_id.in_(ids or {-1})).all()}


def families_served(db: Session, distribution_id: int) -> int:
    return (db.query(func.count(func.distinct(BeneficiaryRelease.household_id)))
            .filter(BeneficiaryRelease.distribution_id == distribution_id,
                    BeneficiaryRelease.voided_at.is_(None)).scalar() or 0)


def view(db: Session, d: Distribution) -> dict:
    return views(db, [d])[0]


def views(db: Session, rows) -> list:
    """Each distribution with its stock, pack and counts, in a fixed number
    of queries for the whole page (not several per row)."""
    from core.m8_delivery_tracking.delivery_model import DeliveryItem, ReceiptItem
    rows = list(rows)
    if not rows:
        return []
    dist_ids = [d.distribution_id for d in rows]
    got = defaultdict(lambda: defaultdict(int))                # delivery_id -> item -> counted
    for delivery_id, item_id, sent, counted in (
            db.query(DeliveryItem.delivery_id, DeliveryItem.item_id, DeliveryItem.quantity,
                     ReceiptItem.received_quantity)
            .outerjoin(ReceiptItem, ReceiptItem.delivery_item_id == DeliveryItem.delivery_item_id)
            .filter(DeliveryItem.delivery_id.in_({d.delivery_id for d in rows}))):
        got[delivery_id][item_id] += counted if counted is not None else sent
    out_q = defaultdict(dict)
    for did, item_id, q in (
            db.query(BeneficiaryRelease.distribution_id, BeneficiaryReleaseItem.item_id,
                     func.sum(BeneficiaryReleaseItem.quantity))
            .join(BeneficiaryRelease, BeneficiaryRelease.release_id == BeneficiaryReleaseItem.release_id)
            .filter(BeneficiaryRelease.distribution_id.in_(dist_ids), BeneficiaryRelease.voided_at.is_(None))
            .group_by(BeneficiaryRelease.distribution_id, BeneficiaryReleaseItem.item_id)):
        out_q[did][item_id] = int(q or 0)
    back_q = defaultdict(dict)
    for did, item_id, q in (
            db.query(DistributionReturn.distribution_id, DistributionReturnItem.item_id,
                     func.sum(DistributionReturnItem.expected_quantity))
            .join(DistributionReturn, DistributionReturn.return_id == DistributionReturnItem.return_id)
            .filter(DistributionReturn.distribution_id.in_(dist_ids), DistributionReturn.status != "Cancelled")
            .group_by(DistributionReturn.distribution_id, DistributionReturnItem.item_id)):
        back_q[did][item_id] = int(q or 0)
    served = dict(db.query(BeneficiaryRelease.distribution_id,
                           func.count(func.distinct(BeneficiaryRelease.household_id)))
                  .filter(BeneficiaryRelease.distribution_id.in_(dist_ids),
                          BeneficiaryRelease.voided_at.is_(None))
                  .group_by(BeneficiaryRelease.distribution_id).all())
    tally = defaultdict(dict)
    for rid, bid, st, n in (db.query(BeneficiaryHousehold.report_id, BeneficiaryHousehold.barangay_id,
                                     BeneficiaryHousehold.status, func.count())
                            .filter(BeneficiaryHousehold.report_id.in_({d.report_id for d in rows}))
                            .group_by(BeneficiaryHousehold.report_id, BeneficiaryHousehold.barangay_id,
                                      BeneficiaryHousehold.status)):
        tally[(rid, bid)][st] = n
    pack_rows = defaultdict(list)
    for p in db.query(DistributionPackItem).filter(DistributionPackItem.distribution_id.in_(dist_ids))             .order_by(DistributionPackItem.item_id):
        pack_rows[p.distribution_id].append(p)
    item_ids = {i for d in rows for i in got[d.delivery_id]} | {p.item_id for ps in pack_rows.values() for p in ps}
    items = _items(db, item_ids)
    labels = report_labels(db, {d.report_id for d in rows})
    reports = {r.report_id: r for r in db.query(DisasterReport)
               .filter(DisasterReport.report_id.in_({d.report_id for d in rows}))}
    brgys = {b.barangay_id: b.barangay_name for b in db.query(Barangay)
             .filter(Barangay.barangay_id.in_({d.barangay_id for d in rows}))}

    result = []
    for d in rows:
        received_here, out, back = got[d.delivery_id], out_q[d.distribution_id], back_q[d.distribution_id]
        stock = [{
            "item_id": i,
            "item_name": items[i].item_name if i in items else f"Item #{i}",
            "unit": items[i].unit_of_measure if i in items else None,
            "received": received_here[i],
            "released": out.get(i, 0),
            "returned": back.get(i, 0),
            "balance": received_here[i] - out.get(i, 0) - back.get(i, 0),
        } for i in sorted(received_here)]
        balance = {x["item_id"]: x["balance"] for x in stock}
        pack = [{"item_id": p.item_id,
                 "item_name": items[p.item_id].item_name if p.item_id in items else None,
                 "unit": items[p.item_id].unit_of_measure if p.item_id in items else None,
                 "quantity": p.quantity,
                 "large_quantity": p.large_quantity} for p in pack_rows[d.distribution_id]]
        estimate = (min(max(balance.get(p["item_id"], 0), 0) // p["quantity"] for p in pack)
                    if pack else None)
        t = tally[(d.report_id, d.barangay_id)]
        report = reports.get(d.report_id)
        result.append({
            "distribution_id": d.distribution_id,
            "delivery_id": d.delivery_id,
            "report_id": d.report_id,
            "report_label": labels.get(d.report_id),
            "barangay_id": d.barangay_id,
            "barangay_name": brgys.get(d.barangay_id),
            "status": d.status,
            "started_at": d.started_at,
            "stock": stock,
            "pack": pack,
            "large_family_from": d.large_family_from,
            "families_covered_estimate": estimate,
            "families_served": int(served.get(d.distribution_id, 0)),
            "registered": t.get("Pending", 0) + t.get("Verified", 0),
            "verified": t.get("Verified", 0),
            "affected_families": report.affected_families if report else None,
            "leftover_action": d.leftover_action,
            "hold_until": d.hold_until,
        })
    return result


# ---------------------------------------------------------------------------
# Start, pack
# ---------------------------------------------------------------------------
def start(db: Session, user, delivery_id: int) -> Distribution:
    delivery = db.get(Delivery, delivery_id)
    own = barangay_scope(user)
    if delivery is None or (own is not None and delivery.destination_barangay_id != own):
        raise HTTPException(status_code=404, detail="Delivery not found")
    if delivery.status != "Confirmed" or delivery.receipt is None:
        raise HTTPException(
            status_code=409,
            detail="A distribution can start only after the barangay confirmed receiving the delivery.",
        )
    existing = db.query(Distribution).filter(Distribution.delivery_id == delivery_id).first()
    if existing is not None:
        raise HTTPException(
            status_code=409,
            detail=f"Distribution #{existing.distribution_id} already started for this delivery.",
        )
    d = Distribution(delivery_id=delivery_id, report_id=delivery.report_id,
                     barangay_id=delivery.destination_barangay_id, status="Ongoing",
                     started_by_user_id=user.user_id, started_at=now_utc())
    db.add(d)
    try:
        db.flush()
    except IntegrityError:
        raise HTTPException(status_code=409, detail="A distribution already started for this delivery.")
    log_action(db, user, "START DISTRIBUTION", DIST_ENTITY, d.distribution_id,
               new={"delivery_id": delivery_id, "status": "Ongoing"})
    return d


def set_pack(db: Session, user, d: Distribution, lines, large_family_from=None) -> None:
    """The standard family pack, and optionally a bigger one for families
    of [large_family_from] people or more (large_quantity per item)."""
    _ongoing(d, "the family pack can change")
    stock = received(db, d.delivery)
    for line in lines:
        if line.item_id not in stock:
            raise HTTPException(status_code=422, detail="The family pack can only use items of this delivery.")
    d.pack_items.clear()
    db.flush()
    d.pack_items.extend(DistributionPackItem(item_id=l.item_id, quantity=l.quantity,
                                             large_quantity=getattr(l, "large_quantity", None))
                        for l in lines)
    d.large_family_from = large_family_from
    db.flush()
    log_action(db, user, "SET FAMILY PACK", DIST_ENTITY, d.distribution_id,
               new={"items": {str(l.item_id): l.quantity for l in lines},
                    "large_family_from": large_family_from,
                    "large": {str(l.item_id): getattr(l, "large_quantity", None) for l in lines}})


def pack_for(d: Distribution, h: BeneficiaryHousehold) -> list:
    """The pack this family gets: the bigger one for a big family."""
    big = d.large_family_from is not None and h.member_count >= d.large_family_from
    return [SimpleNamespace(item_id=x.item_id,
                            quantity=(x.large_quantity if big and x.large_quantity else x.quantity))
            for x in d.pack_items]


# ---------------------------------------------------------------------------
# Releases
# ---------------------------------------------------------------------------
def _people(db: Session, ids) -> dict:
    ids = {i for i in ids if i}
    return {u.user_id: f"{u.first_name} {u.last_name}".strip()
            for u in db.query(User).filter(User.user_id.in_(ids or {-1})).all()}


def release_views(db: Session, rows) -> list:
    rows = list(rows)
    items = _items(db, {it.item_id for r in rows for it in r.items})
    people = _people(db, {r.released_by_user_id for r in rows} | {r.voided_by_user_id for r in rows})
    out = []
    for r in rows:
        out.append({
            "release_id": r.release_id,
            "release_no": r.release_no,
            "distribution_id": r.distribution_id,
            "household_id": r.household_id,
            "household_reference_no": r.household.reference_no if r.household else None,
            "receiver_type": r.receiver_type,
            "claimant_id": r.claimant_id,
            "receiver_name": r.receiver_name,
            "receiver_relationship": r.receiver_relationship,
            "items": [{"item_id": it.item_id,
                       "item_name": items[it.item_id].item_name if it.item_id in items else None,
                       "unit": items[it.item_id].unit_of_measure if it.item_id in items else None,
                       "quantity": it.quantity} for it in r.items],
            "has_photo": r.photo_file_id is not None,
            "has_signature": r.signature_file_id is not None,
            "is_override": bool(r.is_override),
            "override_reason": r.override_reason,
            "released_at": r.released_at,
            "released_by": people.get(r.released_by_user_id),
            "voided_at": r.voided_at,
            "voided_by": people.get(r.voided_by_user_id),
            "void_reason": r.void_reason,
        })
    return out


def current_release(db: Session, household_id: int, day: Optional[date] = None) -> Optional[BeneficiaryRelease]:
    """The household's first release of [day] (today) that is not cancelled,
    from any delivery."""
    return (db.query(BeneficiaryRelease)
            .filter(BeneficiaryRelease.household_id == household_id,
                    BeneficiaryRelease.release_day == (day or ph_today()),
                    BeneficiaryRelease.voided_at.is_(None))
            .order_by(BeneficiaryRelease.release_id).first())


def already_received(db: Session, r: BeneficiaryRelease) -> dict:
    return {"release_id": r.release_id, "release_no": r.release_no, "released_at": r.released_at,
            "distribution_id": r.distribution_id,
            "receiver_name": r.receiver_name,
            "released_by": _people(db, [r.released_by_user_id]).get(r.released_by_user_id)}


def block_reason(db: Session, h: BeneficiaryHousehold) -> Optional[str]:
    """Why this household cannot get goods right now, or None."""
    if h.status == "Rejected":
        return f"This household was rejected: {h.rejection_reason}"
    if h.flagged:
        other = db.get(BeneficiaryHousehold, h.possible_duplicate_of_id)
        ref = other.reference_no if other else "another record"
        return (f"This household may be a duplicate of {ref}. Merge it, or mark it "
                "Not a duplicate, first.")
    if h.status == "Pending":
        return "This family is not checked yet. Check (verify) it first; you may do it now."
    if h.anonymized_at is not None:
        return "This record was anonymised after the retention period."
    return None


def _file(db: Session, file_id: Optional[str], purpose: str, user, what: str, again: str) -> Optional[Upload]:
    """The rep's own fresh upload of [purpose] (as m8's _own_file for receipts)."""
    up = db.query(Upload).filter(Upload.file_id == file_id).first() if file_id else None
    if up is None or up.purpose != purpose or up.owner_user_id != user.user_id:
        raise HTTPException(status_code=422, detail=f"The {what} was not found. Please {again}.")
    blob = db.get(UploadBlob, up.upload_id)
    allowed = PURPOSES[purpose].types
    if blob is None or sniff(blob.data) not in allowed:
        kinds = " or ".join(sorted(LABEL[t] for t in allowed))
        raise HTTPException(status_code=422, detail=f"The {what} must be a {kinds} image. Please {again}.")
    used = (db.query(BeneficiaryRelease.release_id)
            .filter(or_(BeneficiaryRelease.signature_file_id == file_id,
                        BeneficiaryRelease.photo_file_id == file_id)).first())
    if used is not None:
        raise HTTPException(status_code=422,
                            detail=f"This {what} was already used for another release. Please {again}.")
    return up


def _receiver(db: Session, h: BeneficiaryHousehold, p) -> tuple:
    if p.receiver_type == "Head":
        return None, f"{h.first_name} {h.family_name}", None
    if p.receiver_type == "Claimant":
        c = db.get(BeneficiaryClaimant, p.claimant_id) if p.claimant_id else None
        if c is None or c.household_id != h.household_id:
            raise HTTPException(status_code=422, detail="Choose one of this household's allowed claimants.")
        return c.claimant_id, c.full_name, c.relationship_to_head
    if not p.receiver_name or not p.receiver_relationship:
        raise HTTPException(status_code=422,
                            detail="Type the receiver's name and relationship to the family head.")
    return None, p.receiver_name, p.receiver_relationship


def _amount(qty: int, unit: Optional[str]) -> str:
    return f"{qty} {unit}".strip() if unit else str(qty)


def _same_request(db: Session, user, distribution_id: int, client_ref: Optional[str]):
    """The release this app request already saved (a retry), or None."""
    if not client_ref:
        return None
    r = db.query(BeneficiaryRelease).filter(BeneficiaryRelease.client_ref == client_ref).first()
    if r is None:
        return None
    if r.distribution_id != distribution_id or r.released_by_user_id != user.user_id:
        raise HTTPException(status_code=409, detail="This request was already used. Start the release again.")
    return r


def record_release(db: Session, user, distribution_id: int, p) -> tuple:
    """Release goods to one household (the core step). Returns (release,
    new?) where new is False for a retry of a release already saved. Does
    not commit."""
    again = _same_request(db, user, distribution_id, getattr(p, "client_ref", None))
    if again is not None:
        return again, False
    d = scoped(db, user, distribution_id, lock=True)          # 1) the lock, before any sum
    again = _same_request(db, user, distribution_id, getattr(p, "client_ref", None))
    if again is not None:                                      # saved while we waited for the lock
        return again, False
    _ongoing(d, "goods can be released")
    h = hh.scoped(db, user, p.household_id)                    # 2) then the household
    if h.report_id != d.report_id:
        raise HTTPException(status_code=422,
                            detail="This family is registered for another disaster report.")
    reason = block_reason(db, h)
    if reason is not None:
        if h.status == "Pending" and not h.flagged and h.anonymized_at is None and p.verify_now:
            hh.verify(db, user, h, p)
        else:
            raise HTTPException(status_code=409, detail=reason)

    prior = current_release(db, h.household_id)
    if prior is not None and p.override_reason is None:
        raise HTTPException(status_code=409, detail=jsonable_encoder({
            "message": ("This family already received goods today. To give again, write the "
                        "reason (for example: a family of 12, approved by the captain)."),
            "already_received": already_received(db, prior),
        }))

    claimant_id, receiver_name, relationship = _receiver(db, h, p)
    if not p.photo_file_id and (p.receiver_type == "Other" or prior is not None):
        raise HTTPException(
            status_code=422,
            detail=("Take a photo of the person receiving: it is needed when someone else "
                    "receives for the family, and when goods are given again."),
        )

    lines = p.items
    if lines is None:
        if not d.pack_items:
            raise HTTPException(status_code=422, detail="Set the family pack, or list the items to release.")
        lines = pack_for(d, h)
    left_by_item = balance(db, d)
    names = _items(db, left_by_item)
    for line in lines:
        if line.item_id not in left_by_item:
            raise HTTPException(status_code=422, detail="Release only items of this delivery.")
    for line in lines:
        left = left_by_item[line.item_id]
        if line.quantity > left:
            item = names.get(line.item_id)
            name = item.item_name if item else f"Item #{line.item_id}"
            unit = item.unit_of_measure if item else None
            detail = (f"No more {name} left in this delivery." if left <= 0 else
                      f"Only {_amount(left, unit)} of {name} left in this delivery.")
            raise HTTPException(status_code=409, detail=detail)

    sig = _file(db, p.signature_file_id, "release_signature", user, "signature", "sign again")
    photo = (_file(db, p.photo_file_id, "release_photo", user, "photo", "take the photo again")
             if p.photo_file_id else None)

    r = BeneficiaryRelease(
        distribution_id=d.distribution_id, household_id=h.household_id,
        receiver_type=p.receiver_type, claimant_id=claimant_id,
        receiver_name=receiver_name, receiver_relationship=relationship,
        signature_file_id=sig.file_id, photo_file_id=photo.file_id if photo else None,
        is_override=prior is not None,
        override_reason=p.override_reason if prior is not None else None,
        released_by_user_id=user.user_id, released_at=now_utc(), release_day=ph_today(),
        client_ref=getattr(p, "client_ref", None),
    )
    r.items = [BeneficiaryReleaseItem(item_id=l.item_id, quantity=l.quantity) for l in lines]
    db.add(r)
    try:
        db.flush()
    except IntegrityError:
        raise HTTPException(status_code=409, detail="This family already received goods today.")
    log_action(db, user, "RELEASE GOODS", RELEASE_ENTITY, r.release_id,
               new={"distribution_id": d.distribution_id, "household_id": h.household_id,
                    "items": {str(l.item_id): l.quantity for l in lines},
                    "receiver_type": p.receiver_type, "is_override": r.is_override,
                    "override_reason": r.override_reason})
    goods = [{"item_name": names[l.item_id].item_name if l.item_id in names else None,
              "unit": names[l.item_id].unit_of_measure if l.item_id in names else None,
              "quantity": l.quantity} for l in lines]
    messages.released(db, h, r.release_no, goods, receiver_name)
    return r, True


def void_release(db: Session, user, release_id: int, reason: str) -> BeneficiaryRelease:
    r = db.get(BeneficiaryRelease, release_id)
    if r is None:
        raise HTTPException(status_code=404, detail="Release not found")
    try:
        d = scoped(db, user, r.distribution_id, lock=True)
    except HTTPException:
        raise HTTPException(status_code=404, detail="Release not found")
    db.refresh(r)
    if r.voided_at is not None:
        raise HTTPException(status_code=409, detail="This release is already cancelled.")
    _ongoing(d, "releases can be cancelled")
    if ph_day(r.released_at) != ph_today():
        raise HTTPException(status_code=409,
                            detail="A release can be cancelled only on the same day it was recorded.")
    r.voided_at = now_utc()
    r.voided_by_user_id = user.user_id
    r.void_reason = reason
    db.flush()
    log_action(db, user, "VOID RELEASE", RELEASE_ENTITY, r.release_id,
               old={"voided": False},
               new={"voided": True, "reason": reason,
                    "items_returned": {str(i.item_id): i.quantity for i in r.items}})
    messages.release_cancelled(db, r.household, r.release_no, reason)
    return r


def release_scoped(db: Session, user, release_id: int) -> BeneficiaryRelease:
    r = db.get(BeneficiaryRelease, release_id)
    own = barangay_scope(user)
    if r is None or (own is not None and r.distribution.barangay_id != own):
        raise HTTPException(status_code=404, detail="Release not found")
    return r


# ---------------------------------------------------------------------------
# Finding a family at the distribution
# ---------------------------------------------------------------------------
def find(db: Session, user, d: Distribution, ref: Optional[str], q: Optional[str],
         sitio_id: Optional[int]) -> list:
    base = db.query(BeneficiaryHousehold).filter(BeneficiaryHousehold.report_id == d.report_id,
                                                 BeneficiaryHousehold.barangay_id == d.barangay_id)
    if ref and ref.strip():
        h = hh.by_reference(db, ref)
        rows = [h] if h is not None and h.report_id == d.report_id and h.barangay_id == d.barangay_id else []
    elif q and len(q.strip()) >= 2:
        like = f"%{hh.norm(q)}%"
        query = base.filter(
            (BeneficiaryHousehold.first_name_norm.like(like))
            | (BeneficiaryHousehold.family_name_norm.like(like))
            | ((BeneficiaryHousehold.first_name_norm + " " + BeneficiaryHousehold.family_name_norm).like(like)))
        if sitio_id is not None:
            query = query.filter(BeneficiaryHousehold.sitio_id == sitio_id)
        rows = query.order_by(BeneficiaryHousehold.household_id.desc()).limit(50).all()
    else:
        raise HTTPException(status_code=422, detail="Scan the QR, type the reference number, or a name.")
    out = []
    for h, v in zip(rows, hh.views(db, rows)):
        prior = current_release(db, h.household_id)
        reason = block_reason(db, h)
        out.append({**v,
                    "can_release": reason is None and prior is None,
                    "block_reason": reason,
                    "already_received": already_received(db, prior) if prior else None,
                    "pack": [{"item_id": x.item_id, "quantity": x.quantity} for x in pack_for(d, h)]})
    # Families who need extra care first (seniors, PWDs, mothers, small children).
    out.sort(key=lambda row: not row["needs_extra_care"])
    return out


# ---------------------------------------------------------------------------
# Walk-in registration
# ---------------------------------------------------------------------------
def walk_in(db: Session, user, d: Distribution, p) -> tuple:
    """A family not registered yet: same duplicate checks, verified by the rep
    at once (unless it looks like a duplicate) after the two checks. Never
    rate-limited. Returns (household, PIN or None); the PIN is shown once.
    A retry with the same client_ref returns the household already saved
    (with a NEW PIN when it has no phone: the first answer never arrived)."""
    if not (p.identity_checked and p.lives_in_area):
        raise HTTPException(status_code=422, detail=hh.CHECKS_NEEDED)
    if p.client_ref:
        h = db.query(BeneficiaryHousehold).filter(BeneficiaryHousehold.client_ref == p.client_ref).first()
        if h is not None:
            if h.registered_distribution_id != d.distribution_id:
                raise HTTPException(status_code=409, detail="This request was already used. Start again.")
            pin = None
            if h.phone is None and h.anonymized_at is None:
                pin = hh.new_pin()
                h.lookup_pin_hash = hh.pin_hash(pin)
                db.flush()
            return h, pin
    _ongoing(d, "walk-ins can be registered")
    if hh.is_closed(db, d.report_id):
        raise HTTPException(status_code=409,
                            detail="The beneficiary list for this report is closed. Ask CSWS Main Office to reopen it.")
    hh.check_sitio(db, d.barangay_id, p.sitio_id)
    photo = hh.claim_id_photo(db, p.id_photo, user) if p.id_photo is not None else None
    pin = None if p.phone else hh.new_pin()
    data = SimpleNamespace(report_id=d.report_id, barangay_id=d.barangay_id, sitio_id=p.sitio_id,
                           first_name=p.first_name, family_name=p.family_name,
                           member_count=p.member_count, claimants=p.claimants,
                           senior_count=p.senior_count, pwd_count=p.pwd_count,
                           pregnant_lactating_count=p.pregnant_lactating_count,
                           child_under5_count=p.child_under5_count,
                           id_number=p.id_number, no_id_reason=p.no_id_reason,
                           client_ref=p.client_ref)
    h = hh.create_household(db, data, photo, phone=p.phone,
                            pin_hash=hh.pin_hash(pin) if pin else None, walk_in_by=user)
    h.registered_distribution_id = d.distribution_id
    if not h.flagged:
        h.status = "Verified"
        h.verified_at = now_utc()
        h.verified_by_user_id = user.user_id
    db.flush()
    log_action(db, user, "REGISTER WALK-IN", hh.ENTITY, h.household_id,
               new={"distribution_id": d.distribution_id, "status": h.status,
                    "has_phone": p.phone is not None, "flagged": h.flagged,
                    "has_id_photo": photo is not None, "identity_checked": True,
                    "lives_in_area": True})
    if p.phone:
        messages.registered(db, h)
    return h, pin
