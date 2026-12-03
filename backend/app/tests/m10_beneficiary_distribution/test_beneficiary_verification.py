"""Module 10 phase 1: the Barangay Receiving Representative verifies
households; CSWS Main Office closes and reopens a report's list.

Rules under test:
  - a rep sees and acts on its own barangay only: every endpoint answers
    404 for a household of another barangay (as GET /deliveries/{id})
  - CSWS Main Office sees every barangay; the Administrator may read but
    not act; donors and the public get nothing
  - list filters (report, sitio, status, flagged, q) and paging
  - Verify (Pending only, not while flagged), Reject (reason required),
    Reopen (Rejected -> Pending, duplicate checks run again), Merge (keep
    one, reject the other as its duplicate), Not a duplicate
  - counts: registered / verified / affected_families ("—" -> null)
  - the ID photo for staff, through the household
  - close / reopen the beneficiary list: CSWS Main Office only, audited;
    the reopen answer says how many ID photos stay deleted
"""
from datetime import datetime, timezone

from core.m10_beneficiary_distribution.models import BeneficiaryHousehold
from core.shared.audit_log_model import AuditLog
from tests.beneficiary_helpers import (
    CHECKS,
    add_sitios, db_session, household_id, make_report, register,
)
from tests.m1_user_management.test_role_flows import ok


def _hid(client, rid, **kw) -> int:
    return household_id(register(client, rid, **kw)["reference_no"])


def _get(client, t, hid, who="brgy"):
    return ok(client.get(f"/beneficiaries/{hid}", headers=t[who]))


# ------------------------------------------------------------ scoping
def test_rep_sees_only_its_own_barangay(api):
    client, t = api
    add_sitios()
    mine = _hid(client, make_report())
    theirs = _hid(client, make_report(barangay_id=2), barangay_id=2, sitio_id=3)

    rows = ok(client.get("/beneficiaries", headers=t["brgy"]))
    assert [r["household_id"] for r in rows] == [mine]
    rows2 = ok(client.get("/beneficiaries", headers=t["brgy2"]))
    assert [r["household_id"] for r in rows2] == [theirs]
    # Asking for the other barangay's report gives nothing, not an error.
    other_report = rows2[0]["report_id"]
    assert ok(client.get("/beneficiaries", headers=t["brgy"],
                         params={"report_id": other_report})) == []


def test_every_rep_endpoint_hides_other_barangays(api):
    client, t = api
    add_sitios()
    rid2 = make_report(barangay_id=2)
    theirs = _hid(client, rid2, barangay_id=2, sitio_id=3)
    keep = _hid(client, rid2, barangay_id=2, sitio_id=3, first_name="Other")
    calls = [
        ("get", f"/beneficiaries/{theirs}", None),
        ("get", f"/beneficiaries/{theirs}/id-photo", None),
        ("post", f"/beneficiaries/{theirs}/verify", {}),
        ("post", f"/beneficiaries/{theirs}/reject", {"reason": "Not a resident"}),
        ("post", f"/beneficiaries/{theirs}/reopen", {}),
        ("post", f"/beneficiaries/{theirs}/merge", {"keep_household_id": keep}),
        ("post", f"/beneficiaries/{theirs}/not-duplicate", {}),
    ]
    for method, path, body in calls:
        r = getattr(client, method)(path, headers=t["brgy"], **({"json": body} if body is not None else {}))
        assert r.status_code == 404, (path, r.status_code, r.text)
    counts = ok(client.get("/beneficiaries/counts", headers=t["brgy"], params={"report_id": rid2}))
    assert counts["registered"] == 0
    assert _get(client, t, theirs, "brgy2")["status"] == "Pending"   # nothing changed


def test_csws_sees_all_admin_reads_only_others_get_nothing(api):
    client, t = api
    add_sitios()
    a = _hid(client, make_report())
    b = _hid(client, make_report(barangay_id=2), barangay_id=2, sitio_id=3)
    assert {r["household_id"] for r in ok(client.get("/beneficiaries", headers=t["csws"]))} == {a, b}
    assert {r["household_id"] for r in ok(client.get("/beneficiaries", headers=t["admin"]))} == {a, b}
    assert client.post(f"/beneficiaries/{a}/verify", headers=t["admin"], json=CHECKS).status_code == 403
    for who in ("donor", "cmo", "drrmo"):
        assert client.get("/beneficiaries", headers=t[who]).status_code == 403
    assert client.get("/beneficiaries").status_code == 401


def test_rep_without_barangay_is_refused(api):
    client, t = api
    from tests.m8_delivery_tracking.test_handover_receipt import _rep
    loose = _rep(client, "loose")
    assert client.get("/beneficiaries", headers=loose).status_code == 403


# ----------------------------------------------------- list and filters
def test_filters_and_paging(api):
    client, t = api
    add_sitios()
    rid, rid_b = make_report(), make_report()
    a = _hid(client, rid, first_name="Ana", family_name="Santos")
    b = _hid(client, rid, first_name="Ben", family_name="Reyes", sitio_id=2)
    c = _hid(client, rid, first_name="ana", family_name="SANTOS")          # flagged
    d = _hid(client, rid_b, first_name="Dan", family_name="Cruz")
    ok(client.post(f"/beneficiaries/{b}/verify", headers=t["brgy"], json=CHECKS))

    def ids(**params):
        return [r["household_id"] for r in ok(client.get("/beneficiaries", headers=t["brgy"],
                                                         params=params))]
    assert ids(report_id=rid) == [c, b, a]          # newest first
    assert ids(report_id=rid, sitio_id=2) == [b]
    assert ids(status="Verified") == [b]
    assert ids(flagged="true") == [c]
    assert ids(q="santos") == [c, a]
    assert ids(q=f"BEN-") == [d, c, b, a]
    r = client.get("/beneficiaries", headers=t["brgy"], params={"limit": 2, "offset": 1})
    assert r.headers["X-Total-Count"] == "4" and [x["household_id"] for x in r.json()] == [c, b]
    assert client.get("/beneficiaries", headers=t["brgy"],
                      params={"status": "Nope"}).status_code == 422


def test_list_row_shape(api):
    client, t = api
    rid = make_report()
    first = _hid(client, rid, claimants=[{"full_name": "Lito Cruz", "relationship": "Son"}])
    dup = _hid(client, rid)
    row = _get(client, t, dup)
    assert row["flagged"] is True
    assert row["possible_duplicate_of"]["household_id"] == first
    assert row["possible_duplicate_of"]["reference_no"].endswith(f"{first:06d}")
    assert row["has_id_photo"] is True and row["sitio_name"] == "Sitio Test"
    assert row["barangay_name"] == "Barangay Test" and row["report_label"]
    claimants = _get(client, t, first)["claimants"]
    assert [(c["full_name"], c["relationship"]) for c in claimants] == [("Lito Cruz", "Son")]
    assert isinstance(claimants[0]["claimant_id"], int)


# ----------------------------------------------------------- actions
def test_verify_and_reject_and_reopen(api):
    client, t = api
    rid = make_report()
    hid = _hid(client, rid)
    v = ok(client.post(f"/beneficiaries/{hid}/verify", headers=t["brgy"], json=CHECKS))
    assert v["status"] == "Verified" and v["verified_at"]
    assert client.post(f"/beneficiaries/{hid}/verify", headers=t["brgy"], json=CHECKS).status_code == 409

    assert client.post(f"/beneficiaries/{hid}/reject", headers=t["brgy"],
                       json={"reason": " "}).status_code == 422
    rej = ok(client.post(f"/beneficiaries/{hid}/reject", headers=t["brgy"],
                         json={"reason": "Not a resident of the barangay"}))
    assert rej["status"] == "Rejected" and rej["rejection_reason"] == "Not a resident of the barangay"
    assert client.post(f"/beneficiaries/{hid}/verify", headers=t["brgy"], json=CHECKS).status_code == 409
    assert client.post(f"/beneficiaries/{hid}/reject", headers=t["brgy"],
                       json={"reason": "Again"}).status_code == 409

    re = ok(client.post(f"/beneficiaries/{hid}/reopen", headers=t["brgy"]))
    assert re["status"] == "Pending" and re["rejection_reason"] is None
    assert client.post(f"/beneficiaries/{hid}/reopen", headers=t["brgy"]).status_code == 409

    db = db_session()
    try:
        actions = [a for (a,) in db.query(AuditLog.action)
                   .filter(AuditLog.entity_type == "beneficiary_households",
                           AuditLog.entity_id == hid).order_by(AuditLog.log_id)]
        assert actions == ["VERIFY BENEFICIARY", "REJECT BENEFICIARY", "REOPEN BENEFICIARY"]
        # The audit rows hold no name or phone number.
        for row in db.query(AuditLog).filter(AuditLog.entity_type == "beneficiary_households"):
            assert "Juan" not in str(row.new_value) and "0917" not in str(row.new_value)
    finally:
        db.close()


def test_flagged_household_cannot_be_verified_until_resolved(api):
    client, t = api
    rid = make_report()
    _hid(client, rid)
    dup = _hid(client, rid)
    r = client.post(f"/beneficiaries/{dup}/verify", headers=t["brgy"], json=CHECKS)
    assert r.status_code == 409 and "duplicate" in r.json()["detail"].lower()
    cleared = ok(client.post(f"/beneficiaries/{dup}/not-duplicate", headers=t["brgy"]))
    assert cleared["flagged"] is False and cleared["possible_duplicate_of"] is None
    ok(client.post(f"/beneficiaries/{dup}/verify", headers=t["brgy"], json=CHECKS))
    assert client.post(f"/beneficiaries/{dup}/not-duplicate", headers=t["brgy"]).status_code == 409


def test_reopen_runs_the_name_check_again(api):
    client, t = api
    rid = make_report()
    first = _hid(client, rid, first_name="Rosa", family_name="Lim")
    ok(client.post(f"/beneficiaries/{first}/reject", headers=t["brgy"], json={"reason": "Moved"}))
    second = _hid(client, rid, first_name="Rosa", family_name="Lim")
    assert _get(client, t, second)["flagged"] is False     # a rejected record does not count
    back = ok(client.post(f"/beneficiaries/{first}/reopen", headers=t["brgy"]))
    assert back["flagged"] is True and back["possible_duplicate_of"]["household_id"] == second


def test_merge_keeps_one_and_rejects_the_other(api):
    client, t = api
    rid = make_report()
    keep = _hid(client, rid)
    dup = _hid(client, rid)
    out = ok(client.post(f"/beneficiaries/{dup}/merge", headers=t["brgy"],
                         json={"keep_household_id": keep}))
    assert out["status"] == "Rejected" and out["flagged"] is False
    assert out["duplicate_of"]["household_id"] == keep
    assert out["rejection_reason"] == f"Duplicate of BEN-{datetime.now(timezone.utc).year}-{keep:06d}"
    assert _get(client, t, keep)["status"] == "Pending"


def test_merge_rules(api):
    client, t = api
    rid = make_report()
    a = _hid(client, rid)
    b = _hid(client, rid)
    other_report = _hid(client, make_report())
    assert client.post(f"/beneficiaries/{b}/merge", headers=t["brgy"],
                       json={"keep_household_id": b}).status_code == 422
    assert client.post(f"/beneficiaries/{b}/merge", headers=t["brgy"],
                       json={"keep_household_id": other_report}).status_code == 422
    assert client.post(f"/beneficiaries/{b}/merge", headers=t["brgy"],
                       json={"keep_household_id": 9999}).status_code == 404
    ok(client.post(f"/beneficiaries/{a}/reject", headers=t["brgy"], json={"reason": "Moved"}))
    assert client.post(f"/beneficiaries/{b}/merge", headers=t["brgy"],
                       json={"keep_household_id": a}).status_code == 409


def test_merge_clears_the_flag_on_the_kept_record(api):
    """The older record can be the one rejected: the newer (flagged) one is
    kept and its flag goes away."""
    client, t = api
    rid = make_report()
    old = _hid(client, rid)
    new = _hid(client, rid)
    ok(client.post(f"/beneficiaries/{old}/merge", headers=t["brgy"], json={"keep_household_id": new}))
    assert _get(client, t, new)["flagged"] is False


# -------------------------------------------------------------- counts
def test_counts(api):
    client, t = api
    rid = make_report(affected_families=12)
    a, b, _ = _hid(client, rid), _hid(client, rid, first_name="Bea"), _hid(client, rid, first_name="Cy")
    ok(client.post(f"/beneficiaries/{a}/verify", headers=t["brgy"], json=CHECKS))
    ok(client.post(f"/beneficiaries/{b}/reject", headers=t["brgy"], json={"reason": "Moved"}))
    c = ok(client.get("/beneficiaries/counts", headers=t["brgy"], params={"report_id": rid}))
    assert c == {"report_id": rid, "registered": 2, "pending": 1, "verified": 1, "rejected": 1,
                 "flagged": 0, "affected_families": 12, "over_affected": False,
                 "list_closed": False, "closed_at": None}
    empty = make_report(affected_families=None)
    assert ok(client.get("/beneficiaries/counts", headers=t["brgy"],
                         params={"report_id": empty}))["affected_families"] is None


# ------------------------------------------------------------- ID photo
def test_id_photo_for_staff_of_that_barangay(api):
    client, t = api
    hid = _hid(client, make_report())
    for who in ("brgy", "csws"):
        r = client.get(f"/beneficiaries/{hid}/id-photo", headers=t[who])
        assert r.status_code == 200 and r.headers["content-type"] == "image/png"
        assert r.headers["Cache-Control"] == "private, no-store"
    # Phase 1 review: ID photos only for the rep of that barangay and CSWS
    # Main Office; not the Disaster Unit, not the Administrator.
    for who in ("unit", "admin", "donor"):
        assert client.get(f"/beneficiaries/{hid}/id-photo", headers=t[who]).status_code == 403
    # The Administrator still sees whether there is a photo, not the image.
    assert _get(client, t, hid, "admin")["has_id_photo"] is True
    assert _get(client, t, hid, "admin")["id_photo_deleted"] is False


def test_disaster_unit_reads_lists_but_cannot_act(api):
    """Phase 1 review (manuscript 4.1-4.2): the CSWS Disaster Unit monitors
    (lists, counts, one household) and does nothing else."""
    client, t = api
    add_sitios()
    rid = make_report()
    a = _hid(client, rid)
    b = _hid(client, make_report(barangay_id=2), barangay_id=2, sitio_id=3)
    rows = ok(client.get("/beneficiaries", headers=t["unit"]))
    assert {r["household_id"] for r in rows} == {a, b}
    assert ok(client.get("/beneficiaries/counts", headers=t["unit"],
                         params={"report_id": rid}))["registered"] == 1
    assert _get(client, t, a, "unit")["household_id"] == a
    for path, body in ((f"/beneficiaries/{a}/verify", None),
                       (f"/beneficiaries/{a}/reject", {"reason": "Not a resident"}),
                       (f"/beneficiaries/{a}/reopen", None),
                       (f"/beneficiaries/{a}/merge", {"keep_household_id": b}),
                       (f"/beneficiaries/{a}/not-duplicate", None),
                       (f"/beneficiaries/reports/{rid}/close", None)):
        r = client.post(path, headers=t["unit"], **({"json": body} if body else {}))
        assert r.status_code == 403, path
    assert client.get(f"/beneficiaries/{a}/id-photo", headers=t["unit"]).status_code == 403


# ------------------------------------------------- close / reopen the list
def test_close_and_reopen_the_list(api):
    client, t = api
    rid = make_report()
    hid = _hid(client, rid)
    assert client.post(f"/beneficiaries/reports/{rid}/close", headers=t["brgy"]).status_code == 403
    assert client.post(f"/beneficiaries/reports/{rid}/close", headers=t["admin"]).status_code == 403
    closed = ok(client.post(f"/beneficiaries/reports/{rid}/close", headers=t["csws"]))
    assert closed["list_closed"] is True and closed["closed_at"]
    assert client.post(f"/beneficiaries/reports/{rid}/close", headers=t["csws"]).status_code == 409

    # The retention clean-up already deleted this household's ID photo.
    db = db_session()
    try:
        h = db.get(BeneficiaryHousehold, hid)
        h.id_photo_file_id, h.id_photo_deleted_at = None, datetime.now(timezone.utc)
        db.commit()
    finally:
        db.close()

    reopened = ok(client.post(f"/beneficiaries/reports/{rid}/reopen", headers=t["csws"]))
    assert reopened["list_closed"] is False and reopened["id_photos_deleted"] == 1
    assert "1 ID photo was already deleted and stays deleted" in reopened["message"]
    assert client.post(f"/beneficiaries/reports/{rid}/reopen", headers=t["csws"]).status_code == 409
    register(client, rid, first_name="Newer")

    db = db_session()
    try:
        actions = [a for (a,) in db.query(AuditLog.action)
                   .filter(AuditLog.entity_type == "beneficiary_report_closures")
                   .order_by(AuditLog.log_id)]
    finally:
        db.close()
    assert actions == ["CLOSE BENEFICIARY LIST", "REOPEN BENEFICIARY LIST"]


def test_close_needs_a_validated_report(api):
    client, t = api
    assert client.post("/beneficiaries/reports/9999/close", headers=t["csws"]).status_code == 404
    pending = make_report(status="Pending")
    assert client.post(f"/beneficiaries/reports/{pending}/close", headers=t["csws"]).status_code == 409
