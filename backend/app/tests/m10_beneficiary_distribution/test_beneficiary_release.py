"""Module 10 phase 2: releasing goods to a family, overrides, voids, walk-ins.

Rules under test:
  - HARD RULE: what a distribution releases per item never goes above what
    the barangay received for that delivery
  - one release per household per delivery; a second one is refused with
    who received it and when, unless the rep gives an override reason
  - Verified -> ok; Pending -> only with verify_now; Rejected -> blocked
    with the reason; flagged -> must be resolved first
  - receiver: the head, an allowed claimant, or a typed name + relationship
  - a signature (the rep's own fresh release_signature upload) is required,
    a photo is optional
  - void: same day (Asia/Manila) only, reason required, the quantities come
    back, the row stays, the audit log has it
  - releases and voids only while the distribution is Ongoing
  - walk-ins: same duplicate checks, Verified at once, never rate-limited;
    no phone -> a 6-digit lookup PIN shown once, only its hash stored
  - a rep can add a phone later (audited)
  - a household with a release cannot be rejected or merged away
"""
import re
from datetime import datetime, timedelta, timezone

from core.m10_beneficiary_distribution.models import (
    BeneficiaryHousehold, BeneficiaryRelease, Distribution,
)
from core.shared.audit_log_model import AuditLog
from tests.beneficiary_helpers import (
    WALK_IN_OK,
    CHECKS,
    add_items, add_sitios, balances, db_session, household_id, make_delivery, make_report,
    register, release, signature, start, verified,
)
from tests.m1_user_management.test_role_flows import ok
from tests.reg_helpers import png


def _setup(client, t, lines=((1, 30, 30),), **kw):
    rid = make_report()
    dist = start(client, t, make_delivery(rid, lines=lines))["distribution_id"]
    return rid, dist


def _set(model, pk, **values):
    db = db_session()
    try:
        row = db.get(model, pk)
        for k, v in values.items():
            setattr(row, k, v)
        db.commit()
    finally:
        db.close()


# ------------------------------------------------------------ the basics
def test_release_to_a_verified_household(api):
    client, t = api
    rid, dist = _setup(client, t)
    hid = verified(client, t, rid, first_name="Lorna", family_name="Tan")
    r = ok(release(client, t, dist, hid, items=[(1, 5)]), 201)
    assert re.fullmatch(r"RL-\d{4}-\d{6}", r["release_no"])
    assert r["receiver_type"] == "Head" and r["receiver_name"] == "Lorna Tan"
    assert r["items"] == [{"item_id": 1, "item_name": "Rice", "unit": "kg", "quantity": 5}]
    assert r["is_override"] is False and r["voided_at"] is None
    assert balances(client, t, dist) == {1: 25}
    d = ok(client.get(f"/distributions/{dist}", headers=t["brgy"]))
    assert d["families_served"] == 1


def test_items_default_to_the_family_pack(api):
    client, t = api
    rid, dist = _setup(client, t)
    hid = verified(client, t, rid)
    assert release(client, t, dist, hid).status_code == 422        # no pack yet
    ok(client.put(f"/distributions/{dist}/pack", headers=t["brgy"],
                  json={"items": [{"item_id": 1, "quantity": 3}]}))
    assert ok(release(client, t, dist, hid), 201)["items"][0]["quantity"] == 3


# -------------------------------------------------------- the stock rule
def test_never_more_than_was_received(api):
    client, t = api
    add_items()
    rid, dist = _setup(client, t, lines=((1, 30, 10), (2, 5, 5)))     # 10 kg counted of 30 sent
    a, b, c = (verified(client, t, rid, first_name=n) for n in ("Ana", "Ben", "Cris"))

    r = release(client, t, dist, a, items=[(1, 11)])
    assert r.status_code == 409 and "Rice" in r.json()["detail"] and "10 kg" in r.json()["detail"]
    ok(release(client, t, dist, a, items=[(1, 6), (2, 1)]), 201)
    r = release(client, t, dist, b, items=[(1, 5)])
    assert r.status_code == 409 and "4 kg" in r.json()["detail"]
    # All or nothing: the canned goods line did not go out either.
    assert balances(client, t, dist) == {1: 4, 2: 4}
    ok(release(client, t, dist, b, items=[(1, 4)]), 201)
    assert release(client, t, dist, c, items=[(1, 1)]).status_code == 409
    assert balances(client, t, dist) == {1: 0, 2: 4}
    # An item not on this delivery.
    assert release(client, t, dist, c, items=[(3, 1)]).status_code == 422


def test_bad_item_lines(api):
    client, t = api
    rid, dist = _setup(client, t)
    hid = verified(client, t, rid)
    assert release(client, t, dist, hid, items=[(1, 0)]).status_code == 422
    assert release(client, t, dist, hid, items=[(1, 1), (1, 2)]).status_code == 422
    assert release(client, t, dist, hid, items=[]).status_code == 422


# ---------------------------------------------------- once per day
def test_second_release_needs_an_override_reason(api):
    client, t = api
    rid, dist = _setup(client, t)
    hid = verified(client, t, rid, first_name="Lorna", family_name="Tan")
    first = ok(release(client, t, dist, hid, items=[(1, 5)]), 201)

    r = release(client, t, dist, hid, items=[(1, 5)])
    assert r.status_code == 409
    detail = r.json()["detail"]
    assert detail["already_received"]["release_no"] == first["release_no"]
    assert detail["already_received"]["receiver_name"] == "Lorna Tan"
    assert detail["already_received"]["released_at"] and detail["already_received"]["released_by"]
    assert "already received goods today" in detail["message"].lower()
    assert "give again" in detail["message"].lower()
    # Giving again needs a photo of the receiver too.
    r = release(client, t, dist, hid, items=[(1, 5)], override_reason="Family of 12", photo_file_id=None)
    assert r.status_code == 422 and "photo" in r.json()["detail"].lower()

    assert release(client, t, dist, hid, items=[(1, 5)], override_reason="  ").status_code == 422
    second = ok(release(client, t, dist, hid, items=[(1, 5)],
                        override_reason="Family of 12, second pack approved by captain"), 201)
    assert second["is_override"] is True
    assert second["override_reason"] == "Family of 12, second pack approved by captain"
    assert balances(client, t, dist) == {1: 20}
    # Still one family served.
    assert ok(client.get(f"/distributions/{dist}", headers=t["brgy"]))["families_served"] == 1


def test_override_reason_on_a_first_release_is_not_an_override(api):
    client, t = api
    rid, dist = _setup(client, t)
    hid = verified(client, t, rid)
    r = ok(release(client, t, dist, hid, items=[(1, 1)], override_reason="Just in case"), 201)
    assert r["is_override"] is False and r["override_reason"] is None


def test_override_still_obeys_the_stock_rule(api):
    client, t = api
    rid, dist = _setup(client, t, lines=((1, 10, 10),))
    hid = verified(client, t, rid)
    ok(release(client, t, dist, hid, items=[(1, 8)]), 201)
    assert release(client, t, dist, hid, items=[(1, 3)], override_reason="Big family").status_code == 409


def test_the_database_enforces_once_per_day(api):
    """The partial unique index (household, day), without the API's own check."""
    import pytest
    from sqlalchemy.exc import IntegrityError
    client, t = api
    rid, dist = _setup(client, t)
    hid = verified(client, t, rid)
    first = ok(release(client, t, dist, hid, items=[(1, 1)]), 201)
    db = db_session()
    try:
        row = db.get(BeneficiaryRelease, first["release_id"])
        db.add(BeneficiaryRelease(distribution_id=dist, household_id=hid, receiver_type="Head",
                                  receiver_name="X Y", signature_file_id=row.signature_file_id,
                                  released_by_user_id=row.released_by_user_id, release_day=row.release_day))
        with pytest.raises(IntegrityError):
            db.flush()
        db.rollback()
        # A voided one does not count; an override does not count.
        row = db.get(BeneficiaryRelease, first["release_id"])
        row.voided_at, row.void_reason = datetime.now(timezone.utc), "Wrong family"
        db.add(BeneficiaryRelease(distribution_id=dist, household_id=hid, receiver_type="Head",
                                  receiver_name="X Y", signature_file_id=row.signature_file_id,
                                  released_by_user_id=row.released_by_user_id, release_day=row.release_day))
        db.add(BeneficiaryRelease(distribution_id=dist, household_id=hid, receiver_type="Head",
                                  receiver_name="X Y", signature_file_id=row.signature_file_id,
                                  released_by_user_id=row.released_by_user_id, release_day=row.release_day,
                                  is_override=True, override_reason="ok"))
        db.flush()
        db.rollback()
    finally:
        db.close()


# ---------------------------------------------- household status checks
def test_pending_needs_verify_now(api):
    client, t = api
    rid, dist = _setup(client, t)
    hid = household_id(register(client, rid)["reference_no"])
    r = release(client, t, dist, hid, items=[(1, 1)])
    assert r.status_code == 409 and "verify" in r.json()["detail"].lower()
    ok(release(client, t, dist, hid, items=[(1, 1)], verify_now=True), 201)
    assert ok(client.get(f"/beneficiaries/{hid}", headers=t["brgy"]))["status"] == "Verified"


def test_rejected_is_blocked_with_the_reason(api):
    client, t = api
    rid, dist = _setup(client, t)
    hid = household_id(register(client, rid)["reference_no"])
    ok(client.post(f"/beneficiaries/{hid}/reject", headers=t["brgy"], json={"reason": "Not a resident"}))
    r = release(client, t, dist, hid, items=[(1, 1)], verify_now=True)
    assert r.status_code == 409 and "Not a resident" in r.json()["detail"]


def test_flagged_must_be_resolved_first(api):
    client, t = api
    rid, dist = _setup(client, t)
    register(client, rid)
    dup = household_id(register(client, rid)["reference_no"])
    r = release(client, t, dist, dup, items=[(1, 1)], verify_now=True)
    assert r.status_code == 409 and "duplicate" in r.json()["detail"].lower()


def test_household_of_another_report_or_barangay(api):
    client, t = api
    add_sitios()
    rid, dist = _setup(client, t)
    other_report = verified(client, t, make_report())
    assert release(client, t, dist, other_report, items=[(1, 1)]).status_code == 422
    far = household_id(register(client, make_report(barangay_id=2), barangay_id=2,
                                sitio_id=3)["reference_no"])
    assert release(client, t, dist, far, items=[(1, 1)]).status_code == 404


# -------------------------------------------------------------- receiver
def test_proxy_receivers(api):
    client, t = api
    rid, dist = _setup(client, t)
    hid = verified(client, t, rid, claimants=[{"full_name": "Pedro Cruz", "relationship": "Son"}])
    other = verified(client, t, rid, first_name="Other",
                     claimants=[{"full_name": "Maria Cruz", "relationship": "Wife"}])
    claimant = ok(client.get(f"/beneficiaries/{hid}", headers=t["brgy"]))
    cid = claimant["claimants"][0]["claimant_id"]
    other_cid = ok(client.get(f"/beneficiaries/{other}", headers=t["brgy"]))["claimants"][0]["claimant_id"]

    assert release(client, t, dist, hid, items=[(1, 1)], receiver_type="Claimant",
                   claimant_id=other_cid).status_code == 422
    r = ok(release(client, t, dist, hid, items=[(1, 1)], receiver_type="Claimant", claimant_id=cid), 201)
    assert (r["receiver_name"], r["receiver_relationship"]) == ("Pedro Cruz", "Son")

    assert release(client, t, dist, other, items=[(1, 1)], receiver_type="Other",
                   receiver_name="Jose Lim").status_code == 422          # relationship missing
    r = ok(release(client, t, dist, other, items=[(1, 1)], receiver_type="Other",
                   receiver_name="Jose Lim", receiver_relationship="Neighbor"), 201)
    assert (r["receiver_name"], r["receiver_relationship"]) == ("Jose Lim", "Neighbor")


# ------------------------------------------------- signature and photo
def test_signature_rules(api):
    client, t = api
    rid, dist = _setup(client, t)
    a, b = verified(client, t, rid), verified(client, t, rid, first_name="Bea")

    def go(hid, sig, **kw):
        return client.post(f"/distributions/{dist}/releases", headers=t["brgy"],
                           json={"household_id": hid, "receiver_type": "Head",
                                 "items": [{"item_id": 1, "quantity": 1}],
                                 "signature_file_id": sig, **kw})

    assert client.post(f"/distributions/{dist}/releases", headers=t["brgy"],
                       json={"household_id": a, "receiver_type": "Head",
                             "items": [{"item_id": 1, "quantity": 1}]}).status_code == 422
    assert go(a, "00000000-0000-0000-0000-000000000000").status_code == 422
    assert go(a, signature(client, t["brgy"], "receipt_signature")).status_code == 422
    assert go(a, signature(client, t["brgy2"])).status_code == 422       # someone else's
    sig = signature(client, t["brgy"])
    photo = client.post("/uploads", headers=t["brgy"], data={"purpose": "release_photo"},
                        files={"file": ("p.png", png(), "application/octet-stream")}).json()["file_id"]
    r = ok(go(a, sig, photo_file_id=photo), 201)
    assert r["has_photo"] is True
    assert go(b, sig).status_code == 422                                  # used already
    assert go(b, signature(client, t["brgy"]), photo_file_id=photo).status_code == 422

    # Served to staff who may see the release, never through /uploads to others.
    rel = r["release_id"]
    for who in ("brgy", "csws"):
        assert client.get(f"/releases/{rel}/signature", headers=t[who]).status_code == 200
        assert client.get(f"/releases/{rel}/photo", headers=t[who]).status_code == 200
    assert client.get(f"/releases/{rel}/signature", headers=t["brgy2"]).status_code == 404
    assert client.get(f"/releases/{rel}/signature", headers=t["donor"]).status_code == 403


def test_signature_uploads_are_for_reps(api):
    client, t = api
    from tests.receipt_helpers import image_bytes, upload
    for who in ("csws", "donor"):
        r = upload(client, t[who], "release_signature", image_bytes("PNG"), "s.png")
        assert r.status_code == 403
    assert upload(client, {}, "release_signature", image_bytes("PNG"), "s.png").status_code == 401


# ------------------------------------------------------------------- void
def test_void_gives_the_quantities_back(api):
    client, t = api
    rid, dist = _setup(client, t)
    hid = verified(client, t, rid)
    r = ok(release(client, t, dist, hid, items=[(1, 12)]), 201)
    assert balances(client, t, dist) == {1: 18}

    assert client.post(f"/releases/{r['release_id']}/void", headers=t["brgy"],
                       json={"reason": ""}).status_code == 422
    v = ok(client.post(f"/releases/{r['release_id']}/void", headers=t["brgy"],
                       json={"reason": "Released to the wrong family"}))
    assert v["voided_at"] and v["void_reason"] == "Released to the wrong family"
    assert balances(client, t, dist) == {1: 30}
    assert client.post(f"/releases/{r['release_id']}/void", headers=t["brgy"],
                       json={"reason": "Again"}).status_code == 409
    # The family can receive again, without an override; the row stays.
    ok(release(client, t, dist, hid, items=[(1, 12)]), 201)
    assert ok(client.get(f"/distributions/{dist}", headers=t["brgy"]))["families_served"] == 1
    db = db_session()
    try:
        assert db.query(BeneficiaryRelease).filter_by(household_id=hid).count() == 2
        actions = [a for (a,) in db.query(AuditLog.action)
                   .filter(AuditLog.entity_type == "beneficiary_releases").order_by(AuditLog.log_id)]
        assert actions == ["RELEASE GOODS", "VOID RELEASE", "RELEASE GOODS"]
    finally:
        db.close()
    listed = ok(client.get(f"/distributions/{dist}/releases", headers=t["brgy"]))
    assert [x["voided_at"] is not None for x in listed] == [False, True]   # newest first


def test_void_only_on_the_same_manila_day(api):
    client, t = api
    rid, dist = _setup(client, t)
    hid = verified(client, t, rid)
    r = ok(release(client, t, dist, hid, items=[(1, 1)]), 201)
    manila = timezone(timedelta(hours=8))
    yesterday = datetime.now(manila).replace(hour=23, minute=0) - timedelta(days=1)
    _set(BeneficiaryRelease, r["release_id"], released_at=yesterday.astimezone(timezone.utc))
    out = client.post(f"/releases/{r['release_id']}/void", headers=t["brgy"], json={"reason": "Late"})
    assert out.status_code == 409 and "same day" in out.json()["detail"]


def test_void_by_another_barangay_or_role(api):
    client, t = api
    rid, dist = _setup(client, t)
    hid = verified(client, t, rid)
    r = ok(release(client, t, dist, hid, items=[(1, 1)]), 201)
    path = f"/releases/{r['release_id']}/void"
    assert client.post(path, headers=t["brgy2"], json={"reason": "Mine"}).status_code == 404
    assert client.post(path, headers=t["csws"], json={"reason": "Mine"}).status_code == 403


def test_only_while_ongoing(api):
    client, t = api
    rid, dist = _setup(client, t)
    hid, other = verified(client, t, rid), verified(client, t, rid, first_name="Bea")
    r = ok(release(client, t, dist, hid, items=[(1, 1)]), 201)
    _set(Distribution, dist, status="Submitted")
    assert release(client, t, dist, other, items=[(1, 1)]).status_code == 409
    assert client.post(f"/releases/{r['release_id']}/void", headers=t["brgy"],
                       json={"reason": "Oops"}).status_code == 409
    assert client.put(f"/distributions/{dist}/pack", headers=t["brgy"],
                      json={"items": [{"item_id": 1, "quantity": 1}]}).status_code == 409


def test_a_household_with_goods_cannot_be_rejected_or_merged_away(api):
    client, t = api
    rid, dist = _setup(client, t)
    keep = household_id(register(client, rid)["reference_no"])
    got = household_id(register(client, rid, first_name="Other")["reference_no"])
    ok(client.post(f"/beneficiaries/{got}/verify", headers=t["brgy"], json=CHECKS))
    ok(release(client, t, dist, got, items=[(1, 1)]), 201)
    assert client.post(f"/beneficiaries/{got}/reject", headers=t["brgy"],
                       json={"reason": "Moved"}).status_code == 409
    assert client.post(f"/beneficiaries/{got}/merge", headers=t["brgy"],
                       json={"keep_household_id": keep}).status_code == 409


# ---------------------------------------------------------------- find
def test_find_by_reference_and_by_name(api):
    client, t = api
    add_sitios()
    rid, dist = _setup(client, t)
    a = verified(client, t, rid, first_name="Lorna", family_name="Tan")
    b = household_id(register(client, rid, first_name="Lorenzo", family_name="Tan",
                              sitio_id=2)["reference_no"])
    ok(release(client, t, dist, a, items=[(1, 2)]), 201)
    ref_a = ok(client.get(f"/beneficiaries/{a}", headers=t["brgy"]))["reference_no"]

    hit = ok(client.get(f"/distributions/{dist}/find", headers=t["brgy"], params={"ref": ref_a.lower()}))
    assert [h["household_id"] for h in hit] == [a]
    assert hit[0]["can_release"] is False and hit[0]["already_received"]["receiver_name"] == "Lorna Tan"
    by_name = ok(client.get(f"/distributions/{dist}/find", headers=t["brgy"], params={"q": "tan"}))
    assert [h["household_id"] for h in by_name] == [b, a]
    assert by_name[0]["can_release"] is False and "verify" in by_name[0]["block_reason"].lower()
    in_sitio = ok(client.get(f"/distributions/{dist}/find", headers=t["brgy"],
                             params={"q": "tan", "sitio_id": 2}))
    assert [h["household_id"] for h in in_sitio] == [b]

    # A household of another report is "not registered" here.
    other = verified(client, t, make_report())
    ref_other = ok(client.get(f"/beneficiaries/{other}", headers=t["brgy"]))["reference_no"]
    assert ok(client.get(f"/distributions/{dist}/find", headers=t["brgy"],
                         params={"ref": ref_other})) == []
    assert client.get(f"/distributions/{dist}/find", headers=t["brgy"]).status_code == 422


# ------------------------------------------------------------- walk-ins
def _walk_in(client, t, dist, **kw):
    body = {"first_name": "Walk", "family_name": "In", "sitio_id": 1, "member_count": 4,
            "consent": True, "claimants": [], **WALK_IN_OK, **kw}
    return client.post(f"/distributions/{dist}/walk-in", headers=t["brgy"], json=body)


def test_walk_in_is_verified_at_once(api):
    client, t = api
    rid, dist = _setup(client, t)
    w = ok(_walk_in(client, t, dist, phone="0917 111 2222"), 201)
    h = w["household"]
    assert h["status"] == "Verified" and h["registered_at_distribution"] is True
    assert h["report_id"] == rid and w["lookup_pin"] is None
    ok(release(client, t, dist, h["household_id"], items=[(1, 1)]), 201)
    # Same phone again: refused, the same answer as on the public form.
    r = _walk_in(client, t, dist, phone="09171112222", first_name="Other")
    assert r.status_code == 409 and "already registered" in r.json()["detail"]


def test_walk_in_without_a_phone_gets_a_pin(api):
    client, t = api
    rid, dist = _setup(client, t)
    a = ok(_walk_in(client, t, dist), 201)
    b = ok(_walk_in(client, t, dist, first_name="Second"), 201)        # two without a phone
    assert re.fullmatch(r"\d{6}", a["lookup_pin"]) and re.fullmatch(r"\d{6}", b["lookup_pin"])
    assert a["household"]["phone"] is None and a["household"]["has_lookup_pin"] is True
    db = db_session()
    try:
        row = db.get(BeneficiaryHousehold, a["household"]["household_id"])
        assert row.lookup_pin_hash and a["lookup_pin"] not in row.lookup_pin_hash
        logged = " ".join(str(x.new_value) for x in db.query(AuditLog).all())
        assert a["lookup_pin"] not in logged
    finally:
        db.close()
    # Never shown again.
    again = ok(client.get(f"/beneficiaries/{a['household']['household_id']}", headers=t["brgy"]))
    assert "lookup_pin" not in again and a["lookup_pin"] not in str(again)


def test_walk_in_name_duplicate_waits_for_the_rep(api):
    client, t = api
    rid, dist = _setup(client, t)
    register(client, rid, first_name="Lito", family_name="Reyes")
    w = ok(_walk_in(client, t, dist, first_name="lito", family_name="REYES", phone="09173334444"), 201)
    assert w["household"]["status"] == "Pending" and w["household"]["flagged"] is True
    assert "duplicate" in w["message"].lower()


def test_walk_ins_are_not_rate_limited(api, monkeypatch):
    client, t = api
    monkeypatch.setenv("BENEFICIARY_MAX_PER_IP_HOUR", "2")
    rid, dist = _setup(client, t)
    for n in range(4):
        ok(_walk_in(client, t, dist, first_name=f"Person {chr(65 + n)}"), 201)


def test_walk_in_rules(api):
    client, t = api
    add_sitios()
    rid, dist = _setup(client, t)
    assert _walk_in(client, t, dist, consent=False).status_code == 422
    assert _walk_in(client, t, dist, sitio_id=3).status_code == 422
    assert _walk_in(client, t, dist, phone="123").status_code == 422
    assert client.post(f"/distributions/{dist}/walk-in", headers=t["csws"],
                       json={"first_name": "A", "family_name": "B", "member_count": 1,
                             "consent": True}).status_code == 403
    ok(client.post(f"/beneficiaries/reports/{rid}/close", headers=t["csws"]))
    r = _walk_in(client, t, dist)
    assert r.status_code == 409
    assert r.json()["detail"] == ("The beneficiary list for this report is closed. "
                                  "Ask CSWS Main Office to reopen it.")


def test_closing_the_list_does_not_stop_releases_to_verified_families(api):
    """Phase 2 review: closing only stops new registrations."""
    client, t = api
    rid, dist = _setup(client, t)
    hid = verified(client, t, rid)
    pending = household_id(register(client, rid, first_name="Bea")["reference_no"])
    ok(client.post(f"/beneficiaries/reports/{rid}/close", headers=t["csws"]))
    ok(release(client, t, dist, hid, items=[(1, 2)]), 201)
    ok(release(client, t, dist, pending, items=[(1, 2)], verify_now=True), 201)
    assert balances(client, t, dist) == {1: 26}


def test_disaster_unit_has_no_access_to_distributions(api):
    """Phase 2 review (manuscript 4.2): the Disaster Unit does not handle goods."""
    client, t = api
    rid, dist = _setup(client, t)
    hid = verified(client, t, rid)
    rel = ok(release(client, t, dist, hid, items=[(1, 1)]), 201)["release_id"]
    u = t["unit"]
    for method, path, body in (
        ("get", "/distributions", None),
        ("get", f"/distributions/{dist}", None),
        ("get", f"/distributions/{dist}/releases", None),
        ("get", f"/distributions/{dist}/find?q=juan", None),
        ("post", "/distributions", {"delivery_id": 1}),
        ("put", f"/distributions/{dist}/pack", {"items": [{"item_id": 1, "quantity": 1}]}),
        ("post", f"/distributions/{dist}/releases", {"household_id": hid, "signature_file_id": "x"}),
        ("post", f"/distributions/{dist}/walk-in", {"first_name": "Ab", "family_name": "Cd",
                                                    "member_count": 1, "consent": True}),
        ("post", f"/releases/{rel}/void", {"reason": "Nope"}),
        ("get", f"/releases/{rel}/signature", None),
        ("get", f"/releases/{rel}/photo", None),
    ):
        r = getattr(client, method)(path, headers=u, **({"json": body} if body else {}))
        assert r.status_code == 403, (method, path, r.status_code)


def test_walk_in_id_photo_is_the_reps_upload(api):
    client, t = api
    rid, dist = _setup(client, t)
    up = client.post("/uploads", headers=t["brgy"], data={"purpose": "beneficiary_id"},
                     files={"file": ("id.png", png(), "application/octet-stream")}).json()
    w = ok(_walk_in(client, t, dist, id_photo={"file_id": up["file_id"]}), 201)
    assert w["household"]["has_id_photo"] is True
    other = client.post("/uploads", headers=t["brgy2"], data={"purpose": "beneficiary_id"},
                        files={"file": ("id.png", png(), "application/octet-stream")}).json()
    assert _walk_in(client, t, dist, first_name="Bea",
                    id_photo={"file_id": other["file_id"]}).status_code == 400


def test_rep_adds_a_phone_later(api):
    client, t = api
    rid, dist = _setup(client, t)
    hid = ok(_walk_in(client, t, dist), 201)["household"]["household_id"]
    taken = register(client, rid, phone="09175556666", first_name="Taken")
    assert taken
    r = client.patch(f"/beneficiaries/{hid}/phone", headers=t["brgy"], json={"phone": "09175556666"})
    assert r.status_code == 409
    out = ok(client.patch(f"/beneficiaries/{hid}/phone", headers=t["brgy"], json={"phone": "0917 555 7777"}))
    assert out["phone"] == "09175557777" and out["has_lookup_pin"] is True
    assert client.patch(f"/beneficiaries/{hid}/phone", headers=t["brgy2"],
                        json={"phone": "09175558888"}).status_code == 404
    assert client.patch(f"/beneficiaries/{hid}/phone", headers=t["csws"],
                        json={"phone": "09175558888"}).status_code == 403
    db = db_session()
    try:
        row = (db.query(AuditLog).filter(AuditLog.action == "ADD BENEFICIARY PHONE",
                                         AuditLog.entity_id == hid).one())
        assert "5557777" not in str(row.new_value) and "5557777" not in str(row.old_value)
    finally:
        db.close()


# ---------------------------------------- phone rules (11 digits, starts 09)
BAD_PHONES = ("091712345678",   # 12 digits
              "0917123456",     # 10 digits
              "0917abc4567",    # letters
              "08171234567",    # not 09
              "9171234567")     # missing the 0


def test_every_phone_input_takes_only_09_and_11_digits(api):
    """Public registration, walk-in and "add phone later" use the same rule
    as the app (core/shared clean_ph_mobile); the stored number is
    09XXXXXXXXX."""
    client, t = api
    rid, dist = _setup(client, t)
    hid = ok(_walk_in(client, t, dist), 201)["household"]["household_id"]
    for bad in BAD_PHONES:
        assert register(client, rid, expect=422, phone=bad)
        assert _walk_in(client, t, dist, first_name="Bea", phone=bad).status_code == 422, bad
        assert client.patch(f"/beneficiaries/{hid}/phone", headers=t["brgy"],
                            json={"phone": bad}).status_code == 422, bad
    out = ok(client.patch(f"/beneficiaries/{hid}/phone", headers=t["brgy"], json={"phone": "09175550000"}))
    assert out["phone"] == "09175550000"
    w = ok(_walk_in(client, t, dist, first_name="Cy", phone="+639175550001"), 201)
    assert w["household"]["phone"] == "09175550001"
