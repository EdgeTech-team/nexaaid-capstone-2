"""Module 10 phase 3: the distribution report, CSWS review, resume, returns.

Rules under test:
  - the report is worked out from the records: families served vs affected
    vs registered / verified, released / returned / balance per item,
    walk-ins, proxies, overrides (with reasons), voids, and the verified
    households that received nothing
  - submit: from Ongoing or Needs clarification; a leftover choice is
    required while stock is left; CSWS Main Office is notified
  - Needs clarification: only remarks, the leftover choice and the proof
    photo change; no releases, voids or pack changes; then submit again
  - review: CSWS Main Office only; a note is required for Needs
    clarification; the rep is notified
  - resume: Accepted + "Held for next round" + stock left -> Ongoing,
    audited, CSWS notified; the once-a-day rule still applies
  - "Return to CSWS": a pending return with the per-item balance; CSWS
    Main Office confirms it after accepting the report, with what it
    counted (a reason when different); only then does the report's
    inventory change; never twice
"""
from core.m5_inventory.inventory import expected_stock
from core.m5_inventory.inventory_model import Inventory
from core.m10_beneficiary_distribution.models import Distribution
from core.notifications.notification_model import Notification
from core.shared.audit_log_model import AuditLog
from tests.beneficiary_helpers import (
    WALK_IN_OK,
    add_items, balances, db_session, household_id, make_delivery, make_report, register,
    release, start, verified,
)
from tests.m1_user_management.test_role_flows import ok
from tests.m5_inventory.test_pickup_days_and_runs import _activate_everyone
from tests.reg_helpers import png


def _setup(client, t, lines=((1, 30, 30),)):
    rid = make_report(affected_families=10)
    dist = start(client, t, make_delivery(rid, lines=lines))["distribution_id"]
    return rid, dist


def _submit(client, t, dist, expect=200, who="brgy", **body):
    r = client.post(f"/distributions/{dist}/submit", headers=t[who], json=body)
    assert r.status_code == expect, r.text
    return r.json()


def _review(client, t, dist, decision, note=None, expect=200, who="csws"):
    body = {"decision": decision} if note is None else {"decision": decision, "note": note}
    r = client.post(f"/distributions/{dist}/review", headers=t[who], json=body)
    assert r.status_code == expect, r.text
    return r.json()


def _report(client, t, dist, who="brgy"):
    return ok(client.get(f"/distributions/{dist}/report", headers=t[who]))


def _proof(client, t, who="brgy"):
    r = client.post("/uploads", headers=t[who], data={"purpose": "distribution_proof"},
                    files={"file": ("p.png", png(), "application/octet-stream")})
    assert r.status_code == 201, r.text
    return r.json()["file_id"]


def _stock(item_id, report_id):
    db = db_session()
    try:
        row = db.query(Inventory).filter_by(item_id=item_id, report_id=report_id).first()
        return row.quantity if row else 0
    finally:
        db.close()


# ----------------------------------------------------------------- report
def test_report_is_worked_out_from_the_records(api):
    client, t = api
    add_items()
    rid, dist = _setup(client, t, lines=((1, 30, 30), (2, 20, 20)))
    a = verified(client, t, rid, first_name="Ana", claimants=[{"full_name": "Pia Cruz", "relationship": "Daughter"}])
    b = verified(client, t, rid, first_name="Ben")
    c = verified(client, t, rid, first_name="Cris")                     # never served
    verified(client, t, make_report())                                  # other report: not listed
    ok(release(client, t, dist, a, items=[(1, 5), (2, 2)]), 201)
    cid = ok(client.get(f"/beneficiaries/{a}", headers=t["brgy"]))["claimants"][0]["claimant_id"]
    ok(release(client, t, dist, a, items=[(1, 5)], override_reason="Family of twelve",
               receiver_type="Claimant", claimant_id=cid), 201)
    wrong = ok(release(client, t, dist, b, items=[(1, 3)]), 201)
    ok(client.post(f"/releases/{wrong['release_id']}/void", headers=t["brgy"],
                   json={"reason": "Typed the wrong amount"}))
    ok(release(client, t, dist, b, items=[(1, 2)]), 201)
    walk = ok(client.post(f"/distributions/{dist}/walk-in", headers=t["brgy"], json={
        "first_name": "Walk", "family_name": "In", "sitio_id": 1, "member_count": 2,
        "consent": True, **WALK_IN_OK}), 201)["household"]["household_id"]
    ok(release(client, t, dist, walk, items=[(2, 2)]), 201)

    rep = _report(client, t, dist)
    assert rep["families_served"] == 3 and rep["affected_families"] == 10
    assert rep["registered"] == 4 and rep["verified"] == 4
    items = {i["item_id"]: i for i in rep["items"]}
    assert (items[1]["received"], items[1]["released"], items[1]["balance"]) == (30, 12, 18)
    assert (items[2]["released"], items[2]["balance"]) == (4, 16)
    assert rep["walk_ins"] == 1 and rep["proxies"] == 1
    assert [o["reason"] for o in rep["overrides"]] == ["Family of twelve"]
    assert rep["void_count"] == 1 and rep["voids"][0]["reason"] == "Typed the wrong amount"
    assert [h["household_id"] for h in rep["not_served"]] == [c]
    assert rep["return"] is None and rep["status"] == "Ongoing"
    # CSWS Main Office reads it; another barangay's rep does not.
    ok(client.get(f"/distributions/{dist}/report", headers=t["csws"]))
    assert client.get(f"/distributions/{dist}/report", headers=t["brgy2"]).status_code == 404
    assert client.get(f"/distributions/{dist}/report", headers=t["unit"]).status_code == 403


# ----------------------------------------------------------------- submit
def test_submit_needs_a_leftover_choice_while_stock_is_left(api):
    client, t = api
    _activate_everyone()
    rid, dist = _setup(client, t)
    hid = verified(client, t, rid)
    ok(release(client, t, dist, hid, items=[(1, 10)]), 201)
    _submit(client, t, dist, expect=422, remarks="Done")
    _submit(client, t, dist, expect=422, remarks="Done", leftover_action="Give away")
    out = _submit(client, t, dist, remarks="Smooth distribution at the covered court.",
                  leftover_action="Held for next round", proof_photo_file_id=_proof(client, t))
    assert out["status"] == "Submitted" and out["has_proof_photo"] is True
    assert out["leftover_action"] == "Held for next round" and out["submitted_by"]
    _submit(client, t, dist, expect=409, leftover_action="Held for next round")   # already submitted
    db = db_session()
    try:
        n = db.query(Notification).filter(Notification.type == "distribution_submitted").all()
        assert n and all("Juan" not in x.message for x in n)
        assert {x.entity_id for x in n} == {dist}
    finally:
        db.close()


def test_nothing_left_means_no_leftover_choice(api):
    client, t = api
    rid, dist = _setup(client, t, lines=((1, 5, 5),))
    ok(release(client, t, dist, verified(client, t, rid), items=[(1, 5)]), 201)
    out = _submit(client, t, dist, remarks="All given", leftover_action="Return to CSWS")
    assert out["leftover_action"] is None and out["return"] is None


def test_proof_photo_rules(api):
    client, t = api
    rid, dist = _setup(client, t)
    _submit(client, t, dist, expect=422, leftover_action="Held for next round",
            proof_photo_file_id=_proof(client, t, "brgy2"))                     # not the rep's own
    assert client.post("/uploads", headers=t["csws"], data={"purpose": "distribution_proof"},
                       files={"file": ("p.png", png(), "application/octet-stream")}).status_code == 403
    ok(client.get(f"/distributions/{dist}/report", headers=t["brgy"]))
    photo = _proof(client, t)
    _submit(client, t, dist, leftover_action="Held for next round", proof_photo_file_id=photo)
    for who in ("brgy", "csws"):
        assert client.get(f"/distributions/{dist}/proof-photo", headers=t[who]).status_code == 200
    assert client.get(f"/distributions/{dist}/proof-photo", headers=t["unit"]).status_code == 403


# ----------------------------------------------------------------- review
def test_review_rules_and_notices(api):
    client, t = api
    _activate_everyone()
    rid, dist = _setup(client, t)
    _review(client, t, dist, "Accepted", expect=409)                  # not submitted yet
    _submit(client, t, dist, remarks="First try", leftover_action="Held for next round")
    _review(client, t, dist, "Accepted", who="brgy", expect=403)
    _review(client, t, dist, "Accepted", who="admin", expect=403)
    _review(client, t, dist, "Needs clarification", expect=422)        # note required
    _review(client, t, dist, "Maybe", note="x", expect=422)
    out = _review(client, t, dist, "Needs clarification", note="Please attach the attendance sheet photo.")
    assert out["status"] == "Needs clarification"
    assert out["review_note"] == "Please attach the attendance sheet photo." and out["reviewed_by"]
    db = db_session()
    try:
        notes = db.query(Notification).filter(Notification.type == "distribution_needs_clarification").all()
        assert len(notes) == 1 and "attendance sheet" in notes[0].message
    finally:
        db.close()


def test_needs_clarification_only_edits_the_report(api):
    client, t = api
    rid, dist = _setup(client, t)
    hid, other = verified(client, t, rid), verified(client, t, rid, first_name="Bea")
    rel = ok(release(client, t, dist, hid, items=[(1, 2)]), 201)
    _submit(client, t, dist, remarks="v1", leftover_action="Held for next round")
    _review(client, t, dist, "Needs clarification", note="Explain the leftover")

    assert release(client, t, dist, other, items=[(1, 1)]).status_code == 409
    assert client.post(f"/releases/{rel['release_id']}/void", headers=t["brgy"],
                       json={"reason": "Oops"}).status_code == 409
    assert client.put(f"/distributions/{dist}/pack", headers=t["brgy"],
                      json={"items": [{"item_id": 1, "quantity": 1}]}).status_code == 409
    assert client.post(f"/distributions/{dist}/walk-in", headers=t["brgy"], json={
        "first_name": "Ab", "family_name": "Cd", "sitio_id": 1, "member_count": 1,
        "consent": True, **WALK_IN_OK}).status_code == 409

    out = _submit(client, t, dist, remarks="v2: kept for the next round on the captain's advice",
                  leftover_action="Held for next round", proof_photo_file_id=_proof(client, t))
    assert out["status"] == "Submitted" and out["remarks"].startswith("v2")
    assert _review(client, t, dist, "Accepted")["status"] == "Accepted"
    assert balances(client, t, dist) == {1: 28}


# ----------------------------------------------------------------- resume
def test_resume_held_leftovers(api):
    client, t = api
    _activate_everyone()
    rid, dist = _setup(client, t)
    a, b = verified(client, t, rid), verified(client, t, rid, first_name="Bea")
    ok(release(client, t, dist, a, items=[(1, 10)]), 201)
    assert client.post(f"/distributions/{dist}/resume", headers=t["brgy"]).status_code == 409   # Ongoing
    _submit(client, t, dist, remarks="Round 1", leftover_action="Held for next round")
    assert client.post(f"/distributions/{dist}/resume", headers=t["brgy"]).status_code == 409   # Submitted
    _review(client, t, dist, "Accepted")
    assert client.post(f"/distributions/{dist}/resume", headers=t["csws"]).status_code == 403
    out = ok(client.post(f"/distributions/{dist}/resume", headers=t["brgy"]))
    assert out["status"] == "Ongoing"

    # Round 2 the same day: the once-a-day rule still holds.
    assert release(client, t, dist, a, items=[(1, 1)]).status_code == 409
    ok(release(client, t, dist, a, items=[(1, 1)], override_reason="Second round top-up"), 201)
    ok(release(client, t, dist, b, items=[(1, 19)]), 201)
    _submit(client, t, dist, remarks="Round 2")                         # nothing left
    _review(client, t, dist, "Accepted")
    r = client.post(f"/distributions/{dist}/resume", headers=t["brgy"])
    assert r.status_code == 409

    db = db_session()
    try:
        assert db.query(AuditLog).filter(AuditLog.action == "RESUME DISTRIBUTION").count() == 1
        assert db.query(Notification).filter(Notification.type == "distribution_resumed").count() >= 1
    finally:
        db.close()


def test_no_resume_for_returned_leftovers(api):
    client, t = api
    rid, dist = _setup(client, t)
    _submit(client, t, dist, leftover_action="Return to CSWS")
    _review(client, t, dist, "Accepted")
    assert client.post(f"/distributions/{dist}/resume", headers=t["brgy"]).status_code == 409


# ---------------------------------------------------------------- returns
def test_return_changes_inventory_only_after_confirmation(api):
    client, t = api
    add_items()
    rid, dist = _setup(client, t, lines=((1, 30, 30), (2, 10, 10)))
    ok(release(client, t, dist, verified(client, t, rid), items=[(1, 10), (2, 10)]), 201)
    before = _stock(1, rid)
    db = db_session()
    try:
        formula_before = expected_stock(db).get((1, rid), 0)
    finally:
        db.close()
    out = _submit(client, t, dist, remarks="Leftover rice back to CSWS", leftover_action="Return to CSWS")
    ret = out["return"]
    assert ret["status"] == "Pending" and ret["label"] == "Return pending"
    assert ret["items"] == [{"item_id": 1, "item_name": "Rice", "unit": "kg",
                             "expected_quantity": 20, "counted_quantity": None,
                             "discrepancy_reason": None}]
    assert balances(client, t, dist) == {1: 0, 2: 0}                   # leaves the barangay's balance
    assert _stock(1, rid) == before
    rows = ok(client.get("/distribution-returns", headers=t["csws"], params={"status": "Pending"}))
    assert [r["return_id"] for r in rows] == [ret["return_id"]]

    # Not before the report is accepted.
    path = f"/distribution-returns/{ret['return_id']}/confirm"
    body = {"items": [{"item_id": 1, "counted_quantity": 20}]}
    assert client.post(path, headers=t["csws"], json=body).status_code == 409
    _review(client, t, dist, "Accepted")
    assert _stock(1, rid) == before
    assert client.post(path, headers=t["brgy"], json=body).status_code == 403
    assert client.post(path, headers=t["admin"], json=body).status_code == 403
    done = ok(client.post(path, headers=t["csws"], json=body))
    assert done["status"] == "Confirmed" and done["label"] == "Returned"
    assert _stock(1, rid) == before + 20
    assert client.post(path, headers=t["csws"], json=body).status_code == 409   # never twice
    assert _stock(1, rid) == before + 20
    assert _report(client, t, dist)["return"]["status"] == "Confirmed"

    db = db_session()
    try:
        assert db.query(AuditLog).filter(AuditLog.action == "CONFIRM RETURN").count() == 1
        # m5's rebuild formula (scripts/rebuild_inventory.py) moves with the
        # table, so a rebuild never undoes a confirmed return. (These test
        # deliveries skip the inventory table, so compare the change.)
        assert expected_stock(db)[(1, rid)] == formula_before + 20
    finally:
        db.close()


def test_counted_quantities_can_differ_with_a_reason(api):
    client, t = api
    rid, dist = _setup(client, t)
    ret = _submit(client, t, dist, leftover_action="Return to CSWS")["return"]
    _review(client, t, dist, "Accepted")
    path = f"/distribution-returns/{ret['return_id']}/confirm"
    before = _stock(1, rid)
    assert client.post(path, headers=t["csws"],
                       json={"items": [{"item_id": 1, "counted_quantity": 27}]}).status_code == 422
    assert client.post(path, headers=t["csws"], json={"items": []}).status_code == 422
    assert client.post(path, headers=t["csws"],
                       json={"items": [{"item_id": 2, "counted_quantity": 1}]}).status_code == 422
    done = ok(client.post(path, headers=t["csws"], json={
        "items": [{"item_id": 1, "counted_quantity": 27, "reason": "3 kg spoiled by rain"}]}))
    assert done["items"][0]["counted_quantity"] == 27
    assert done["items"][0]["discrepancy_reason"] == "3 kg spoiled by rain"
    assert _stock(1, rid) == before + 27


def test_changing_the_choice_cancels_the_pending_return(api):
    client, t = api
    rid, dist = _setup(client, t)
    first = _submit(client, t, dist, leftover_action="Return to CSWS")["return"]
    _review(client, t, dist, "Needs clarification", note="Can the barangay keep it?")
    out = _submit(client, t, dist, leftover_action="Held for next round")
    assert out["return"] is None
    assert balances(client, t, dist) == {1: 30}
    rows = ok(client.get("/distribution-returns", headers=t["csws"]))
    assert [(r["return_id"], r["status"]) for r in rows] == [(first["return_id"], "Cancelled")]
    _review(client, t, dist, "Needs clarification", note="On second thought, return it.")
    again = _submit(client, t, dist, leftover_action="Return to CSWS")["return"]
    assert again["status"] == "Pending" and again["return_id"] != first["return_id"]


def test_released_household_ids_are_not_names_in_audit(api):
    client, t = api
    rid, dist = _setup(client, t)
    _submit(client, t, dist, remarks="ok", leftover_action="Return to CSWS")
    db = db_session()
    try:
        row = db.query(AuditLog).filter(AuditLog.action == "SUBMIT DISTRIBUTION").one()
        assert row.entity_id == dist and "Juan" not in str(row.new_value)
        assert db.get(Distribution, dist).status == "Submitted"
    finally:
        db.close()


def test_register_counts_include_pending(api):
    client, t = api
    rid, dist = _setup(client, t)
    register(client, rid, first_name="Pending")
    verified(client, t, rid, first_name="Verified")
    rep = _report(client, t, dist)
    assert (rep["registered"], rep["verified"]) == (2, 1)
    assert household_id  # helper import used elsewhere
