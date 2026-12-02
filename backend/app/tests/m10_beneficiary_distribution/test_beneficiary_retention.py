"""Module 10 phase 4: ID photos are deleted N days after a report's
beneficiary list closes (RA 10173: no personal data longer than needed).

Rules under test:
  - BENEFICIARY_ID_RETENTION_DAYS (default 30) after closed_at, every ID
    photo of that report's households is deleted: the upload row, its copy
    in upload_blobs and the file; the household keeps id_photo_deleted_at
  - an open list (never closed, or reopened) keeps its photos; a list
    closed less than N days ago keeps them
  - release signatures and photos (records) are never deleted
  - it runs through the existing upload clean-up: the donation expiry job
    (POST /donations/expiry/run, and every list that runs it) and uploads
    made without logging in
  - afterwards the ID photo endpoint says it was deleted; staff still see
    that there was one
"""
from datetime import datetime, timedelta, timezone

from core.m10_beneficiary_distribution import retention
from core.m10_beneficiary_distribution.models import BeneficiaryHousehold, BeneficiaryReportClosure
from core.shared.storage import get_storage
from core.shared.upload_model import Upload, UploadBlob
from tests.beneficiary_helpers import (
    db_session, household_id, id_upload, make_delivery, make_report, register, release, start,
    verified,
)
from tests.m1_user_management.test_role_flows import ok


def _closed_days_ago(client, t, rid, days):
    ok(client.post(f"/beneficiaries/reports/{rid}/close", headers=t["csws"]))
    db = db_session()
    try:
        db.get(BeneficiaryReportClosure, rid).closed_at = datetime.now(timezone.utc) - timedelta(days=days)
        db.commit()
    finally:
        db.close()


def _photo(hid):
    db = db_session()
    try:
        h = db.get(BeneficiaryHousehold, hid)
        up = db.query(Upload).filter(Upload.file_id == h.id_photo_file_id).first() \
            if h.id_photo_file_id else None
        return h.id_photo_file_id, h.id_photo_deleted_at, up
    finally:
        db.close()


def _run():
    db = db_session()
    try:
        n = retention.purge_id_photos(db)
        db.commit()
        return n
    finally:
        db.close()


def test_photos_go_after_the_retention_period(api):
    client, t = api
    old, recent, open_ = make_report(), make_report(), make_report()
    dist = start(client, t, make_delivery(old))["distribution_id"]
    h_old = verified(client, t, old)
    h_recent = household_id(register(client, recent)["reference_no"])
    h_open = household_id(register(client, open_)["reference_no"])
    rel = ok(release(client, t, dist, h_old, items=[(1, 1)]), 201)
    _closed_days_ago(client, t, old, 31)
    _closed_days_ago(client, t, recent, 29)

    fid, _, up = _photo(h_old)
    key = up.storage_key
    assert get_storage().path(key).exists()
    assert _run() == 1

    gone_fid, deleted_at, gone_up = _photo(h_old)
    assert gone_fid is None and deleted_at is not None and gone_up is None
    db = db_session()
    try:
        assert db.query(Upload).filter(Upload.file_id == fid).first() is None
        assert db.query(UploadBlob).filter(UploadBlob.upload_id == up.upload_id).first() is None
    finally:
        db.close()
    assert not get_storage().path(key).exists()
    assert _photo(h_recent)[0] is not None and _photo(h_open)[0] is not None

    # The release record and its signature stay.
    assert client.get(f"/releases/{rel['release_id']}/signature", headers=t["brgy"]).status_code == 200
    r = client.get(f"/beneficiaries/{h_old}/id-photo", headers=t["brgy"])
    assert r.status_code == 404 and "retention" in r.json()["detail"]
    row = ok(client.get(f"/beneficiaries/{h_old}", headers=t["admin"]))
    assert row["has_id_photo"] is False and row["id_photo_deleted"] is True
    assert _run() == 0                                            # nothing left to do


def test_retention_days_are_configurable(api, monkeypatch):
    client, t = api
    rid = make_report()
    hid = household_id(register(client, rid)["reference_no"])
    _closed_days_ago(client, t, rid, 8)
    assert _run() == 0
    monkeypatch.setenv("BENEFICIARY_ID_RETENTION_DAYS", "7")
    assert _run() == 1 and _photo(hid)[0] is None


def test_default_is_thirty_days(api):
    assert retention.retention_days() == 30


def test_reopened_list_stops_the_clock(api):
    client, t = api
    rid = make_report()
    hid = household_id(register(client, rid)["reference_no"])
    _closed_days_ago(client, t, rid, 40)
    ok(client.post(f"/beneficiaries/reports/{rid}/reopen", headers=t["csws"]))
    assert _run() == 0 and _photo(hid)[0] is not None


def test_runs_with_the_existing_upload_clean_up(api, monkeypatch):
    client, t = api
    rid = make_report()
    a = household_id(register(client, rid)["reference_no"])
    b = household_id(register(client, rid, first_name="Bea")["reference_no"])
    _closed_days_ago(client, t, rid, 31)
    # 1) The donation expiry job (cron or any list that runs it).
    monkeypatch.setenv("DONATION_CRON_TOKEN", "secret-token")
    out = ok(client.post("/donations/expiry/run", headers={"X-Cron-Token": "secret-token"}))
    assert out["purged_id_photos"] == 2
    assert _photo(a)[0] is None and _photo(b)[0] is None

    # 2) An upload made without logging in runs it too.
    rid2 = make_report()
    c = household_id(register(client, rid2)["reference_no"])
    _closed_days_ago(client, t, rid2, 31)
    id_upload(client)
    assert _photo(c)[0] is None


def test_opening_the_beneficiaries_list_runs_it(api):
    """Phase 4 review: no public traffic needed. A list closed 31 days ago,
    no upload since; the rep opens the Beneficiaries list -> the ID photo is
    gone, the release signature stays."""
    client, t = api
    rid = make_report()
    dist = start(client, t, make_delivery(rid))["distribution_id"]
    hid = verified(client, t, rid)
    rel = ok(release(client, t, dist, hid, items=[(1, 1)]), 201)
    _closed_days_ago(client, t, rid, 31)
    assert _photo(hid)[0] is not None
    rows = ok(client.get("/beneficiaries", headers=t["brgy"]))
    assert _photo(hid)[0] is None
    assert [r["id_photo_deleted"] for r in rows] == [True]
    assert client.get(f"/releases/{rel['release_id']}/signature", headers=t["brgy"]).status_code == 200


def test_the_lazy_expiry_path_runs_it(api):
    """Lists and dashboards that run the donation expiry check on load
    (TEAM_PROGRESS, Oct 9) purge too, e.g. the donor's My giving."""
    client, t = api
    rid = make_report()
    hid = household_id(register(client, rid)["reference_no"])
    _closed_days_ago(client, t, rid, 31)
    ok(client.get("/donations/mine", headers=t["donor"]))
    assert _photo(hid)[0] is None
