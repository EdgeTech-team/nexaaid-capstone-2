"""Module 10 phase 4: transparency figures.

Rules under test:
  - families served = distinct households with at least one release that is
    not voided, for the report (overrides and second deliveries do not count
    a family twice; a voided release does not count)
  - "X of Y families served" on the barangay dashboard (own barangay only),
    the CSWS Main Office dashboard (per barangay and per disaster event),
    the CSWS Disaster Unit (counts only), and the public report and stats
    (counts only, never names)
  - "Return pending" shows until CSWS Main Office confirms the return
  - donor My giving: "A delivery carrying your donation reached N families
    in <barangay>", from delivery_allocations -> delivery -> releases
"""
import core.shared.database as database
from core.m2_disaster_reporting.disaster_event_model import DisasterEvent
from core.m2_disaster_reporting.report_model import DisasterReport
from core.m4_donation_management.physical_donation_model import PhysicalDonation
from core.m8_delivery_tracking.delivery_model import DeliveryAllocation, DeliveryItem
from core.m1_user_management.user_rbac_model import User
from tests.beneficiary_helpers import (
    add_sitios, db_session, make_delivery, make_report, release, start, verified,
)
from tests.m1_user_management.test_role_flows import ok


def _served_world(client, t):
    """Barangay Test: report A (affected 10) with 2 families served (one with
    an override, one voided then released again), 1 whose only release was
    voided, and 1 verified waiting;
    report B (affected 5) with nothing. Barangay Two: report C (affected 8)
    with 1 family served. A and C are one disaster event."""
    add_sitios()
    a, b, c = make_report(affected_families=10), make_report(affected_families=5), \
        make_report(barangay_id=2, affected_families=8)
    db = db_session()
    try:
        unit = db.query(User).filter(User.email == "rico.test@example.com").one()
        ev = DisasterEvent(event_name="Typhoon Ompong", disaster_type_id=1, created_by_user_id=unit.user_id)
        db.add(ev)
        db.flush()
        for rid in (a, c):
            db.get(DisasterReport, rid).event_id = ev.event_id
        db.commit()
        event_id = ev.event_id
    finally:
        db.close()
    da = start(client, t, make_delivery(a, lines=((1, 50, 50),)))["distribution_id"]
    h1, h2 = verified(client, t, a, first_name="Ana"), verified(client, t, a, first_name="Ben")
    verified(client, t, a, first_name="Cris")
    ok(release(client, t, da, h1, items=[(1, 5)]), 201)
    ok(release(client, t, da, h1, items=[(1, 5)], override_reason="Big family"), 201)
    v = ok(release(client, t, da, h2, items=[(1, 5)]), 201)
    ok(client.post(f"/releases/{v['release_id']}/void", headers=t["brgy"], json={"reason": "Wrong"}))
    ok(release(client, t, da, h2, items=[(1, 5)]), 201)
    # Dan's only release was voided: not served.
    dan = verified(client, t, a, first_name="Dan")
    vd = ok(release(client, t, da, dan, items=[(1, 1)]), 201)
    ok(client.post(f"/releases/{vd['release_id']}/void", headers=t["brgy"], json={"reason": "Wrong family"}))
    # A second delivery for report A, same family again: still one family.
    da2 = start(client, t, make_delivery(a, lines=((1, 10, 10),)))["distribution_id"]
    # Same day from another delivery: once a day, so "given again" with a reason.
    ok(release(client, t, da2, h1, items=[(1, 2)], override_reason="Second delivery came today"), 201)
    dc = start(client, t, make_delivery(c, barangay_id=2), who="brgy2")["distribution_id"]
    hc = verified(client, t, c, who="brgy2", barangay_id=2, sitio_id=3)
    ok(release(client, t, dc, hc, items=[(1, 1)], who="brgy2"), 201)
    return {"a": a, "b": b, "c": c, "event_id": event_id, "da": da}


def test_barangay_dashboard_shows_its_own_families(api):
    client, t = api
    w = _served_world(client, t)
    dash = ok(client.get("/dashboard/barangay", headers=t["brgy"]))
    ben = dash["beneficiaries"]
    assert (ben["families_served"], ben["affected_families"]) == (2, 15)
    assert (ben["registered"], ben["verified"]) == (4, 4)
    assert ben["label"] == "2 of 15 families served"
    rows = {r["report_id"]: r for r in ben["reports"]}
    assert set(rows) == {w["a"], w["b"]}                     # not Barangay Two's report
    assert (rows[w["a"]]["families_served"], rows[w["a"]]["affected_families"]) == (2, 10)
    assert rows[w["b"]]["families_served"] == 0
    # Existing fields are still there.
    assert "reports" in dash and "deliveries_received" in dash


def test_csws_dashboard_per_barangay_and_per_event(api):
    client, t = api
    w = _served_world(client, t)
    ben = ok(client.get("/dashboard/csws-main", headers=t["csws"]))["beneficiaries"]
    per_b = {r["barangay_id"]: r for r in ben["per_barangay"]}
    assert (per_b[1]["families_served"], per_b[1]["affected_families"]) == (2, 15)
    assert (per_b[2]["families_served"], per_b[2]["affected_families"]) == (1, 8)
    per_e = {r["event_id"]: r for r in ben["per_event"]}
    assert per_e[w["event_id"]]["event_name"] == "Typhoon Ompong"
    assert (per_e[w["event_id"]]["families_served"], per_e[w["event_id"]]["affected_families"]) == (3, 18)
    assert ben["returns_pending"] == 0 and ben["open_complaints"] == 0
    assert ben["distributions_to_review"] == 0


def test_disaster_unit_gets_counts_only(api):
    client, t = api
    w = _served_world(client, t)
    out = ok(client.get("/dashboard/beneficiaries", headers=t["unit"]))
    rows = {r["report_id"]: r for r in out["per_report"]}
    assert rows[w["a"]]["families_served"] == 2 and rows[w["a"]]["affected_families"] == 10
    assert rows[w["a"]]["registered"] == 4 and rows[w["a"]]["verified"] == 4
    assert {r["event_id"] for r in out["per_event"]} == {w["event_id"]}
    text = str(out)
    assert "Ana" not in text and "Ben" not in text and "0917" not in text and "BEN-" not in text
    for who in ("donor", "cmo", "drrmo"):
        assert client.get("/dashboard/beneficiaries", headers=t[who]).status_code == 403
    # The rep uses its own barangay dashboard.
    assert client.get("/dashboard/beneficiaries", headers=t["brgy"]).status_code == 403


def test_public_report_and_stats_show_counts_only(api):
    client, t = api
    w = _served_world(client, t)
    reports = {r["report_id"]: r for r in ok(client.get("/public/reports"))}
    assert reports[w["a"]]["families_served"] == 2 and reports[w["c"]]["families_served"] == 1
    assert ok(client.get("/public/stats"))["families_served"] == 3
    text = str(reports)
    assert "Ana" not in text and "Ben" not in text and "BEN-" not in text


def test_return_pending_until_confirmed(api):
    client, t = api
    rid = make_report()
    dist = start(client, t, make_delivery(rid))["distribution_id"]
    ret = ok(client.post(f"/distributions/{dist}/submit", headers=t["brgy"],
                         json={"leftover_action": "Return to CSWS"}))["return"]
    assert ok(client.get("/dashboard/barangay", headers=t["brgy"]))["beneficiaries"]["returns_pending"] == 1
    csws = ok(client.get("/dashboard/csws-main", headers=t["csws"]))["beneficiaries"]
    assert csws["returns_pending"] == 1 and csws["distributions_to_review"] == 1
    ok(client.post(f"/distributions/{dist}/review", headers=t["csws"], json={"decision": "Accepted"}))
    ok(client.post(f"/distribution-returns/{ret['return_id']}/confirm", headers=t["csws"],
                   json={"items": [{"item_id": 1, "counted_quantity": 30}]}))
    assert ok(client.get("/dashboard/barangay", headers=t["brgy"]))["beneficiaries"]["returns_pending"] == 0
    assert ok(client.get("/dashboard/csws-main", headers=t["csws"]))["beneficiaries"]["returns_pending"] == 0


def _donation_on(delivery_id, report_id, email="donor.test@example.com", qty=5):
    """A donation of [email] whose goods went on [delivery_id] (the
    allocation m5 makes when a delivery is prepared)."""
    db = database.SessionLocal()
    try:
        donor = db.query(User).filter(User.email == email).one()
        d = PhysicalDonation(user_id=donor.user_id, report_id=report_id, item_id=1, quantity=qty,
                             packaging="Sack", handover_method="Drop Off", status="Confirmed",
                             qr_reference=f"T-{delivery_id}-{qty}", batch_reference=f"T-{delivery_id}-{qty}")
        db.add(d)
        db.flush()
        line = db.query(DeliveryItem).filter(DeliveryItem.delivery_id == delivery_id).first()
        db.add(DeliveryAllocation(delivery_item_id=line.delivery_item_id, donation_id=d.donation_id,
                                  quantity=qty))
        db.commit()
    finally:
        db.close()


def test_donor_sees_how_many_families_their_delivery_reached(api):
    client, t = api
    add_sitios()
    a = make_report()
    del_a = make_delivery(a, lines=((1, 50, 50),))
    dist = start(client, t, del_a)["distribution_id"]
    for name in ("Ana", "Ben", "Cris"):
        ok(release(client, t, dist, verified(client, t, a, first_name=name), items=[(1, 2)]), 201)
    v = ok(release(client, t, dist, verified(client, t, a, first_name="Dan"), items=[(1, 2)]), 201)
    ok(client.post(f"/releases/{v['release_id']}/void", headers=t["brgy"], json={"reason": "Wrong"}))
    _donation_on(del_a, a)
    # Another delivery the donor had nothing on: not counted.
    r2 = make_report(barangay_id=2)
    od = start(client, t, make_delivery(r2, barangay_id=2), who="brgy2")["distribution_id"]
    hb = verified(client, t, r2, who="brgy2", barangay_id=2, sitio_id=3)
    ok(release(client, t, od, hb, items=[(1, 1)], who="brgy2"), 201)

    mine = ok(client.get("/donations/mine", headers=t["donor"]))
    assert mine["families_reached"] == [{
        "barangay_id": 1, "barangay_name": "Barangay Test", "families": 3,
        "message": "A delivery carrying your donation reached 3 families in Barangay Test.",
    }]
    # A donor with nothing delivered sees an empty list.
    assert ok(client.get("/donations/mine", headers=t["cmo"])).get("families_reached") == []
