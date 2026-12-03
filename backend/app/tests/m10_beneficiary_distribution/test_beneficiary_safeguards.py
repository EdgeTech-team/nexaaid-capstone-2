"""Module 10 safeguards (migration d5f7a9c1e3b6).

Rules under test:
  - once per family per DAY across every delivery; the next day is fine;
    "give again" the same day needs a reason and a photo
  - a photo is required when someone else (Other) receives
  - a retried release (same client_ref) is saved once and answers 200
  - the bigger pack for big families; the find list puts extra-care
    families first
  - verifying needs both checks; a walk-in needs an ID photo or a reason,
    and both checks; a retried walk-in gets a new PIN, not a second record
  - duplicates: similar names, not relatives sharing a family name; the
    same ID number or phone in another report of the same disaster event;
    a head who is another family's claimant
  - the status page's wrong tries: per reference and connection, and per
    connection across references (in the database)
  - text messages queued for the family (Skipped while SMS is off, Sent with
    the log provider)
  - complaints linked to a release; days open; the answer is texted
  - held leftovers have a deadline; "send back now"
  - CSWS warnings in the report; more families registered than affected
  - old records anonymised after the record retention period
"""
from datetime import date, datetime, timedelta, timezone

from core.m10_beneficiary_distribution.models import (
    BeneficiaryHousehold, BeneficiaryMessage, BeneficiaryRelease, BeneficiaryReportClosure, Distribution,
)
from core.m10_beneficiary_distribution.retention import anonymize_old_records
from core.m2_disaster_reporting.report_model import DisasterReport
from core.m1_user_management.user_rbac_model import User
from core.shared.rate_limit_model import RateLimitHit
from core.shared.rate_limits import purge_old_hits
from tests.beneficiary_helpers import (
    CHECKS, WALK_IN_OK, add_items, db_session, household_id, make_delivery, make_report,
    register, release, start, verified,
)
from tests.m1_user_management.test_role_flows import ok
from tests.m5_inventory.test_pickup_days_and_runs import _activate_everyone


def _setup(client, t, rid=None, lines=((1, 50, 50),)):
    rid = rid or make_report(affected_families=10)
    return rid, start(client, t, make_delivery(rid, lines=lines))["distribution_id"]


def _with_db(fn):
    db = db_session()
    try:
        out = fn(db)
        db.commit()
        return out
    finally:
        db.close()


def _messages(hid):
    return _with_db(lambda db: [(m.kind, m.status) for m in db.query(BeneficiaryMessage)
                                .filter_by(household_id=hid).order_by(BeneficiaryMessage.message_id)])


# ------------------------------------------------------------ once a day
def test_once_a_day_across_deliveries_and_fine_the_next_day(api):
    client, t = api
    rid, d1 = _setup(client, t)
    _, d2 = _setup(client, t, rid)
    hid = verified(client, t, rid)
    first = ok(release(client, t, d1, hid, items=[(1, 5)]), 201)
    r = release(client, t, d2, hid, items=[(1, 5)])
    assert r.status_code == 409
    assert r.json()["detail"]["already_received"]["distribution_id"] == d1

    # Tomorrow (the release moved to yesterday): fine again, no reason needed.
    def yesterday(db):
        db.get(BeneficiaryRelease, first["release_id"]).release_day = date.today() - timedelta(days=2)
    _with_db(yesterday)
    second = ok(release(client, t, d2, hid, items=[(1, 5)]), 201)
    assert second["is_override"] is False


def test_other_receiver_needs_a_photo(api):
    client, t = api
    rid, dist = _setup(client, t)
    hid = verified(client, t, rid)
    body = dict(receiver_type="Other", receiver_name="Jose Lim", receiver_relationship="Neighbor")
    r = release(client, t, dist, hid, items=[(1, 1)], photo_file_id=None, **body)
    assert r.status_code == 422 and "photo" in r.json()["detail"].lower()
    ok(release(client, t, dist, hid, items=[(1, 1)], **body), 201)


def test_a_retried_release_is_saved_once(api):
    client, t = api
    rid, dist = _setup(client, t)
    hid = verified(client, t, rid)
    ref = "a1b2c3d4-0000-4000-8000-000000000001"
    first = release(client, t, dist, hid, items=[(1, 5)], client_ref=ref)
    assert first.status_code == 201
    again = release(client, t, dist, hid, items=[(1, 5)], client_ref=ref)
    assert again.status_code == 200 and again.json()["release_id"] == first.json()["release_id"]
    assert _with_db(lambda db: db.query(BeneficiaryRelease).count()) == 1
    # The same request id on another distribution is refused.
    _, d2 = _setup(client, t, rid)
    assert release(client, t, d2, hid, items=[(1, 5)], client_ref=ref).status_code == 409


# -------------------------------------------------------------- packs
def test_big_families_get_the_bigger_pack(api):
    client, t = api
    add_items()
    rid, dist = _setup(client, t, lines=((1, 100, 100), (2, 50, 50)))
    bad = client.put(f"/distributions/{dist}/pack", headers=t["brgy"],
                     json={"items": [{"item_id": 1, "quantity": 5, "large_quantity": 10}]})
    assert bad.status_code == 422                      # bigger pack without "from how many"
    out = ok(client.put(f"/distributions/{dist}/pack", headers=t["brgy"], json={
        "large_family_from": 8,
        "items": [{"item_id": 1, "quantity": 5, "large_quantity": 10}, {"item_id": 2, "quantity": 4}]}))
    assert out["large_family_from"] == 8 and out["pack"][0]["large_quantity"] == 10
    small = verified(client, t, rid, member_count=4)
    big = verified(client, t, rid, first_name="Lorna", family_name="Tan", member_count=9)
    assert [i["quantity"] for i in ok(release(client, t, dist, small), 201)["items"]] == [5, 4]
    assert [i["quantity"] for i in ok(release(client, t, dist, big), 201)["items"]] == [10, 4]


def test_extra_care_families_come_first_in_the_search(api):
    client, t = api
    rid, dist = _setup(client, t)
    verified(client, t, rid, first_name="Ana", family_name="Reyes")
    care = verified(client, t, rid, first_name="Bea", family_name="Reyes", senior_count=1)
    rows = ok(client.get(f"/distributions/{dist}/find", headers=t["brgy"], params={"q": "reyes"}))
    assert rows[0]["household_id"] == care and rows[0]["needs_extra_care"] is True
    # More seniors than people: refused.
    register(client, rid, first_name="Cora", member_count=2, senior_count=3, expect=422)


# --------------------------------------------------------- verification
def test_verify_needs_both_checks(api):
    client, t = api
    hid = household_id(register(client, make_report())["reference_no"])
    for body in ({}, {"identity_checked": True}, {"lives_in_area": True}):
        r = client.post(f"/beneficiaries/{hid}/verify", headers=t["brgy"], json=body)
        assert r.status_code == 422 and "both checks" in r.json()["detail"]
    ok(client.post(f"/beneficiaries/{hid}/verify", headers=t["brgy"], json=CHECKS))


def test_walk_in_needs_an_id_or_a_reason_and_the_checks(api):
    client, t = api
    rid, dist = _setup(client, t)
    base = {"first_name": "Walk", "family_name": "In", "sitio_id": 1, "member_count": 3, "consent": True}
    path = f"/distributions/{dist}/walk-in"
    assert client.post(path, headers=t["brgy"], json={**base, **CHECKS}).status_code == 422
    r = client.post(path, headers=t["brgy"], json={**base, "no_id_reason": "Lost in the flood"})
    assert r.status_code == 422 and "both checks" in r.json()["detail"]
    ref = "b1b2c3d4-0000-4000-8000-000000000002"
    first = ok(client.post(path, headers=t["brgy"], json={**base, **WALK_IN_OK, "client_ref": ref}), 201)
    again = ok(client.post(path, headers=t["brgy"], json={**base, **WALK_IN_OK, "client_ref": ref}), 201)
    assert again["household"]["household_id"] == first["household"]["household_id"]
    assert first["lookup_pin"] and again["lookup_pin"]            # a fresh PIN: the first may be lost
    assert _with_db(lambda db: db.query(BeneficiaryHousehold).count()) == 1
    assert first["household"]["no_id_reason"] == "ID lost in the flood"


# ----------------------------------------------------------- duplicates
def _flag(hid):
    return _with_db(lambda db: (lambda h: (h.possible_duplicate_of_id, h.duplicate_reason))(
        db.get(BeneficiaryHousehold, hid)))


def test_similar_names_but_not_relatives(api):
    client, t = api
    rid = make_report()
    first = household_id(register(client, rid, first_name="Maria", family_name="Dela Cruz")["reference_no"])
    similar = household_id(register(client, rid, first_name="Ma.", family_name="Delacruz")["reference_no"])
    assert _flag(similar) == (first, "Similar name")
    relative = household_id(register(client, rid, first_name="Dan", family_name="Dela Cruz")["reference_no"])
    assert _flag(relative) == (None, None)


def test_head_listed_as_another_familys_claimant(api):
    client, t = api
    rid = make_report()
    husband = household_id(register(client, rid, first_name="Pedro", family_name="Santos",
                                    claimants=[{"full_name": "Rosa Santos", "relationship": "Wife"}])["reference_no"])
    wife = household_id(register(client, rid, first_name="Rosa", family_name="Santos")["reference_no"])
    assert _flag(wife) == (husband, "The family head is listed as a claimant of another family")


def _one_event(*report_ids):
    from core.m2_disaster_reporting.report_model import DisasterEvent

    def link(db):
        unit = db.query(User).filter(User.email == "rico.test@example.com").one()
        ev = DisasterEvent(event_name="Typhoon Test", disaster_type_id=1, created_by_user_id=unit.user_id)
        db.add(ev)
        db.flush()
        for rid in report_ids:
            db.get(DisasterReport, rid).event_id = ev.event_id
    _with_db(link)


def test_same_id_or_phone_in_another_report_of_the_event(api):
    client, t = api
    a, b = make_report(), make_report(barangay_id=2)
    _one_event(a, b)
    first = household_id(register(client, a, first_name="Ana", id_number="0123-4567-89",
                                  phone="09171239901")["reference_no"])
    same_id = household_id(register(client, b, barangay_id=2, sitio_id=None, first_name="Zed",
                                    family_name="Uy", id_number="012345678 9")["reference_no"])
    assert _flag(same_id) == (first, "Same ID number")
    same_phone = household_id(register(client, b, barangay_id=2, sitio_id=None, first_name="Yna",
                                       family_name="Go", phone="09171239901")["reference_no"])
    assert _flag(same_phone)[1].startswith("Same phone number")
    # The ID number itself is never stored.
    assert _with_db(lambda db: "0123" not in (db.get(BeneficiaryHousehold, first).id_number_hash or ""))


# ------------------------------------------------------------ wrong tries
def test_wrong_tries_per_connection_across_references(api):
    client, t = api
    rid = make_report()
    refs = [register(client, rid, first_name=n, family_name="Lim")["reference_no"]
            for n in ("Ana", "Ben", "Cris", "Dina", "Ely")]
    for i in range(20):
        r = client.post("/public/beneficiaries/status",
                        json={"reference_no": refs[i % 5], "phone": "09170000000"})
        assert r.status_code == 404
    r = client.post("/public/beneficiaries/status", json={"reference_no": refs[0], "phone": "09170000000"})
    assert r.status_code == 429
    lookups = RateLimitHit.key.like("BENEFICIARY-LOOKUP%") | RateLimitHit.key.like("beneficiary-lookup%")
    assert _with_db(lambda db: db.query(RateLimitHit).filter(lookups).count()) == 60   # 3 counters x 20
    # Old counts are cleaned up.
    _with_db(lambda db: db.query(RateLimitHit).update(
        {RateLimitHit.at: datetime.now(timezone.utc) - timedelta(days=2)}))
    assert _with_db(purge_old_hits) == 65                                # + 5 registrations


# --------------------------------------------------------------- messages
def test_family_gets_text_messages(api, monkeypatch):
    client, t = api
    rid, dist = _setup(client, t)
    hid = household_id(register(client, rid)["reference_no"])
    assert _messages(hid) == [("registered", "Skipped")]          # SMS off by default
    monkeypatch.setenv("SMS_PROVIDER", "log")
    ok(client.post(f"/beneficiaries/{hid}/verify", headers=t["brgy"], json=CHECKS))
    rel = ok(release(client, t, dist, hid, items=[(1, 5)]), 201)
    ok(client.post(f"/releases/{rel['release_id']}/void", headers=t["brgy"], json={"reason": "Wrong amount"}))
    assert _messages(hid)[1:] == [("verified", "Sent"), ("released", "Sent"), ("release_cancelled", "Sent")]
    body = _with_db(lambda db: db.query(BeneficiaryMessage).filter_by(kind="released").one().body)
    assert rel["release_no"] in body and "5 kg Rice" in body and "Report a problem" in body


# ------------------------------------------------------------- complaints
def test_complaint_about_a_release(api):
    client, t = api
    rid, dist = _setup(client, t)
    hid = verified(client, t, rid, phone="09171239950")
    ref = ok(client.get(f"/beneficiaries/{hid}", headers=t["brgy"]))["reference_no"]
    rel = ok(release(client, t, dist, hid, items=[(1, 5)]), 201)
    proof = {"reference_no": ref, "phone": "09171239950", "complaint_type": "Wrong quantity"}
    bad = client.post("/public/beneficiaries/complaints", json={**proof, "release_no": "RL-2026-999999"})
    assert bad.status_code == 422
    c = ok(client.post("/public/beneficiaries/complaints", json={**proof, "release_no": rel["release_no"]}), 201)
    row = ok(client.get("/beneficiary-complaints", headers=t["csws"]))[0]
    assert row["release"]["release_no"] == rel["release_no"] and row["days_open"] == 0
    assert row["overdue"] is False
    ok(client.post(f"/beneficiary-complaints/{c['complaint_id']}/resolve", headers=t["csws"],
                   json={"resolution_note": "We counted again: 5 kg is right."}))
    assert ("complaint_answered", "Skipped") in _messages(hid)


# ------------------------------------------------------- held leftovers
def test_held_leftovers_have_a_deadline(api):
    client, t = api
    _activate_everyone()
    rid, dist = _setup(client, t)
    a = verified(client, t, rid)
    ok(release(client, t, dist, a, items=[(1, 10)]), 201)
    ok(client.post(f"/distributions/{dist}/submit", headers=t["brgy"],
                   json={"remarks": "Round 1", "leftover_action": "Held for next round"}))
    out = ok(client.post(f"/distributions/{dist}/review", headers=t["csws"], json={"decision": "Accepted"}))
    assert out["hold_until"] is not None

    def expire(db):
        db.get(Distribution, dist).hold_until = datetime.now(timezone.utc) - timedelta(days=1)
    _with_db(expire)
    r = client.post(f"/distributions/{dist}/resume", headers=t["brgy"])
    assert r.status_code == 409 and "send them back" in r.json()["detail"].lower()
    summary = ok(client.get("/dashboard/csws-main", headers=t["csws"]))["beneficiaries"]
    assert summary["held_leftovers_overdue"] == 1
    back = ok(client.post(f"/distributions/{dist}/return-leftovers", headers=t["brgy"]))
    assert back["leftover_action"] == "Return to CSWS" and back["return"]["status"] == "Pending"
    assert back["return"]["items"][0]["expected_quantity"] == 40
    summary = ok(client.get("/dashboard/csws-main", headers=t["csws"]))["beneficiaries"]
    assert summary["held_leftovers_overdue"] == 0


# ------------------------------------------------------- report warnings
def test_report_warns_csws(api):
    client, t = api
    rid, dist = _setup(client, t)
    for n in ("Ana", "Ben", "Cris", "Dina"):
        w = ok(client.post(f"/distributions/{dist}/walk-in", headers=t["brgy"], json={
            "first_name": n, "family_name": "Walk", "sitio_id": 1, "member_count": 2, "consent": True,
            **WALK_IN_OK}), 201)
        ok(release(client, t, dist, w["household"]["household_id"], items=[(1, 1)]), 201)
    rep = ok(client.get(f"/distributions/{dist}/report", headers=t["csws"]))
    text = " ".join(rep["warnings"])
    assert "registered on the spot" in text and "4 walk-ins had no ID photo" in text
    assert len(rep["walk_in_list"]) == 4 and rep["walk_in_list"][0]["no_id_reason"] == "ID lost in the flood"


def test_more_registered_than_affected(api):
    client, t = api
    rid = make_report(affected_families=1)
    register(client, rid, first_name="Ana")
    register(client, rid, first_name="Ben", family_name="Uy")
    assert ok(client.get("/beneficiaries/counts", headers=t["brgy"],
                         params={"report_id": rid}))["over_affected"] is True


# --------------------------------------------------------------- retention
def test_old_records_are_anonymised(api, monkeypatch):
    client, t = api
    rid, dist = _setup(client, t)
    hid = verified(client, t, rid, phone="09171239977",
                   claimants=[{"full_name": "Pedro Cruz", "relationship": "Son"}])
    ref = ok(client.get(f"/beneficiaries/{hid}", headers=t["brgy"]))["reference_no"]
    rel = ok(release(client, t, dist, hid, items=[(1, 5)]), 201)

    def close_long_ago(db):
        db.add(BeneficiaryReportClosure(report_id=rid, closed_at=datetime.now(timezone.utc) - timedelta(days=2000)))
    _with_db(close_long_ago)
    assert _with_db(anonymize_old_records) == 1
    h = ok(client.get(f"/beneficiaries/{hid}", headers=t["brgy"]))
    assert (h["first_name"], h["family_name"], h["phone"]) == ("Removed", "Removed", None)
    assert h["anonymized"] is True and h["claimants"][0]["full_name"] == "Removed"
    r = _with_db(lambda db: (lambda x: (x.receiver_name, x.signature_file_id, x.proof_deleted_at is not None))(
        db.get(BeneficiaryRelease, rel["release_id"])))
    assert r == ("Removed", None, True)
    # The family can no longer look it up; the counts stay.
    assert client.post("/public/beneficiaries/status",
                       json={"reference_no": ref, "phone": "09171239977"}).status_code == 404
    assert ok(client.get(f"/distributions/{dist}", headers=t["brgy"]))["families_served"] == 1
    assert _with_db(anonymize_old_records) == 0


def test_a_broken_clean_up_job_never_breaks_a_public_upload(api, monkeypatch):
    """A guest upload (the registration ID photo) runs the quick clean-up
    jobs. One that fails (e.g. its table is not migrated yet) is skipped and
    logged; slow jobs (texts, anonymising) never run inside the request."""
    from core.shared import uploads
    from tests.reg_helpers import png
    client, _t = api
    ran = []

    def broken(db):
        ran.append("broken")
        raise RuntimeError("relation rate_limit_hits does not exist")

    def slow(db):
        ran.append("slow")
        return 0

    jobs = dict(uploads._RETENTION_JOBS)
    monkeypatch.setattr(uploads, "_RETENTION_JOBS", jobs)
    uploads.register_retention_job("broken", broken)
    uploads.register_retention_job("slow", slow, in_requests=False)
    r = client.post("/uploads", data={"purpose": "beneficiary_id"},
                    files={"file": ("id.png", png("gray"), "application/octet-stream")})
    assert r.status_code == 201, r.text
    assert ran == ["broken"]
    # The scheduled sweep runs the slow ones too.
    db = db_session()
    try:
        out = uploads.run_retention_jobs(db)
    finally:
        db.close()
    assert out["broken"] == 0 and "slow" in ran


def test_a_text_still_pending_from_its_request_is_not_sent_twice(api):
    from datetime import timedelta
    from core.m10_beneficiary_distribution import messages
    from core.m10_beneficiary_distribution.models import BeneficiaryMessage
    from core.m4_donation_management.donation_expiry import now_utc
    client, t = api
    hid = verified(client, t, make_report())
    db = db_session()
    try:
        fresh = BeneficiaryMessage(household_id=hid, kind="released",
                                   body="x", status="Pending")
        old = BeneficiaryMessage(household_id=hid, kind="released",
                                 body="y", status="Pending", created_at=now_utc() - timedelta(minutes=30))
        db.add_all([fresh, old])
        db.commit()
        assert messages.retry_failed(db) == 1          # only the old one
        db.commit()
        db.refresh(fresh)
        assert fresh.status == "Pending" and fresh.attempts == 0
    finally:
        db.close()
