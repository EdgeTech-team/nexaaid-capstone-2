"""Module 10: what the app does when the rep scans a family's relief QR
(mobile/lib/core/m10_beneficiary_distribution/family_scan.dart), step by step:

  1. GET /beneficiaries?q=BEN-...&limit=1        the family, own barangay only
  2. GET /distributions?report_id=..&status=Ongoing   where goods can be given
  3. GET /distributions/{id}/find?ref=BEN-...    the row the release flow opens

The QR holds the reference only; any case and spaces around it still find it.
"""
from tests.beneficiary_helpers import (
    add_sitios, household_id, make_delivery, make_report, register, release, start, verified,
)
from tests.m1_user_management.test_role_flows import ok


def test_scan_path_finds_the_family_and_its_open_distribution(api):
    client, t = api
    rid = make_report()
    hid = verified(client, t, rid, first_name="Lorna", family_name="Tan")
    ref = ok(client.get(f"/beneficiaries/{hid}", headers=t["brgy"]))["reference_no"]
    dist = start(client, t, make_delivery(rid))["distribution_id"]

    rows = ok(client.get("/beneficiaries", headers=t["brgy"], params={"q": ref, "limit": 1, "offset": 0}))
    assert [r["reference_no"] for r in rows] == [ref]
    open_ = ok(client.get("/distributions", headers=t["brgy"],
                          params={"report_id": rows[0]["report_id"], "status": "Ongoing"}))
    assert [d["distribution_id"] for d in open_] == [dist]
    for scanned in (ref, f"  {ref.lower()} "):
        found = ok(client.get(f"/distributions/{dist}/find", headers=t["brgy"], params={"ref": scanned}))
        assert [f["household_id"] for f in found] == [hid]
        assert found[0]["can_release"] is True and found[0]["already_received"] is None

    # After a release the same scan warns "already received".
    ok(release(client, t, dist, hid, items=[(1, 2)]), 201)
    found = ok(client.get(f"/distributions/{dist}/find", headers=t["brgy"], params={"ref": ref}))
    assert found[0]["can_release"] is False and found[0]["already_received"]["receiver_name"] == "Lorna Tan"


def test_scan_path_without_an_open_distribution(api):
    client, t = api
    rid = make_report()
    hid = household_id(register(client, rid)["reference_no"])
    ref = ok(client.get(f"/beneficiaries/{hid}", headers=t["brgy"]))["reference_no"]
    dist = start(client, t, make_delivery(rid))["distribution_id"]
    ok(client.post(f"/distributions/{dist}/submit", headers=t["brgy"],
                   json={"leftover_action": "Held for next round"}))
    # Not Ongoing any more: the app opens the family's record instead.
    assert ok(client.get("/distributions", headers=t["brgy"],
                         params={"report_id": rid, "status": "Ongoing"})) == []
    assert ok(client.get("/beneficiaries", headers=t["brgy"], params={"q": ref}))[0]["status"] == "Pending"


def test_scan_of_another_barangays_family_finds_nothing(api):
    client, t = api
    add_sitios()
    rid2 = make_report(barangay_id=2)
    hid = household_id(register(client, rid2, barangay_id=2, sitio_id=3)["reference_no"])
    ref = ok(client.get(f"/beneficiaries/{hid}", headers=t["brgy2"]))["reference_no"]
    dist = start(client, t, make_delivery(make_report()))["distribution_id"]
    assert ok(client.get("/beneficiaries", headers=t["brgy"], params={"q": ref})) == []
    assert ok(client.get(f"/distributions/{dist}/find", headers=t["brgy"], params={"ref": ref})) == []
