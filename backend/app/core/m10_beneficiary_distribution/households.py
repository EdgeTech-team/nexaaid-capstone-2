"""Module 10: households (registration, duplicate checks, verification).

Who sees what
-------------
Barangay Receiving Representative  its own barangay only (barangay_scope);
                                   a household of another barangay is a 404,
                                   as GET /deliveries/{id} does
CSWS Main Office, Administrator     every barangay (the Administrator reads only)
Public                              nothing here; see public_routes.py

Duplicate checks
----------------
same phone, same report             refused (409), and enforced by the unique
                                    constraint uq_beneficiary_households_report_phone
Saved but flagged "possible duplicate" (find_duplicate), with a link to the
earliest matching record that is not Rejected and a reason; must be merged
or marked "Not a duplicate" before it can be verified or get goods:
  Same ID number          anywhere in the same disaster event (HMAC only)
  Same phone number       another report of the same disaster event
  Same name               same barangay (and "another sitio" when it differs)
  Similar name            same barangay: "Ma. Dela Cruz" ~ "Maria Delacruz"
  Head is a claimant      the new head is listed as an allowed claimant of
                          another family of the barangay (husband and wife
                          registering separately), or the other way round
"The same disaster event": every report of the report's DisasterEvent, or
the report alone when it has no event.

Privacy: nothing here writes a name or phone number to a log line or to an
audit row (log_privacy, RA 10173); audit rows carry ids and statuses only.
"""
import hashlib
import hmac
import re
import secrets
from datetime import datetime, timezone
from difflib import SequenceMatcher
from typing import Iterable, Optional, Tuple

from fastapi import HTTPException, status
from fastapi.responses import FileResponse
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from core.m1_user_management.auth import barangay_scope
from core.m2_disaster_reporting.report_model import DisasterReport
from core.m4_donation_management.donation_expiry import now_utc, utc
from core.m8_delivery_tracking.delivery_views import report_labels
from core.m10_beneficiary_distribution.models import (
    BeneficiaryClaimant, BeneficiaryHousehold, BeneficiaryReportClosure,
)
from core.reference_data.barangay_model import Barangay
from core.reference_data.sitio_model import Sitio
from core.shared.audit import log_action
from core.shared.config import settings
from core.shared.upload_model import Upload
from core.shared.uploads import EXTENSION, UNCLAIMED_TTL, hash_token, local_path

ENTITY = "beneficiary_households"
ID_PURPOSE = "beneficiary_id"
_REF_RE = re.compile(r"^BEN-(\d{4})-(\d{6,})$")

NOT_FOUND = "Household not found"
ID_PHOTO_MISSING = "The uploaded ID photo was not found or has expired. Please upload it again."


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------
def norm(name: str) -> str:
    """'  Maria  Clara ' -> 'maria clara' (what the duplicate check compares)."""
    return re.sub(r"\s+", " ", (name or "").strip()).lower()


def parse_reference(text: str) -> Optional[int]:
    """'BEN-2026-000231' (any case, spaces around) -> 231, else None. The
    caller still checks the year against the household's created_at."""
    m = _REF_RE.match((text or "").strip().upper())
    return int(m.group(2)) if m else None


def by_reference(db: Session, text: str) -> Optional[BeneficiaryHousehold]:
    hid = parse_reference(text)
    if hid is None:
        return None
    h = db.get(BeneficiaryHousehold, hid)
    if h is None or h.reference_no != (text or "").strip().upper():
        return None
    return h


def qr_b64(reference_no: str) -> str:
    """The family's QR code (PNG, base64) holding only its reference number,
    like the donation QR (m4). The rep scans it at the distribution."""
    import base64
    import io

    import qrcode
    buffer = io.BytesIO()
    qrcode.make(reference_no).save(buffer, format="PNG")
    return base64.b64encode(buffer.getvalue()).decode()


def is_closed(db: Session, report_id: int) -> bool:
    row = db.get(BeneficiaryReportClosure, report_id)
    return row is not None and row.closed_at is not None


def open_report(db: Session, report_id: int, barangay_id: int) -> DisasterReport:
    """A report families can register under: validated, not deleted, in
    [barangay_id], and its beneficiary list not closed."""
    r = db.get(DisasterReport, report_id)
    if (r is None or r.deleted_at is not None or r.status != "Validated"
            or r.barangay_id != barangay_id):
        raise HTTPException(
            status_code=422,
            detail="Choose a validated disaster report for your barangay.",
        )
    if is_closed(db, report_id):
        raise HTTPException(
            status_code=409,
            detail="Registration for this disaster report is closed. Ask your barangay.",
        )
    return r


def check_sitio(db: Session, barangay_id: int, sitio_id: Optional[int]) -> None:
    if sitio_id is None:
        has_sitios = db.query(Sitio.sitio_id).filter(Sitio.barangay_id == barangay_id).first()
        if has_sitios is not None:
            raise HTTPException(status_code=422, detail="Choose your sitio.")
        return
    s = db.get(Sitio, sitio_id)
    if s is None or s.barangay_id != barangay_id:
        raise HTTPException(status_code=422, detail="Choose a sitio of your barangay.")


def claim_id_photo(db: Session, ref, user=None) -> Upload:
    """The ID photo of a new household: a 'beneficiary_id' upload, made
    without logging in (the claim token proves it is the family's own) or
    by the rep entering a walk-in, used by no other household. Marked
    claimed so the unclaimed purge keeps it; it stays ownerless (the family
    has no account) and is deleted by the retention clean-up."""
    missing = HTTPException(status.HTTP_400_BAD_REQUEST, ID_PHOTO_MISSING)
    up = db.query(Upload).filter(Upload.file_id == ref.file_id).first()
    if up is None or up.purpose != ID_PURPOSE or up.claimed_at is not None:
        raise missing
    used = (db.query(BeneficiaryHousehold.household_id)
            .filter(BeneficiaryHousehold.id_photo_file_id == up.file_id).first())
    if used is not None:
        raise missing
    if up.owner_user_id is not None:
        if user is None or up.owner_user_id != user.user_id:
            raise missing
    elif (not ref.claim_token or up.claim_token_hash is None
          or not secrets.compare_digest(up.claim_token_hash, hash_token(ref.claim_token))
          or utc(up.created_at) < datetime.now(timezone.utc) - UNCLAIMED_TTL):
        raise missing
    up.claim_token_hash = None          # single use
    up.claimed_at = now_utc()
    return up


# ---------------------------------------------------------------------------
# Duplicate checks
# ---------------------------------------------------------------------------
SIMILAR = 0.88                       # SequenceMatcher ratio for "Similar name"
_NOT_LETTERS = re.compile(r"[^a-z0-9\s]")
# Short forms people write on forms; suffixes do not tell families apart.
_SAME_AS = {"ma": "maria", "sto": "santo", "sta": "santa", "jr": "", "sr": "",
            "ii": "", "iii": "", "iv": ""}


def match_key(name: str) -> str:
    """'Ma. Dela-Cruz Jr.' -> 'mariadelacruz': what the name checks compare
    (letters only, short forms written out, no spaces: 'de la' = 'dela')."""
    words = _NOT_LETTERS.sub(" ", norm(name)).split()
    return "".join(_SAME_AS.get(w, w) for w in words)


def _ratio(a: str, b: str) -> float:
    return SequenceMatcher(None, a, b).ratio() if a and b else 0.0


def same_person(first_a: str, family_a: str, first_b: str, family_b: str) -> bool:
    """Do two names look like one person? The first names must match on
    their own ('Jon' ~ 'John', 'Maria' ~ 'Maria Clara', 'Ma.' = 'Maria'),
    so relatives sharing a family name ('Dan' and 'Ana Dela Cruz') are
    NOT flagged; then the family names ('Dela Cruz' ~ 'Delacruz') or the
    whole name must be close."""
    fa, fb = match_key(first_a), match_key(first_b)
    la, lb = match_key(family_a), match_key(family_b)
    if not fa or not fb:
        return False
    first_ok = (fa == fb or (min(len(fa), len(fb)) >= 3 and (fa.startswith(fb) or fb.startswith(fa)))
                or _ratio(fa, fb) >= 0.85)
    if not first_ok:
        return False
    return la == lb or _ratio(la, lb) >= SIMILAR or _ratio(fa + la, fb + lb) >= 0.9


def _split(full_name: str) -> tuple:
    """'Maria Dela Cruz' -> ('Maria', 'Dela Cruz'): a claimant's one name field."""
    parts = norm(full_name).split(" ", 1)
    return parts[0], parts[1] if len(parts) > 1 else ""


def event_report_ids(db: Session, report_id: int) -> set:
    """Every report of the same disaster event (the report alone without one)."""
    r = db.get(DisasterReport, report_id)
    if r is None or r.event_id is None:
        return {report_id}
    return {rid for (rid,) in db.query(DisasterReport.report_id)
            .filter(DisasterReport.event_id == r.event_id, DisasterReport.deleted_at.is_(None))} | {report_id}


def id_number_hash(raw: Optional[str]) -> Optional[str]:
    """HMAC of the ID card number (letters and digits, upper case). Never
    stored as typed; the same number always gives the same value, so two
    registrations with one ID are found."""
    clean = re.sub(r"[^A-Z0-9]", "", (raw or "").upper())
    if len(clean) < 4:
        return None
    return hmac.new(settings.SECRET_KEY.encode(), f"beneficiary-id:{clean}".encode(),
                    hashlib.sha256).hexdigest()


def find_duplicate(db: Session, h: BeneficiaryHousehold, claimant_names=None) -> Tuple[Optional[int], Optional[str]]:
    """(earliest matching household id, reason) or (None, None). Checks in
    order of certainty; see the module notes."""
    reports = event_report_ids(db, h.report_id)
    pool = (db.query(BeneficiaryHousehold)
            .options(selectinload(BeneficiaryHousehold.claimants))
            .filter(BeneficiaryHousehold.report_id.in_(reports),
                    BeneficiaryHousehold.status != "Rejected",
                    BeneficiaryHousehold.anonymized_at.is_(None)))
    if h.household_id is not None:
        pool = pool.filter(BeneficiaryHousehold.household_id != h.household_id)
    pool = pool.order_by(BeneficiaryHousehold.household_id).all()

    if h.id_number_hash:
        for o in pool:
            if o.id_number_hash == h.id_number_hash:
                return o.household_id, "Same ID number"
    if h.phone:
        for o in pool:
            if o.phone == h.phone and o.report_id != h.report_id:
                return o.household_id, "Same phone number (another report of this disaster)"

    here = [o for o in pool if o.barangay_id == h.barangay_id]
    for o in here:
        if o.first_name_norm == h.first_name_norm and o.family_name_norm == h.family_name_norm:
            if o.sitio_id == h.sitio_id:
                return o.household_id, "Same name"
    for o in here:
        if o.first_name_norm == h.first_name_norm and o.family_name_norm == h.family_name_norm:
            return o.household_id, "Same name, another sitio"
    for o in here:
        if same_person(h.first_name, h.family_name, o.first_name, o.family_name):
            return o.household_id, "Similar name"
    mine = [_split(n) for n in (claimant_names if claimant_names is not None
                                else [c.full_name for c in h.claimants])]
    for o in here:
        if any(same_person(h.first_name, h.family_name, *_split(c.full_name)) for c in o.claimants):
            return o.household_id, "The family head is listed as a claimant of another family"
        if any(same_person(f, l, o.first_name, o.family_name) for f, l in mine):
            return o.household_id, "A claimant is the head of another family"
    return None, None


def flag_duplicate(db: Session, h: BeneficiaryHousehold, claimant_names=None) -> None:
    h.possible_duplicate_of_id, h.duplicate_reason = find_duplicate(db, h, claimant_names)


# One answer whether the record is Pending, Verified or Rejected, and with
# no name or reference: it says nothing about the other registration.
PHONE_TAKEN = ("This number is already registered for this disaster. "
               "Check your relief status or contact your barangay.")


def phone_taken(db: Session, report_id: int, phone: Optional[str]) -> bool:
    if not phone:
        return False
    return db.query(BeneficiaryHousehold.household_id).filter(
        BeneficiaryHousehold.report_id == report_id,
        BeneficiaryHousehold.phone == phone).first() is not None


# ---------------------------------------------------------------------------
# Lookup PIN for walk-ins without a phone (same idea as m8's handover code)
# ---------------------------------------------------------------------------
def new_pin() -> str:
    """A random 6-digit PIN, e.g. '048213' (leading zeros kept)."""
    return f"{secrets.randbelow(1_000_000):06d}"


def pin_hash(pin: str) -> str:
    """'salt$hmac': HMAC-SHA256 keyed with SECRET_KEY (not in the database)
    over a random salt and the PIN, so the 1,000,000 possible PINs cannot be
    tried against a copy of the table. The PIN itself is never stored."""
    salt = secrets.token_hex(8)
    return f"{salt}${_pin_mac(salt, pin)}"


def _pin_mac(salt: str, pin: str) -> str:
    message = f"beneficiary-pin:{salt}:{pin}".encode()
    return hmac.new(settings.SECRET_KEY.encode(), message, hashlib.sha256).hexdigest()


def pin_matches(stored: Optional[str], pin: str) -> bool:
    if not stored or "$" not in stored or not pin:
        return False
    salt, mac = stored.split("$", 1)
    return hmac.compare_digest(mac, _pin_mac(salt, pin.strip()))


# ---------------------------------------------------------------------------
# Creating a household (public form now, walk-ins in phase 2)
# ---------------------------------------------------------------------------
def create_household(db: Session, data, id_photo: Optional[Upload], *, phone: Optional[str],
                     pin_hash: Optional[str] = None, walk_in_by=None) -> BeneficiaryHousehold:
    """Save a Pending household after the report, sitio and ID checks.
    Same-phone duplicates in the report are refused (409); every other kind
    of duplicate is saved and flagged (find_duplicate). Does not commit."""
    if phone_taken(db, data.report_id, phone):
        raise HTTPException(status_code=409, detail=PHONE_TAKEN)
    care = {k: getattr(data, k, 0) or 0 for k in
            ("senior_count", "pwd_count", "pregnant_lactating_count", "child_under5_count")}
    h = BeneficiaryHousehold(
        report_id=data.report_id,
        barangay_id=data.barangay_id,
        sitio_id=data.sitio_id,
        first_name=data.first_name,
        family_name=data.family_name,
        first_name_norm=norm(data.first_name),
        family_name_norm=norm(data.family_name),
        phone=phone,
        lookup_pin_hash=pin_hash,
        member_count=data.member_count,
        **care,
        id_photo_file_id=id_photo.file_id if id_photo is not None else None,
        id_number_hash=id_number_hash(getattr(data, "id_number", None)),
        no_id_reason=getattr(data, "no_id_reason", None) if id_photo is None else None,
        client_ref=getattr(data, "client_ref", None),
        consent_at=now_utc(),
        status="Pending",
        registered_at_distribution=walk_in_by is not None,
        registered_by_user_id=walk_in_by.user_id if walk_in_by is not None else None,
    )
    flag_duplicate(db, h, [c.full_name for c in data.claimants])
    h.claimants = [BeneficiaryClaimant(full_name=c.full_name, relationship_to_head=c.relationship)
                   for c in data.claimants]
    db.add(h)
    try:
        db.flush()
    except IntegrityError:
        # Two registrations with one number at the same moment. get_db
        # rolls the request back when this error leaves the route.
        raise HTTPException(status_code=409, detail=PHONE_TAKEN)
    return h


# ---------------------------------------------------------------------------
# Reading, with the barangay scope
# ---------------------------------------------------------------------------
def scoped(db: Session, user, household_id: int) -> BeneficiaryHousehold:
    """The household, or 404 when it is missing or in another barangay
    (for a rep). Locked for the request, so two taps never race."""
    own = barangay_scope(user)
    h = (db.query(BeneficiaryHousehold)
         .filter(BeneficiaryHousehold.household_id == household_id)
         .with_for_update().populate_existing().first())
    if h is None or (own is not None and h.barangay_id != own):
        raise HTTPException(status_code=404, detail=NOT_FOUND)
    return h


def _ref(h: Optional[BeneficiaryHousehold], with_name: bool = False) -> Optional[dict]:
    if h is None:
        return None
    out = {"household_id": h.household_id, "reference_no": h.reference_no, "status": h.status}
    if with_name:
        out.update(first_name=h.first_name, family_name=h.family_name)
    return out


def views(db: Session, rows: Iterable[BeneficiaryHousehold]) -> list:
    """Staff view of each household (names, phone, links), loaded in a few
    queries for the whole page."""
    rows = list(rows)
    if not rows:
        return []
    labels = report_labels(db, {h.report_id for h in rows})
    brgys = {b.barangay_id: b.barangay_name for b in db.query(Barangay).filter(
        Barangay.barangay_id.in_({h.barangay_id for h in rows})).all()}
    sitio_ids = {h.sitio_id for h in rows if h.sitio_id}
    sitios = {s.sitio_id: s.sitio_name for s in db.query(Sitio).filter(
        Sitio.sitio_id.in_(sitio_ids or {-1})).all()}
    linked_ids = {i for h in rows for i in (h.possible_duplicate_of_id, h.duplicate_of_household_id) if i}
    linked = {x.household_id: x for x in db.query(BeneficiaryHousehold).filter(
        BeneficiaryHousehold.household_id.in_(linked_ids or {-1})).all()}
    out = []
    for h in rows:
        out.append({
            "household_id": h.household_id,
            "reference_no": h.reference_no,
            "report_id": h.report_id,
            "report_label": labels.get(h.report_id),
            "barangay_id": h.barangay_id,
            "barangay_name": brgys.get(h.barangay_id),
            "sitio_id": h.sitio_id,
            "sitio_name": sitios.get(h.sitio_id),
            "first_name": h.first_name,
            "family_name": h.family_name,
            "phone": h.phone,
            "has_lookup_pin": h.lookup_pin_hash is not None,
            "member_count": h.member_count,
            "senior_count": h.senior_count or 0,
            "pwd_count": h.pwd_count or 0,
            "pregnant_lactating_count": h.pregnant_lactating_count or 0,
            "child_under5_count": h.child_under5_count or 0,
            "needs_extra_care": h.needs_extra_care,
            "has_id_number": h.id_number_hash is not None,
            "no_id_reason": h.no_id_reason,
            "anonymized": h.anonymized_at is not None,
            "status": h.status,
            "rejection_reason": h.rejection_reason,
            "flagged": h.flagged,
            "possible_duplicate_of": (_ref(linked.get(h.possible_duplicate_of_id), with_name=True)
                                      if h.flagged else None),
            "duplicate_reason": h.duplicate_reason if h.flagged else None,
            "duplicate_of": _ref(linked.get(h.duplicate_of_household_id)),
            "registered_at_distribution": bool(h.registered_at_distribution),
            "has_id_photo": h.id_photo_file_id is not None,
            "id_photo_deleted": h.id_photo_deleted_at is not None,
            "claimants": [{"claimant_id": c.claimant_id, "full_name": c.full_name,
                           "relationship": c.relationship_to_head}
                          for c in h.claimants],
            "verified_at": h.verified_at,
            "created_at": h.created_at,
        })
    return out


def view(db: Session, h: BeneficiaryHousehold) -> dict:
    return views(db, [h])[0]


def list_query(db: Session, user, report_id=None, sitio_id=None, status_=None,
               flagged=None, q=None):
    own = barangay_scope(user)
    query = db.query(BeneficiaryHousehold).options(selectinload(BeneficiaryHousehold.claimants))
    if own is not None:
        query = query.filter(BeneficiaryHousehold.barangay_id == own)
    if report_id is not None:
        query = query.filter(BeneficiaryHousehold.report_id == report_id)
    if sitio_id is not None:
        query = query.filter(BeneficiaryHousehold.sitio_id == sitio_id)
    if status_ is not None:
        query = query.filter(BeneficiaryHousehold.status == status_)
    if flagged:
        query = query.filter(BeneficiaryHousehold.possible_duplicate_of_id.isnot(None),
                             BeneficiaryHousehold.status != "Rejected")
    text = (q or "").strip()
    if text:
        hid = parse_reference(text)
        if hid is not None:
            query = query.filter(BeneficiaryHousehold.household_id == hid)
        elif text.upper().startswith("BEN-"):
            pass                                   # a partial reference: every household
        else:
            like = f"%{norm(text)}%"
            query = query.filter(
                (BeneficiaryHousehold.first_name_norm.like(like))
                | (BeneficiaryHousehold.family_name_norm.like(like))
                | ((BeneficiaryHousehold.first_name_norm + " " + BeneficiaryHousehold.family_name_norm)
                   .like(like)))
    return query


def counts(db: Session, user, report_id: Optional[int]) -> dict:
    own = barangay_scope(user)
    query = db.query(BeneficiaryHousehold.status, BeneficiaryHousehold.possible_duplicate_of_id)
    report = db.get(DisasterReport, report_id) if report_id is not None else None
    visible = report is not None and (own is None or report.barangay_id == own)
    if own is not None:
        query = query.filter(BeneficiaryHousehold.barangay_id == own)
    if report_id is not None:
        query = query.filter(BeneficiaryHousehold.report_id == report_id)
    tally = {"Pending": 0, "Verified": 0, "Rejected": 0}
    flagged = 0
    for st, dup in query.all():
        tally[st] = tally.get(st, 0) + 1
        if dup is not None and st != "Rejected":
            flagged += 1
    closure = db.get(BeneficiaryReportClosure, report_id) if visible else None
    return {
        "report_id": report_id,
        "registered": tally["Pending"] + tally["Verified"],
        "pending": tally["Pending"],
        "verified": tally["Verified"],
        "rejected": tally["Rejected"],
        "flagged": flagged,
        # "—" in the app when the report has no count.
        "affected_families": report.affected_families if visible else None,
        # More families registered than the report says were affected: CSWS
        # and the barangay should look again (or update the report).
        "over_affected": bool(visible and report.affected_families is not None
                              and tally["Pending"] + tally["Verified"] > report.affected_families),
        "list_closed": closure is not None and closure.closed_at is not None,
        "closed_at": closure.closed_at if closure is not None else None,
    }


# ---------------------------------------------------------------------------
# Verification actions (Barangay Receiving Representative)
# ---------------------------------------------------------------------------
def _audit(db, user, action, h, old_status, **extra):
    log_action(db, user, action, ENTITY, h.household_id,
               old={"status": old_status}, new={"status": h.status, **extra})


CHECKS_NEEDED = ("Confirm both checks: you saw a valid ID (or a barangay official knows this "
                 "family), and the family lives in this barangay and was affected.")


def verify(db: Session, user, h: BeneficiaryHousehold, checks=None) -> None:
    """checks: identity_checked and lives_in_area, both confirmed by the rep
    (recorded in the audit row)."""
    if checks is None or not (checks.identity_checked and checks.lives_in_area):
        raise HTTPException(status_code=422, detail=CHECKS_NEEDED)
    if h.status != "Pending":
        raise HTTPException(status_code=409, detail=f"Only a Pending household can be verified "
                                                    f"(this one is {h.status}).")
    if h.flagged:
        other = db.get(BeneficiaryHousehold, h.possible_duplicate_of_id)
        raise HTTPException(
            status_code=409,
            detail=(f"This household may be a duplicate of {other.reference_no if other else 'another record'}. "
                    "Merge it, or mark it Not a duplicate, first."),
        )
    h.status = "Verified"
    h.verified_at = now_utc()
    h.verified_by_user_id = user.user_id
    _audit(db, user, "VERIFY BENEFICIARY", h, "Pending",
           identity_checked=True, lives_in_area=True)
    from core.m10_beneficiary_distribution import messages
    messages.verified(db, h)


def has_release(db: Session, h: BeneficiaryHousehold) -> bool:
    """Has the household goods it has not given back (a non-voided release)?"""
    from core.m10_beneficiary_distribution.models import BeneficiaryRelease
    return db.query(BeneficiaryRelease.release_id).filter(
        BeneficiaryRelease.household_id == h.household_id,
        BeneficiaryRelease.voided_at.is_(None)).first() is not None


def set_phone(db: Session, user, h: BeneficiaryHousehold, phone: str) -> None:
    """The rep adds (or corrects) a family's phone, e.g. a walk-in who
    registered without one. Same rule as registration: one number per
    report. Audited without the number."""
    if h.phone == phone:
        return
    taken = db.query(BeneficiaryHousehold.household_id).filter(
        BeneficiaryHousehold.report_id == h.report_id, BeneficiaryHousehold.phone == phone,
        BeneficiaryHousehold.household_id != h.household_id).first()
    if taken is not None:
        raise HTTPException(status_code=409, detail=PHONE_TAKEN)
    had = h.phone is not None
    h.phone = phone
    try:
        db.flush()
    except IntegrityError:
        raise HTTPException(status_code=409, detail=PHONE_TAKEN)
    log_action(db, user, "ADD BENEFICIARY PHONE", ENTITY, h.household_id,
               old={"had_phone": had}, new={"has_phone": True})


def reject(db: Session, user, h: BeneficiaryHousehold, reason: str,
           duplicate_of: Optional[BeneficiaryHousehold] = None) -> None:
    if h.status == "Rejected":
        raise HTTPException(status_code=409, detail="This household is already rejected.")
    if has_release(db, h):
        raise HTTPException(
            status_code=409,
            detail="This family already received goods. Cancel that release first (only on the same day).",
        )
    old = h.status
    h.status = "Rejected"
    h.rejection_reason = reason
    h.rejected_at = now_utc()
    h.rejected_by_user_id = user.user_id
    h.possible_duplicate_of_id = None
    h.duplicate_reason = None
    from core.m10_beneficiary_distribution import messages
    if duplicate_of is not None:
        h.duplicate_of_household_id = duplicate_of.household_id
        _audit(db, user, "MERGE BENEFICIARY", h, old, duplicate_of=duplicate_of.household_id)
    else:
        _audit(db, user, "REJECT BENEFICIARY", h, old, reason=reason)
        messages.rejected(db, h)


def reopen(db: Session, user, h: BeneficiaryHousehold) -> None:
    if h.status != "Rejected":
        raise HTTPException(status_code=409, detail="Only a rejected household can be reopened.")
    h.status = "Pending"
    h.rejection_reason = None
    h.rejected_at = None
    h.rejected_by_user_id = None
    h.duplicate_of_household_id = None
    h.verified_at = None
    h.verified_by_user_id = None
    # The duplicate checks run again (the phone stays unique per report by
    # the constraint).
    flag_duplicate(db, h)
    _audit(db, user, "REOPEN BENEFICIARY", h, "Rejected",
           flagged=h.possible_duplicate_of_id is not None)


def merge(db: Session, user, dup: BeneficiaryHousehold, keep_id: int) -> None:
    """Keep [keep_id]; reject [dup] as its duplicate."""
    if keep_id == dup.household_id:
        raise HTTPException(status_code=422, detail="Choose the other household to keep.")
    keep = scoped(db, user, keep_id)
    if keep.report_id != dup.report_id:
        raise HTTPException(status_code=422,
                            detail="Both households must be registered for the same disaster report.")
    if keep.status == "Rejected":
        raise HTTPException(status_code=409, detail="The household to keep is rejected. Reopen it first.")
    if dup.status == "Rejected":
        raise HTTPException(status_code=409, detail="This household is already rejected.")
    reject(db, user, dup, f"Duplicate of {keep.reference_no}", duplicate_of=keep)
    if keep.possible_duplicate_of_id == dup.household_id:
        keep.possible_duplicate_of_id = None
        keep.duplicate_reason = None


def not_duplicate(db: Session, user, h: BeneficiaryHousehold) -> None:
    if not h.flagged:
        raise HTTPException(status_code=409, detail="This household is not flagged as a possible duplicate.")
    was = h.possible_duplicate_of_id
    h.possible_duplicate_of_id = None
    h.duplicate_reason = None
    _audit(db, user, "NOT A DUPLICATE", h, h.status, was_flagged_against=was)


# ---------------------------------------------------------------------------
# The ID photo, for staff who may see the household
# ---------------------------------------------------------------------------
def id_photo_response(db: Session, h: BeneficiaryHousehold) -> FileResponse:
    if h.id_photo_file_id is None:
        detail = ("The ID photo was deleted after the retention period."
                  if h.id_photo_deleted_at is not None else "No ID photo.")
        raise HTTPException(status_code=404, detail=detail)
    up = db.query(Upload).filter(Upload.file_id == h.id_photo_file_id).first()
    path = local_path(db, up) if up is not None else None
    if path is None:
        raise HTTPException(status_code=404, detail="File not found")
    return FileResponse(
        path,
        media_type=up.content_type,
        headers={
            "Content-Disposition": f'inline; filename="{up.file_id}.{EXTENSION[up.content_type]}"',
            "X-Content-Type-Options": "nosniff",
            "Content-Security-Policy": "default-src 'none'; sandbox",
            "Cache-Control": "private, no-store",
        },
    )


# ---------------------------------------------------------------------------
# Closing / reopening a report's beneficiary list (CSWS Main Office)
# ---------------------------------------------------------------------------
CLOSURE_ENTITY = "beneficiary_report_closures"


def _validated_report(db: Session, report_id: int) -> DisasterReport:
    r = db.get(DisasterReport, report_id)
    if r is None or r.deleted_at is not None:
        raise HTTPException(status_code=404, detail="Report not found")
    if r.status != "Validated":
        raise HTTPException(status_code=409, detail="Only a validated report has a beneficiary list.")
    return r


def close_list(db: Session, user, report_id: int) -> BeneficiaryReportClosure:
    _validated_report(db, report_id)
    row = db.get(BeneficiaryReportClosure, report_id)
    if row is not None and row.closed_at is not None:
        raise HTTPException(status_code=409, detail="The beneficiary list is already closed.")
    if row is None:
        row = BeneficiaryReportClosure(report_id=report_id)
        db.add(row)
    row.closed_at = now_utc()
    row.closed_by_user_id = user.user_id
    db.flush()
    log_action(db, user, "CLOSE BENEFICIARY LIST", CLOSURE_ENTITY, report_id,
               new={"closed_at": row.closed_at.isoformat()})
    return row


def reopen_list(db: Session, user, report_id: int) -> tuple:
    """Registrations open again and the retention clock stops. ID photos
    already deleted stay deleted; returns (closure, how many)."""
    _validated_report(db, report_id)
    row = db.get(BeneficiaryReportClosure, report_id)
    if row is None or row.closed_at is None:
        raise HTTPException(status_code=409, detail="The beneficiary list is not closed.")
    old = row.closed_at
    row.closed_at = None
    row.reopened_at = now_utc()
    row.reopened_by_user_id = user.user_id
    deleted = db.query(BeneficiaryHousehold).filter(
        BeneficiaryHousehold.report_id == report_id,
        BeneficiaryHousehold.id_photo_deleted_at.isnot(None)).count()
    db.flush()
    log_action(db, user, "REOPEN BENEFICIARY LIST", CLOSURE_ENTITY, report_id,
               old={"closed_at": utc(old).isoformat()},
               new={"reopened_at": row.reopened_at.isoformat(), "id_photos_deleted": deleted})
    return row, deleted


def closure_view(row: BeneficiaryReportClosure) -> dict:
    return {"report_id": row.report_id, "list_closed": row.closed_at is not None,
            "closed_at": row.closed_at, "reopened_at": row.reopened_at}
