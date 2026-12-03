"""Module 10: transparency figures (counts only, never names).

families served (report) = distinct households with at least one release
                           that is not voided, in any distribution of that
                           report. An override or a second delivery never
                           counts a family twice.

Used by the barangay dashboard, the CSWS Main Office dashboard (per
barangay and per disaster event), the CSWS Disaster Unit (GET
/dashboard/beneficiaries), the public report and stats, and the donor's
My giving ("A delivery carrying your donation reached N families in X").
"""
from collections import defaultdict
from typing import Iterable, Optional

from sqlalchemy import func
from sqlalchemy.orm import Session

from core.m2_disaster_reporting.report_model import DisasterReport
from core.m8_delivery_tracking.delivery_model import DeliveryAllocation, DeliveryItem
from core.m8_delivery_tracking.delivery_views import report_labels
from core.m10_beneficiary_distribution.models import (
    BeneficiaryComplaint, BeneficiaryHousehold, BeneficiaryRelease, Distribution, DistributionReturn,
)
from core.reference_data.barangay_model import Barangay


def served_by_report(db: Session, report_ids: Optional[Iterable[int]] = None) -> dict:
    q = (db.query(Distribution.report_id, func.count(func.distinct(BeneficiaryRelease.household_id)))
         .join(BeneficiaryRelease, BeneficiaryRelease.distribution_id == Distribution.distribution_id)
         .filter(BeneficiaryRelease.voided_at.is_(None)))
    if report_ids is not None:
        q = q.filter(Distribution.report_id.in_(set(report_ids) or {-1}))
    return {rid: int(n) for rid, n in q.group_by(Distribution.report_id).all()}


def households_by_report(db: Session, report_ids=None) -> dict:
    q = db.query(BeneficiaryHousehold.report_id, BeneficiaryHousehold.status, func.count())
    if report_ids is not None:
        q = q.filter(BeneficiaryHousehold.report_id.in_(set(report_ids) or {-1}))
    out = defaultdict(lambda: {"registered": 0, "verified": 0})
    for rid, status, n in q.group_by(BeneficiaryHousehold.report_id, BeneficiaryHousehold.status).all():
        if status in ("Pending", "Verified"):
            out[rid]["registered"] += n
        if status == "Verified":
            out[rid]["verified"] += n
    return out


def returns_pending_by_report(db: Session, report_ids=None) -> dict:
    q = (db.query(DistributionReturn.report_id, func.count())
         .filter(DistributionReturn.status == "Pending"))
    if report_ids is not None:
        q = q.filter(DistributionReturn.report_id.in_(set(report_ids) or {-1}))
    return dict(q.group_by(DistributionReturn.report_id).all())


def label(served: int, affected: Optional[int]) -> str:
    """'2 of 15 families served' ('—' when the report has no count)."""
    return f"{served} of {affected if affected is not None else '—'} families served"


def _sum_affected(values) -> Optional[int]:
    values = [v for v in values if v is not None]
    return sum(values) if values else None


def report_rows(db: Session, barangay_id: Optional[int] = None) -> list:
    """One row per validated report (not deleted): counts only."""
    q = db.query(DisasterReport).filter(DisasterReport.status == "Validated",
                                        DisasterReport.deleted_at.is_(None))
    if barangay_id is not None:
        q = q.filter(DisasterReport.barangay_id == barangay_id)
    reports = q.order_by(DisasterReport.report_id).all()
    ids = [r.report_id for r in reports]
    served = served_by_report(db, ids)
    homes = households_by_report(db, ids)
    pending = returns_pending_by_report(db, ids)
    labels = report_labels(db, ids)
    brgys = {b.barangay_id: b.barangay_name for b in db.query(Barangay).all()}
    out = []
    for r in reports:
        n = served.get(r.report_id, 0)
        out.append({
            "report_id": r.report_id,
            "report_label": labels.get(r.report_id),
            "barangay_id": r.barangay_id,
            "barangay_name": brgys.get(r.barangay_id),
            "event_id": r.event_id,
            "event_name": r.event_name,
            "affected_families": r.affected_families,
            "registered": homes[r.report_id]["registered"],
            "verified": homes[r.report_id]["verified"],
            "families_served": n,
            "returns_pending": pending.get(r.report_id, 0),
            "label": label(n, r.affected_families),
            "over_affected": (r.affected_families is not None
                              and homes[r.report_id]["registered"] > r.affected_families),
        })
    return out


def _group(rows: list, key: str, name_key: str) -> list:
    groups = defaultdict(list)
    for r in rows:
        if r[key] is not None:
            groups[r[key]].append(r)
    out = []
    for k, rs in sorted(groups.items()):
        served = sum(r["families_served"] for r in rs)
        affected = _sum_affected(r["affected_families"] for r in rs)
        out.append({key: k, name_key: rs[0][name_key], "reports": len(rs),
                    "affected_families": affected,
                    "registered": sum(r["registered"] for r in rs),
                    "verified": sum(r["verified"] for r in rs),
                    "families_served": served, "label": label(served, affected)})
    return out


def per_barangay(rows: list) -> list:
    return _group(rows, "barangay_id", "barangay_name")


def per_event(rows: list) -> list:
    return _group(rows, "event_id", "event_name")


def totals(rows: list) -> dict:
    served = sum(r["families_served"] for r in rows)
    affected = _sum_affected(r["affected_families"] for r in rows)
    return {"families_served": served, "affected_families": affected,
            "registered": sum(r["registered"] for r in rows),
            "verified": sum(r["verified"] for r in rows),
            "returns_pending": sum(r["returns_pending"] for r in rows),
            "label": label(served, affected)}


# ---------------------------------------------------------------------------
# Per audience
# ---------------------------------------------------------------------------
def barangay_summary(db: Session, barangay_id: int) -> dict:
    rows = report_rows(db, barangay_id)
    return {**totals(rows), "reports": rows}


def csws_summary(db: Session) -> dict:
    rows = report_rows(db)
    return {
        **totals(rows),
        "per_barangay": per_barangay(rows),
        "per_event": per_event(rows),
        "open_complaints": db.query(func.count(BeneficiaryComplaint.complaint_id))
        .filter(BeneficiaryComplaint.status == "Open").scalar() or 0,
        "distributions_to_review": db.query(func.count(Distribution.distribution_id))
        .filter(Distribution.status == "Submitted").scalar() or 0,
        # Waiting too long: open complaints over a week, held leftovers past
        # their deadline, reports with more families registered than affected.
        "complaints_overdue": _complaints_overdue(db),
        "held_leftovers_overdue": _held_overdue(db),
        "reports_over_affected": sum(1 for r in rows if r["over_affected"]),
    }


def _complaints_overdue(db: Session) -> int:
    from core.m10_beneficiary_distribution.lookup import overdue_count
    return overdue_count(db)


def _held_overdue(db: Session) -> int:
    from core.m10_beneficiary_distribution.reports import held_overdue
    return held_overdue(db)


def unit_summary(db: Session) -> dict:
    """CSWS Disaster Unit (manuscript 4.1): counts per report and per event."""
    rows = report_rows(db)
    keep = ("report_id", "report_label", "barangay_id", "barangay_name", "event_id", "event_name",
            "affected_families", "registered", "verified", "families_served", "label")
    return {**{k: v for k, v in totals(rows).items() if k != "returns_pending"},
            "per_report": [{k: r[k] for k in keep} for r in rows],
            "per_event": per_event(rows)}


def families_reached(db: Session, donation_ids: Iterable[int]) -> list:
    """For a donor: per barangay, the distinct families served by the
    deliveries that carried any of [donation_ids]."""
    ids = set(donation_ids)
    if not ids:
        return []
    deliveries = {d for (d,) in db.query(DeliveryItem.delivery_id)
                  .join(DeliveryAllocation, DeliveryAllocation.delivery_item_id == DeliveryItem.delivery_item_id)
                  .filter(DeliveryAllocation.donation_id.in_(ids)).distinct()}
    if not deliveries:
        return []
    rows = (db.query(Distribution.barangay_id, func.count(func.distinct(BeneficiaryRelease.household_id)))
            .join(BeneficiaryRelease, BeneficiaryRelease.distribution_id == Distribution.distribution_id)
            .filter(Distribution.delivery_id.in_(deliveries), BeneficiaryRelease.voided_at.is_(None))
            .group_by(Distribution.barangay_id).all())
    names = {b.barangay_id: b.barangay_name for b in db.query(Barangay).filter(
        Barangay.barangay_id.in_({b for b, _ in rows} or {-1}))}
    out = []
    for bid, n in sorted(rows):
        name = names.get(bid, "the barangay")
        families = "1 family" if n == 1 else f"{n} families"
        out.append({"barangay_id": bid, "barangay_name": name, "families": int(n),
                    "message": f"A delivery carrying your donation reached {families} in {name}."})
    return out
