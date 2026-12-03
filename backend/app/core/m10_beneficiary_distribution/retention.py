"""Module 10: ID photos are deleted BENEFICIARY_ID_RETENTION_DAYS (default 30)
days after a report's beneficiary list is closed (RA 10173: personal data
no longer than needed).

Runs with the existing upload clean-up (core/shared/uploads.run_retention_jobs):
every upload made without logging in, and the donation expiry job (POST
/donations/expiry/run and the lists that run it). No scheduler needed.

Deleted: the upload row, its copy in upload_blobs and the file. Kept: the
household (id_photo_deleted_at says when), its releases and their
signatures and photos (records, uploads.RECORD_PURPOSES). A reopened list
has no closed_at, so its clock is stopped; photos already deleted stay
deleted.

Whole records (RA 10173: no longer than needed), BENEFICIARY_RECORD_RETENTION_DAYS
(default 1825 = 5 years, long enough for a COA audit of the relief goods)
after the list closed: the family's names, phone, PIN, ID-number hash,
claimant names, complaint notes and messages are removed, and the release
signatures and photos deleted. Kept: counts, items, dates, statuses and
reference numbers, so every figure and audit trail still adds up.
"""
import os
from datetime import timedelta

from sqlalchemy.orm import Session

from core.m4_donation_management.donation_expiry import now_utc
from core.m10_beneficiary_distribution.models import (
    BeneficiaryClaimant, BeneficiaryComplaint, BeneficiaryHousehold, BeneficiaryMessage,
    BeneficiaryRelease, BeneficiaryReportClosure,
)
from core.shared.storage import get_storage
from core.shared.upload_model import Upload, UploadBlob
from core.shared.uploads import register_retention_job


def retention_days() -> int:
    try:
        value = int(os.getenv("BENEFICIARY_ID_RETENTION_DAYS", 30))
    except ValueError:
        return 30
    return value if value > 0 else 30


def purge_id_photos(db: Session) -> int:
    """Delete the ID photos whose retention period is over. Returns how many.
    Does not commit."""
    cutoff = now_utc() - timedelta(days=retention_days())
    homes = (db.query(BeneficiaryHousehold)
             .join(BeneficiaryReportClosure,
                   BeneficiaryReportClosure.report_id == BeneficiaryHousehold.report_id)
             .filter(BeneficiaryReportClosure.closed_at.isnot(None),
                     BeneficiaryReportClosure.closed_at <= cutoff,
                     BeneficiaryHousehold.id_photo_file_id.isnot(None))
             .all())
    if not homes:
        return 0
    file_ids = [h.id_photo_file_id for h in homes]
    now = now_utc()
    for h in homes:
        h.id_photo_file_id = None
        h.id_photo_deleted_at = now
    db.flush()                              # the households let go of the files first
    rows = (db.query(Upload.upload_id, Upload.storage_key)
            .filter(Upload.file_id.in_(file_ids), Upload.purpose == "beneficiary_id").all())
    ids = [r.upload_id for r in rows]
    if ids:
        db.query(UploadBlob).filter(UploadBlob.upload_id.in_(ids)).delete(synchronize_session=False)
        db.query(Upload).filter(Upload.upload_id.in_(ids)).delete(synchronize_session=False)
        db.flush()                          # rows gone first; a file is never deleted while its row remains
    for r in rows:
        get_storage().delete(r.storage_key)
    return len(homes)


register_retention_job("purged_id_photos", purge_id_photos)


REMOVED = "Removed"


def record_retention_days() -> int:
    try:
        value = int(os.getenv("BENEFICIARY_RECORD_RETENTION_DAYS", 1825))
    except ValueError:
        return 1825
    return value if value > 0 else 1825


def _delete_uploads(db: Session, file_ids) -> None:
    file_ids = [f for f in file_ids if f]
    if not file_ids:
        return
    rows = db.query(Upload.upload_id, Upload.storage_key).filter(Upload.file_id.in_(file_ids)).all()
    ids = [r.upload_id for r in rows]
    if ids:
        db.query(UploadBlob).filter(UploadBlob.upload_id.in_(ids)).delete(synchronize_session=False)
        db.query(Upload).filter(Upload.upload_id.in_(ids)).delete(synchronize_session=False)
        db.flush()
    for r in rows:
        get_storage().delete(r.storage_key)


def anonymize_old_records(db: Session) -> int:
    """Anonymise the households of lists closed longer than the record
    retention period. Returns how many. Does not commit."""
    cutoff = now_utc() - timedelta(days=record_retention_days())
    homes = (db.query(BeneficiaryHousehold)
             .join(BeneficiaryReportClosure,
                   BeneficiaryReportClosure.report_id == BeneficiaryHousehold.report_id)
             .filter(BeneficiaryReportClosure.closed_at.isnot(None),
                     BeneficiaryReportClosure.closed_at <= cutoff,
                     BeneficiaryHousehold.anonymized_at.is_(None))
             .limit(500).all())
    if not homes:
        return 0
    now = now_utc()
    ids = [h.household_id for h in homes]
    photo_ids = [h.id_photo_file_id for h in homes]
    for h in homes:
        h.first_name = h.family_name = REMOVED
        h.first_name_norm = h.family_name_norm = REMOVED.lower()
        h.phone = None
        h.lookup_pin_hash = None
        h.id_number_hash = None
        h.no_id_reason = None
        if h.id_photo_file_id is not None:
            h.id_photo_deleted_at = now
        h.id_photo_file_id = None
        h.anonymized_at = now
    db.query(BeneficiaryClaimant).filter(BeneficiaryClaimant.household_id.in_(ids))         .update({BeneficiaryClaimant.full_name: REMOVED}, synchronize_session=False)
    db.query(BeneficiaryComplaint).filter(BeneficiaryComplaint.household_id.in_(ids))         .update({BeneficiaryComplaint.note: None}, synchronize_session=False)
    db.query(BeneficiaryMessage).filter(BeneficiaryMessage.household_id.in_(ids))         .delete(synchronize_session=False)
    releases = db.query(BeneficiaryRelease).filter(BeneficiaryRelease.household_id.in_(ids)).all()
    proofs = []
    for r in releases:
        proofs += [r.signature_file_id, r.photo_file_id]
        r.receiver_name = REMOVED
        r.receiver_relationship = None if r.receiver_type != "Other" else REMOVED
        r.signature_file_id = None
        r.photo_file_id = None
        r.proof_deleted_at = now
    db.flush()                              # rows let go of the files first
    _delete_uploads(db, photo_ids + proofs)
    return len(homes)


register_retention_job("anonymized_beneficiary_records", anonymize_old_records, in_requests=False)
