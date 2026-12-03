"""Module 10 phase 3: "Check my relief status" and "Report a problem" (public).

Rules under test:
  - reference number + phone, or reference number + PIN (walk-ins without
    a phone); one answer for every failure; 5 wrong tries per reference in
    15 minutes, then 429 (lookup and complaints share the count)
  - the answer: registration status (with the rejection reason; a merged
    duplicate never shows the other record's reference), and every release
    that is not voided (date, items, receiver, recorded by); nothing about
    any other family
  - complaints: four types, a note for "Other"; at most 3 open per family;
    CSWS Main Office is told, never the barangay; CSWS Main Office lists
    and resolves them; the family sees the resolution in its status
"""
from core.notifications.notification_model import Notification
from core.m1_user_management.user_rbac_model import User
from tests.beneficiary_helpers import (
    WALK_IN_OK,
    CHECKS,
    db_session, household_id, make_delivery, make_report, register, release, start, verified,
)
from tests.m1_user_management.test_role_flows import ok
from tests.m5_inventory.test_pickup_days_and_runs import _activate_everyone

FAILED = ("We could not find a registration with that reference number and phone number or PIN.")


def _status(client, ref, phone=None, pin=None, expect=200):
    body = {"reference_no": ref}
    if phone is not None:
        body["phone"] = phone
    if pin is not None:
        body["pin"] = pin
    r = client.post("/public/beneficiaries/status", json=body)
    assert r.status_code == expect, r.text
    return r.json()


def _complain(client, ref, phone=None, pin=None, expect=201, **kw):
    body = {"reference_no": ref, "complaint_type": "Not received", **kw}
    if phone is not None:
        body["phone"] = phone
    if pin is not None:
        body["pin"] = pin
    r = client.post("/public/beneficiaries/complaints", json=body)
    assert r.status_code == expect, r.text
    return r.json()


# ---------------------------------------------------------------- lookup
def test_status_with_reference_and_phone(api):
    client, t = api
    rid = make_report()
    dist = start(client, t, make_delivery(rid))["distribution_id"]
    out = register(client, rid, phone="09171230000", first_name="Lorna", family_name="Tan")
    ref, hid = out["reference_no"], household_id(out["reference_no"])
    assert _status(client, ref, phone="0917 123 0000")["status"] == "Pending"
    ok(client.post(f"/beneficiaries/{hid}/verify", headers=t["brgy"], json=CHECKS))
    ok(release(client, t, dist, hid, items=[(1, 5)]), 201)
    voided = ok(release(client, t, dist, hid, items=[(1, 1)], override_reason="Extra"), 201)
    ok(client.post(f"/releases/{voided['release_id']}/void", headers=t["brgy"], json={"reason": "Mistake"}))

    s = _status(client, ref.lower(), phone="09171230000")
    assert s["reference_no"] == ref and s["status"] == "Verified" and s["rejection_reason"] is None
    assert s["barangay_name"] == "Barangay Test" and s["report_label"]
    assert len(s["releases"]) == 1
    rel = s["releases"][0]
    assert rel["receiver_name"] == "Lorna Tan" and rel["recorded_by"] == "brgy Test"
    assert rel["items"] == [{"item_name": "Rice", "unit": "kg", "quantity": 5}]
    assert set(rel) == {"release_no", "released_at", "items", "receiver_name", "recorded_by"}


def test_one_answer_for_every_failure(api):
    client, _ = api
    rid = make_report()
    ref = register(client, rid, phone="09171230001")["reference_no"]
    for body in ({"reference_no": ref, "phone": "09179999999"},
                 {"reference_no": "BEN-2020-999999", "phone": "09171230001"},
                 {"reference_no": "nonsense", "phone": "09171230001"},
                 {"reference_no": ref, "pin": "123456"},
                 {"reference_no": ref, "phone": "not a number"}):
        r = client.post("/public/beneficiaries/status", json=body)
        assert r.status_code == 404 and r.json() == {"detail": FAILED}, body
    assert client.post("/public/beneficiaries/status",
                       json={"reference_no": ref}).status_code == 422          # neither
    assert client.post("/public/beneficiaries/status",
                       json={"reference_no": ref, "phone": "09171230001",
                             "pin": "123456"}).status_code == 422             # both


def test_wrong_tries_lock_the_reference(api):
    client, _ = api
    rid = make_report()
    ref = register(client, rid, phone="09171230002")["reference_no"]
    for _ in range(3):
        _status(client, ref, phone="09170000000", expect=404)
    for _ in range(2):
        _complain(client, ref, phone="09170000000", expect=404)
    r = client.post("/public/beneficiaries/status", json={"reference_no": ref, "phone": "09171230002"})
    assert r.status_code == 429 and "Retry-After" in r.headers
    # Another family's reference is not locked.
    other = register(client, rid, phone="09171230003", first_name="Other")["reference_no"]
    _status(client, other, phone="09171230003")


def test_walk_in_looks_up_with_its_pin(api):
    client, t = api
    rid = make_report()
    dist = start(client, t, make_delivery(rid))["distribution_id"]
    w = ok(client.post(f"/distributions/{dist}/walk-in", headers=t["brgy"], json={
        "first_name": "Walk", "family_name": "In", "sitio_id": 1, "member_count": 2,
        "consent": True, **WALK_IN_OK}), 201)
    ref, pin = w["household"]["reference_no"], w["lookup_pin"]
    assert _status(client, ref, pin=pin)["status"] == "Verified"
    wrong = "000000" if pin != "000000" else "111111"
    _status(client, ref, pin=wrong, expect=404)
    _status(client, ref, phone="09171112233", expect=404)       # no phone on file
    # After the rep adds a phone, both work.
    ok(client.patch(f"/beneficiaries/{w['household']['household_id']}/phone", headers=t["brgy"],
                    json={"phone": "09171112233"}))
    _status(client, ref, phone="09171112233")
    _status(client, ref, pin=pin)


def test_rejected_shows_the_reason_but_never_another_family(api):
    client, t = api
    rid = make_report()
    keep = register(client, rid, phone="09171230010", first_name="Rosa", family_name="Lim")
    dup = register(client, rid, phone="09171230011", first_name="Rosa", family_name="Lim")
    rej = register(client, rid, phone="09171230012", first_name="Other")
    ok(client.post(f"/beneficiaries/{household_id(dup['reference_no'])}/merge", headers=t["brgy"],
                   json={"keep_household_id": household_id(keep["reference_no"])}))
    ok(client.post(f"/beneficiaries/{household_id(rej['reference_no'])}/reject", headers=t["brgy"],
                   json={"reason": "Not a resident of the barangay"}))

    s = _status(client, dup["reference_no"], phone="09171230011")
    assert s["status"] == "Rejected" and keep["reference_no"] not in str(s)
    assert "duplicate" in s["rejection_reason"].lower()
    assert _status(client, rej["reference_no"], phone="09171230012")["rejection_reason"] == \
        "Not a resident of the barangay"


def test_status_says_nothing_about_other_families(api):
    client, t = api
    rid = make_report()
    dist = start(client, t, make_delivery(rid))["distribution_id"]
    mine = register(client, rid, phone="09171230020", first_name="Mine")
    theirs = verified(client, t, rid, first_name="Theirs", family_name="Secret",
                      phone="09171230021")
    ok(release(client, t, dist, theirs, items=[(1, 3)]), 201)
    s = _status(client, mine["reference_no"], phone="09171230020")
    text = str(s)
    assert "Theirs" not in text and "Secret" not in text and "09171230021" not in text
    assert s["releases"] == [] and s["complaints"] == []
    assert set(s) == {"reference_no", "qr_image_base64", "status", "rejection_reason", "registered_at",
                      "report_label", "barangay_name", "releases", "complaints"}


# ------------------------------------------------------------- complaints
def test_complaint_goes_to_csws_only(api):
    client, t = api
    _activate_everyone()
    rid = make_report()
    ref = register(client, rid, phone="09171230030", first_name="Lorna", family_name="Tan")["reference_no"]
    out = _complain(client, ref, phone="09171230030", complaint_type="Wrong quantity",
                    note="We got 2 kg, the list says 5 kg")
    assert out["reference_no"].startswith("CP-") and out["status"] == "Open"

    db = db_session()
    try:
        notes = db.query(Notification).filter(Notification.type == "beneficiary_complaint").all()
        csws = db.query(User).filter(User.email == "csws.test@example.com").one()
        assert {n.user_id for n in notes} == {csws.user_id}
        assert all("Lorna" not in n.message and "Lorna" not in n.title for n in notes)
    finally:
        db.close()
    # The barangay cannot see complaints at all.
    for who in ("brgy", "unit", "admin", "donor"):
        assert client.get("/beneficiary-complaints", headers=t[who]).status_code == 403


def test_complaint_rules(api):
    client, _ = api
    rid = make_report()
    ref = register(client, rid, phone="09171230040")["reference_no"]
    _complain(client, ref, phone="09171230040", complaint_type="Something", expect=422)
    _complain(client, ref, phone="09171230040", complaint_type="Other", expect=422)        # note needed
    _complain(client, ref, phone="09171230040", complaint_type="Other", note="x" * 501, expect=422)
    _complain(client, ref, phone="09171230040", complaint_type="Other", note="The pack was wet")
    _complain(client, ref, phone="09171230040", complaint_type="Claimed by someone else")
    _complain(client, ref, phone="09171230040")
    r = client.post("/public/beneficiaries/complaints",
                    json={"reference_no": ref, "phone": "09171230040", "complaint_type": "Not received"})
    assert r.status_code == 429                                     # 3 open already
    assert r.json()["detail"] == (
        "You already have 3 open complaints. CSWS Main Office is reviewing them; you'll see "
        "the answer here. For urgent concerns, contact the CSWS office.")
    _complain(client, ref, phone="09170000000", expect=404)


def test_complaint_limit_is_configurable(api, monkeypatch):
    client, _ = api
    monkeypatch.setenv("BENEFICIARY_MAX_OPEN_COMPLAINTS", "1")
    ref = register(client, make_report(), phone="09171230041")["reference_no"]
    _complain(client, ref, phone="09171230041")
    r = client.post("/public/beneficiaries/complaints",
                    json={"reference_no": ref, "phone": "09171230041", "complaint_type": "Not received"})
    assert r.status_code == 429 and r.json()["detail"].startswith("You already have 1 open complaint.")


def test_csws_lists_and_resolves(api):
    client, t = api
    rid = make_report()
    ref = register(client, rid, phone="09171230050", first_name="Lorna")["reference_no"]
    c = _complain(client, ref, phone="09171230050", note="Nothing came")
    rows = ok(client.get("/beneficiary-complaints", headers=t["csws"], params={"status": "Open"}))
    assert [x["complaint_id"] for x in rows] == [c["complaint_id"]]
    row = rows[0]
    assert row["household"]["reference_no"] == ref and row["household"]["first_name"] == "Lorna"
    assert row["household"]["barangay_name"] == "Barangay Test" and row["complaint_type"] == "Not received"

    path = f"/beneficiary-complaints/{c['complaint_id']}/resolve"
    assert client.post(path, headers=t["brgy"], json={"resolution_note": "ok"}).status_code == 403
    assert client.post(path, headers=t["csws"], json={"resolution_note": ""}).status_code == 422
    done = ok(client.post(path, headers=t["csws"],
                          json={"resolution_note": "Rice delivered to the family on Dec 3."}))
    assert done["status"] == "Resolved" and done["resolved_by"]
    assert client.post(path, headers=t["csws"], json={"resolution_note": "again"}).status_code == 409
    assert ok(client.get("/beneficiary-complaints", headers=t["csws"],
                         params={"status": "Open"})) == []

    s = _status(client, ref, phone="09171230050")
    assert s["complaints"] == [{"reference_no": c["reference_no"], "complaint_type": "Not received",
                                "release_no": None, "status": "Resolved", "created_at": s["complaints"][0]["created_at"],
                                "resolution_note": "Rice delivered to the family on Dec 3."}]
