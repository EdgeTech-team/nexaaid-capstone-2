"""Module 10 phase 1: public household registration (landing page).

Rules under test:
  - one household per report; new households are Pending with a reference
    number BEN-YYYY-000123 worked out from the id
  - names are stored as typed and normalized (trimmed, lower case)
  - same phone in the same report -> 409; in another report -> fine
  - same head name + barangay + sitio in the same report -> saved, flagged
    "possible duplicate" with a link to the earlier record
  - only validated, open (not closed, not deleted) reports of that barangay
  - sitio must be in the barangay; consent is required; ID photo required
  - the ID photo is never served by GET /uploads and never purged as an
    unclaimed upload once it belongs to a household
  - BENEFICIARY_MAX_PER_IP_HOUR (default 20) per connection; hidden bot field
  - the response says nothing about any other family; no names or phone
    numbers in the server logs
"""
import logging
from datetime import timedelta

from core.m10_beneficiary_distribution.models import (
    BeneficiaryClaimant, BeneficiaryHousehold, BeneficiaryReportClosure,
)
from core.shared.upload_model import Upload
from core.shared.uploads import purge_unclaimed
from tests.beneficiary_helpers import (
    CHECKS,
    add_sitios, db_session, household_id, id_upload, make_report, register, registration,
)
from tests.m1_user_management.test_role_flows import ok


def _household(hid) -> BeneficiaryHousehold:
    db = db_session()
    try:
        h = db.get(BeneficiaryHousehold, hid)
        db.expunge(h)
        return h
    finally:
        db.close()


# --------------------------------------------------------------- happy path
def test_registration_is_pending_with_a_reference_number(api):
    client, _ = api
    rid = make_report()
    out = register(client, rid, first_name="  Maria  Clara ", family_name="DE LA  Cruz",
                   claimants=[{"full_name": "Pedro Dela Cruz", "relationship": "Son"}])

    assert out["status"] == "Pending"
    assert out["reference_no"].startswith("BEN-20") and out["reference_no"].endswith("-000001")
    assert set(out) == {"reference_no", "status", "message", "lookup_hint", "qr_image_base64"}
    # The QR holds the reference number only (decoded by its PNG header here).
    import base64
    assert base64.b64decode(out["qr_image_base64"]).startswith(b"\x89PNG")

    h = _household(household_id(out["reference_no"]))
    assert (h.first_name, h.family_name) == ("Maria Clara", "DE LA Cruz")
    assert (h.first_name_norm, h.family_name_norm) == ("maria clara", "de la cruz")
    assert h.consent_at is not None and h.possible_duplicate_of_id is None
    assert h.registered_at_distribution is False and h.member_count == 5
    db = db_session()
    try:
        assert [c.full_name for c in db.query(BeneficiaryClaimant).all()] == ["Pedro Dela Cruz"]
    finally:
        db.close()


def test_phone_is_normalized(api):
    client, _ = api
    rid = make_report()
    out = register(client, rid, phone="+63 917 555 1234")
    assert _household(household_id(out["reference_no"])).phone == "09175551234"


# ---------------------------------------------------------- required fields
def test_consent_is_required(api):
    client, _ = api
    rid = make_report()
    register(client, rid, expect=422, consent=False)


def test_public_registration_requires_a_phone(api):
    client, _ = api
    rid = make_report()
    register(client, rid, expect=422, phone=None)
    register(client, rid, expect=422, phone="12345")


def test_id_photo_is_required_and_must_be_the_uploaders(api):
    client, _ = api
    rid = make_report()
    register(client, rid, expect=422, id_photo=None)
    up = id_upload(client)
    bad = {"file_id": up["file_id"], "claim_token": "wrong"}
    assert register(client, rid, expect=400, id_photo=bad)["detail"].startswith("The uploaded ID")
    # A file of another purpose cannot be used.
    other = client.post("/uploads", data={"purpose": "id_front"},
                        files={"file": ("a.png", open_png(), "application/octet-stream")}).json()
    register(client, rid, expect=400, id_photo={"file_id": other["file_id"],
                                               "claim_token": other["claim_token"]})
    # One upload, one household.
    register(client, rid, id_photo=up)
    register(client, rid, expect=400, id_photo=up)


def open_png():
    from tests.reg_helpers import png
    return png()


def test_household_size_limits(api):
    client, _ = api
    rid = make_report()
    register(client, rid, expect=422, member_count=0)
    register(client, rid, expect=422, member_count=51)


def test_names_must_be_names(api):
    client, _ = api
    rid = make_report()
    register(client, rid, expect=422, first_name="J0hn")
    register(client, rid, expect=422, family_name="")


def test_too_many_claimants(api):
    client, _ = api
    rid = make_report()
    many = [{"full_name": f"Member {chr(65 + i)}", "relationship": "Son"} for i in range(11)]
    register(client, rid, expect=422, claimants=many)


def test_relationship_comes_from_the_standard_list(api):
    client, _ = api
    rid = make_report()
    bad = [{"full_name": "Pedro Cruz", "relationship": "Kumpare"}]
    register(client, rid, expect=422, claimants=bad)
    # Any letter case is stored as the list spells it.
    hid = household_id(register(client, rid, claimants=[
        {"full_name": "Pedro Cruz", "relationship": "  son-IN-law "}])["reference_no"])
    db = db_session()
    try:
        rows = db.query(BeneficiaryClaimant).filter_by(household_id=hid).all()
        assert [c.relationship_to_head for c in rows] == ["Son-in-law"]
    finally:
        db.close()


# ------------------------------------------------------- report and place
def test_only_validated_open_reports_of_that_barangay(api):
    client, _ = api
    add_sitios()
    pending = make_report(status="Pending")
    deleted = make_report(deleted=True)
    other_barangay = make_report(barangay_id=2)
    register(client, pending, expect=422)
    register(client, deleted, expect=422)
    register(client, other_barangay, expect=422)          # barangay 1 sent, report is in 2
    register(client, 99999, expect=422)


def test_closed_report_refuses_registration(api):
    client, t = api
    rid = make_report()
    ok(client.post(f"/beneficiaries/reports/{rid}/close", headers=t["csws"]))
    r = client.post("/public/beneficiaries", json=registration(client, rid))
    assert r.status_code == 409 and "closed" in r.json()["detail"].lower()


def test_sitio_must_be_in_the_barangay(api):
    client, _ = api
    add_sitios()
    rid = make_report()
    register(client, rid, expect=422, sitio_id=3)    # Sitio Far is in Barangay Two
    register(client, rid, sitio_id=2)


def test_sitio_is_required_when_the_barangay_has_sitios(api):
    client, _ = api
    rid = make_report()
    register(client, rid, expect=422, sitio_id=None)


def test_open_reports_for_the_form(api):
    client, t = api
    add_sitios()
    open_id = make_report()
    make_report(status="Pending")
    make_report(barangay_id=2)
    closed = make_report()
    ok(client.post(f"/beneficiaries/reports/{closed}/close", headers=t["csws"]))
    rows = ok(client.get("/public/beneficiaries/reports", params={"barangay_id": 1}))
    assert [r["report_id"] for r in rows] == [open_id]
    assert set(rows[0]) == {"report_id", "label", "created_at"}


# --------------------------------------------------------------- duplicates
def test_same_phone_in_the_same_report_is_refused(api):
    client, _ = api
    rid = make_report()
    register(client, rid, phone="09170001111")
    r = client.post("/public/beneficiaries",
                    json=registration(client, rid, phone="0917 000 1111", first_name="Other"))
    assert r.status_code == 409
    # The answer does not say who registered with it.
    assert "Juan" not in r.text and "Dela Cruz" not in r.text
    # Another report: fine.
    register(client, make_report(), phone="09170001111")


def test_same_name_barangay_sitio_is_saved_but_flagged(api):
    client, _ = api
    rid = make_report()
    first = register(client, rid, first_name="Juan", family_name="Dela Cruz")
    second = register(client, rid, first_name=" juan ", family_name="DELA  CRUZ")
    assert second["status"] == "Pending"
    assert "Juan" not in str(second) and first["reference_no"] not in str(second)

    h = _household(household_id(second["reference_no"]))
    assert h.possible_duplicate_of_id == household_id(first["reference_no"])
    assert h.flagged

    # Another sitio: flagged too ("Same name, another sitio"); another report
    # (not of the same disaster event): not a duplicate.
    add_sitios()
    other_sitio = register(client, rid, sitio_id=2)
    other_report = register(client, make_report())
    flagged = _household(household_id(other_sitio["reference_no"]))
    assert flagged.possible_duplicate_of_id == household_id(first["reference_no"])
    assert flagged.duplicate_reason == "Same name, another sitio"
    assert _household(household_id(other_report["reference_no"])).possible_duplicate_of_id is None


# ----------------------------------------------------- ID photo privacy
def test_id_photo_is_not_served_by_the_upload_endpoint(api):
    client, t = api
    rid = make_report()
    body = registration(client, rid)
    ok(client.post("/public/beneficiaries", json=body), 201)
    fid = body["id_photo"]["file_id"]
    for headers in ({}, t["brgy"], t["csws"], t["donor"]):
        assert client.get(f"/uploads/{fid}", headers=headers).status_code == 404


def test_household_id_photo_survives_the_unclaimed_purge(api):
    client, _ = api
    rid = make_report()
    kept = registration(client, rid)
    ok(client.post("/public/beneficiaries", json=kept), 201)
    abandoned = id_upload(client)

    db = db_session()
    try:
        purge_unclaimed(db, older_than=timedelta(seconds=-60))   # everything counts as old
        db.commit()
        ids = {u.file_id for u in db.query(Upload).all()}
    finally:
        db.close()
    assert kept["id_photo"]["file_id"] in ids
    assert abandoned["file_id"] not in ids


# -------------------------------------------------------------- abuse
def test_registrations_per_connection_are_limited(api, monkeypatch):
    client, _ = api
    monkeypatch.setenv("BENEFICIARY_MAX_PER_IP_HOUR", "3")
    rid = make_report()
    for _ in range(3):
        register(client, rid)
    r = client.post("/public/beneficiaries", json=registration(client, rid))
    assert r.status_code == 429 and "Retry-After" in r.headers


def test_default_limit_is_twenty(api):
    from core.m10_beneficiary_distribution import limits
    assert limits.max_per_ip_hour() == 20


def test_bot_field_saves_nothing(api):
    client, _ = api
    rid = make_report()
    r = client.post("/public/beneficiaries",
                    json={**registration(client, rid), "website": "http://spam"})
    assert r.status_code == 201
    db = db_session()
    try:
        assert db.query(BeneficiaryHousehold).count() == 0
    finally:
        db.close()


def test_no_names_or_phones_in_the_logs(api, caplog):
    client, _ = api
    rid = make_report()
    caplog.set_level(logging.DEBUG)
    register(client, rid, first_name="Zenaida", family_name="Quisumbing", phone="09179998888")
    register(client, rid, first_name="Zenaida", family_name="Quisumbing", expect=201)  # flagged
    client.post("/public/beneficiaries",
                json=registration(client, rid, phone="09179998888"))                    # 409
    text = caplog.text.lower()
    assert "zenaida" not in text and "quisumbing" not in text and "9998888" not in text


def test_closure_row_is_not_needed_for_an_open_report(api):
    client, _ = api
    rid = make_report()
    register(client, rid)
    db = db_session()
    try:
        assert db.get(BeneficiaryReportClosure, rid) is None
    finally:
        db.close()


def test_saved_id_photos_do_not_count_as_waiting_uploads(api):
    """F-14 refuses uploads made before login while unclaimed files exceed
    200 MB. ID photos a household already uses are not waiting to be
    claimed, so they must not fill that cap."""
    from core.shared.uploads import unclaimed_bytes
    client, _ = api
    rid = make_report()
    register(client, rid)
    waiting = id_upload(client)
    db = db_session()
    try:
        size = db.query(Upload).filter(Upload.file_id == waiting["file_id"]).one().size_bytes
        assert unclaimed_bytes(db) == size
    finally:
        db.close()


def test_taken_phone_answer_reveals_nothing(api):
    """Phase 1 review: the same 409 for a Pending, Verified or Rejected
    record, with no status, name or reference number in the body."""
    client, t = api
    rid = make_report()
    first = register(client, rid, phone="09170002222", first_name="Lorna", family_name="Tan")
    hid = household_id(first["reference_no"])
    bodies = []
    for step in (None, "verify", "reject"):
        if step == "verify":
            ok(client.post(f"/beneficiaries/{hid}/verify", headers=t["brgy"], json=CHECKS))
        if step == "reject":
            ok(client.post(f"/beneficiaries/{hid}/reject", headers=t["brgy"],
                           json={"reason": "Moved away"}))
        r = client.post("/public/beneficiaries",
                        json=registration(client, rid, phone="09170002222"))
        assert r.status_code == 409
        bodies.append(r.text)
    assert len(set(bodies)) == 1
    assert r.json() == {"detail": "This number is already registered for this disaster. "
                                  "Check your relief status or contact your barangay."}
    text = bodies[0].lower()
    for word in ("pending", "verified", "rejected", "lorna", "tan", "ben-", first["reference_no"].lower()):
        assert word not in text, word


def test_rep_gets_one_grouped_notice_without_names(api):
    """Phase 1 review: the rep(s) of that barangay get one notice per report,
    updated while unread ("3 new families registered for ..."), linked to
    the report; nobody else is told, and no names are in it."""
    from core.notifications.notification_model import Notification
    from core.m1_user_management.user_rbac_model import User
    from tests.m5_inventory.test_pickup_days_and_runs import _activate_everyone
    client, t = api
    _activate_everyone()
    add_sitios()
    rid = make_report()
    register(client, rid, first_name="Lorna", family_name="Tan")
    register(client, rid, first_name="Mario", family_name="Go")
    register(client, rid, first_name="Nena", family_name="Uy")
    other = make_report(barangay_id=2)
    register(client, other, barangay_id=2, sitio_id=3)

    db = db_session()
    try:
        brgy = db.query(User).filter(User.email == "ana.test@example.com").one()
        brgy2 = db.query(User).filter(User.email == "brgy2.test@example.com").one()
        rows = db.query(Notification).filter(Notification.type == "beneficiaries_registered").all()
        mine = [n for n in rows if n.user_id == brgy.user_id]
        theirs = [n for n in rows if n.user_id == brgy2.user_id]
        assert {n.user_id for n in rows} == {brgy.user_id, brgy2.user_id}
    finally:
        db.close()
    assert len(mine) == 1
    n = mine[0]
    assert n.title.startswith("3 new families registered for #") and "Barangay Test" in n.title
    assert (n.entity_type, n.entity_id) == ("beneficiary_report", rid)
    for name in ("Lorna", "Tan", "Mario", "Nena", "0917"):
        assert name not in n.title and name not in n.message
    assert len(theirs) == 1 and theirs[0].title.startswith("1 new family registered for #")
    # Once read, the next registration is a new notice.
    db = db_session()
    try:
        db.query(Notification).filter(Notification.notification_id == n.notification_id) \
            .update({Notification.is_read: True})
        db.commit()
    finally:
        db.close()
    register(client, rid, first_name="Olga", family_name="Sy")
    db = db_session()
    try:
        assert db.query(Notification).filter(Notification.type == "beneficiaries_registered",
                                             Notification.user_id == brgy.user_id).count() == 2
    finally:
        db.close()
