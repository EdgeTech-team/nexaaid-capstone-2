"""Module 10 phase 2: starting a distribution, its stock and family pack.

Rules under test:
  - one distribution per delivery, only on a Confirmed delivery with a
    barangay receipt (a hidden Confirmed delivery still counts)
  - stock = what the barangay counted (received_quantity, "Over" included),
    the sent quantity for an old receipt without counts, lines of one item
    added together
  - the family pack: items of this delivery only, quantities above 0, and
    an estimate of how many families the balance covers
  - the rep of that barangay acts; CSWS Main Office and the Administrator
    read; another barangay's rep gets 404; everyone else 403
"""
from tests.beneficiary_helpers import add_items, balances, make_delivery, make_report, start
from tests.m1_user_management.test_role_flows import ok


def test_only_a_confirmed_delivery_with_a_receipt(api):
    client, t = api
    rid = make_report()
    for st in ("Preparing", "In Transit", "Delivered", "Cancelled"):
        r = client.post("/distributions", headers=t["brgy"],
                        json={"delivery_id": make_delivery(rid, status=st)})
        assert r.status_code == 409, (st, r.text)
    did = make_delivery(rid)
    d = start(client, t, did)
    assert d["status"] == "Ongoing" and d["delivery_id"] == did and d["report_id"] == rid
    again = client.post("/distributions", headers=t["brgy"], json={"delivery_id": did})
    assert again.status_code == 409 and str(d["distribution_id"]) in again.json()["detail"]
    assert client.post("/distributions", headers=t["brgy"],
                       json={"delivery_id": 9999}).status_code == 404


def test_a_hidden_confirmed_delivery_can_still_be_distributed(api):
    client, t = api
    start(client, t, make_delivery(make_report(), hidden=True))


def test_stock_is_what_the_barangay_counted(api):
    client, t = api
    add_items()
    rid = make_report()
    did = make_delivery(rid, lines=((1, 30, 28), (2, 100, 104), (1, 10, 10)))
    d = start(client, t, did)
    stock = {s["item_id"]: s for s in d["stock"]}
    assert stock[1]["received"] == 38 and stock[1]["balance"] == 38 and stock[1]["released"] == 0
    assert stock[2]["received"] == 104                       # "Over" counts
    assert stock[1]["item_name"] == "Rice" and stock[1]["unit"] == "kg"


def test_old_receipt_without_counts_uses_the_sent_quantity(api):
    client, t = api
    d = start(client, t, make_delivery(make_report(), lines=((1, 25, 25),), counted=False))
    assert d["stock"][0]["received"] == 25


def test_family_pack_and_coverage_estimate(api):
    client, t = api
    add_items()
    did = make_delivery(make_report(), lines=((1, 100, 100), (2, 50, 50)))
    dist = start(client, t, did)["distribution_id"]
    assert ok(client.get(f"/distributions/{dist}", headers=t["brgy"]))["families_covered_estimate"] is None

    out = ok(client.put(f"/distributions/{dist}/pack", headers=t["brgy"],
                        json={"items": [{"item_id": 1, "quantity": 5}, {"item_id": 2, "quantity": 4}]}))
    assert out["pack"] == [{"item_id": 1, "item_name": "Rice", "unit": "kg", "quantity": 5, "large_quantity": None},
                           {"item_id": 2, "item_name": "Canned Goods", "unit": "cans", "quantity": 4,
                            "large_quantity": None}]
    assert out["families_covered_estimate"] == 12             # min(100 // 5, 50 // 4)

    def bad(items, code=422):
        r = client.put(f"/distributions/{dist}/pack", headers=t["brgy"], json={"items": items})
        assert r.status_code == code, r.text
    bad([{"item_id": 3, "quantity": 1}])                       # not on this delivery
    bad([{"item_id": 1, "quantity": 0}])
    bad([{"item_id": 1, "quantity": 2}, {"item_id": 1, "quantity": 3}])
    assert client.put(f"/distributions/{dist}/pack", headers=t["csws"],
                      json={"items": [{"item_id": 1, "quantity": 1}]}).status_code == 403
    # Replaced, not added to.
    out = ok(client.put(f"/distributions/{dist}/pack", headers=t["brgy"],
                        json={"items": [{"item_id": 2, "quantity": 10}]}))
    assert [p["item_id"] for p in out["pack"]] == [2] and out["families_covered_estimate"] == 5


def test_who_can_start_and_read(api):
    client, t = api
    rid2 = make_report(barangay_id=2)
    did2 = make_delivery(rid2, barangay_id=2)
    # Another barangay's delivery: as if it did not exist.
    assert client.post("/distributions", headers=t["brgy"], json={"delivery_id": did2}).status_code == 404
    for who in ("csws", "admin", "unit", "donor"):
        assert client.post("/distributions", headers=t[who],
                           json={"delivery_id": did2}).status_code == 403
    dist = start(client, t, did2, who="brgy2")["distribution_id"]
    assert client.get(f"/distributions/{dist}", headers=t["brgy"]).status_code == 404
    for who in ("csws", "admin"):
        ok(client.get(f"/distributions/{dist}", headers=t[who]))
    for who in ("donor", "cmo", "drrmo"):
        assert client.get(f"/distributions/{dist}", headers=t[who]).status_code == 403
    assert balances(client, t, dist, "brgy2") == {1: 30}


def test_list_distributions(api):
    client, t = api
    rid = make_report()
    a = start(client, t, make_delivery(rid))["distribution_id"]
    rid2 = make_report(barangay_id=2)
    b = start(client, t, make_delivery(rid2, barangay_id=2), who="brgy2")["distribution_id"]
    assert [d["distribution_id"] for d in ok(client.get("/distributions", headers=t["brgy"]))] == [a]
    assert {d["distribution_id"] for d in ok(client.get("/distributions", headers=t["csws"]))} == {a, b}
    by_delivery = ok(client.get("/distributions", headers=t["csws"],
                                params={"delivery_id": ok(client.get(f"/distributions/{b}",
                                                                     headers=t["csws"]))["delivery_id"]}))
    assert [d["distribution_id"] for d in by_delivery] == [b]
