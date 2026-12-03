"""Shared steps for the Module 10 (beneficiary distribution) tests.

They run on the `api` fixture of tests/m1_user_management/test_role_flows.py
(real logins, real get_db): Barangay Test (1) with Sitio Test (1), Barangay
Two (2), and the accounts csws, admin, donor, brgy (rep of 1), brgy2 (rep
of 2). These helpers add the sitios, reports and uploads the tests need.
"""
from datetime import datetime, timezone

import core.shared.database as database
from core.m2_disaster_reporting.report_model import DisasterReport, Sitio
from core.m1_user_management.user_rbac_model import User
from tests.reg_helpers import png

UNIT_EMAIL = "rico.test@example.com"


def db_session():
    return database.SessionLocal()


def add_sitios():
    """Sitio Two (2) in Barangay Test and Sitio Far (3) in Barangay Two."""
    db = db_session()
    try:
        db.add_all([Sitio(sitio_id=2, barangay_id=1, sitio_name="Sitio Two"),
                    Sitio(sitio_id=3, barangay_id=2, sitio_name="Sitio Far")])
        db.commit()
    finally:
        db.close()


def make_report(barangay_id=1, status="Validated", affected_families=40, deleted=False) -> int:
    """A disaster report written straight to the database; returns its id."""
    db = db_session()
    try:
        unit = db.query(User).filter(User.email == UNIT_EMAIL).one()
        r = DisasterReport(
            user_id=unit.user_id, disaster_type_id=1, barangay_id=barangay_id, sitio_id=None,
            description="Flood", affected_families=affected_families, source="Web",
            status=status, deleted_at=datetime.now(timezone.utc) if deleted else None,
        )
        db.add(r)
        db.commit()
        return r.report_id
    finally:
        db.close()


def id_upload(client, headers=None) -> dict:
    """An ID photo uploaded the way the landing page does (no login):
    returns {file_id, claim_token}."""
    r = client.post("/uploads", data={"purpose": "beneficiary_id"},
                    files={"file": ("id.png", png("gray"), "application/octet-stream")},
                    headers=headers or {})
    assert r.status_code == 201, r.text
    j = r.json()
    return {"file_id": j["file_id"], "claim_token": j["claim_token"]}


_PHONE = {"n": 0}


def next_phone() -> str:
    _PHONE["n"] += 1
    return f"0917{_PHONE['n']:07d}"


def registration(client, report_id, **overrides) -> dict:
    """A complete public registration body for [report_id] in Barangay Test."""
    body = {
        "first_name": "Juan",
        "family_name": "Dela Cruz",
        "barangay_id": 1,
        "sitio_id": 1,
        "report_id": report_id,
        "phone": next_phone(),
        "member_count": 5,
        "id_photo": id_upload(client),
        "claimants": [],
        "consent": True,
    }
    body.update(overrides)
    return body


def register(client, report_id, expect=201, **overrides) -> dict:
    r = client.post("/public/beneficiaries", json=registration(client, report_id, **overrides))
    assert r.status_code == expect, r.text
    return r.json()


def household_id(reference_no: str) -> int:
    return int(reference_no.rsplit("-", 1)[1])


# ---------------------------------------------------------------- phase 2
from core.m8_delivery_tracking.delivery_model import (  # noqa: E402
    Delivery, DeliveryItem, Receipt, ReceiptItem,
)
from core.reference_data.item_model import Item  # noqa: E402
from tests.receipt_helpers import image_bytes, upload as _upload  # noqa: E402

CSWS_EMAIL = "csws.test@example.com"
REP_EMAIL = "ana.test@example.com"


def add_items():
    """Canned Goods (2, cans) and Blanket (3, pcs) next to Rice (1, kg)."""
    db = db_session()
    try:
        db.add_all([Item(item_id=2, item_name="Canned Goods", category="Food", unit_of_measure="cans"),
                    Item(item_id=3, item_name="Blanket", category="Shelter", unit_of_measure="pcs")])
        db.commit()
    finally:
        db.close()


def make_delivery(report_id, barangay_id=1, lines=((1, 30, 30),), status="Confirmed",
                  counted=True, hidden=False) -> int:
    """A delivery written straight to the database. lines: (item_id, sent,
    received). Confirmed deliveries get a receipt; counted=False makes an
    old receipt without per-item counts."""
    db = db_session()
    try:
        csws = db.query(User).filter(User.email == CSWS_EMAIL).one()
        rep = db.query(User).filter(User.email == REP_EMAIL).one()
        now = datetime.now(timezone.utc)
        d = Delivery(report_id=report_id, destination_barangay_id=barangay_id,
                     handled_by_user_id=csws.user_id, status=status, delivery_date=now,
                     deleted_at=now if hidden else None)
        d.items = [DeliveryItem(item_id=i, quantity=sent) for i, sent, _ in lines]
        db.add(d)
        db.flush()
        if status == "Confirmed":
            r = Receipt(delivery_id=d.delivery_id, received_by_user_id=rep.user_id)
            db.add(r)
            db.flush()
            if counted:
                for line, (_, sent, got) in zip(d.items, lines):
                    reason = None if got == sent else ("Over" if got > sent else "Short")
                    db.add(ReceiptItem(receipt_id=r.receipt_id, delivery_item_id=line.delivery_item_id,
                                       expected_quantity=sent, received_quantity=got,
                                       discrepancy_reason=reason))
        db.commit()
        return d.delivery_id
    finally:
        db.close()


# The rep's two checks before verifying (hh.verify).
CHECKS = {"identity_checked": True, "lives_in_area": True}
# A walk-in also needs an ID photo or the reason there is none.
WALK_IN_OK = {**CHECKS, "no_id_reason": "ID lost in the flood"}


def verified(client, t, report_id, who="brgy", **kw) -> int:
    """A registered household, verified by the rep; returns its id."""
    hid = household_id(register(client, report_id, **kw)["reference_no"])
    r = client.post(f"/beneficiaries/{hid}/verify", headers=t[who], json=CHECKS)
    assert r.status_code == 200, r.text
    return hid


def start(client, t, delivery_id, who="brgy", expect=201) -> dict:
    r = client.post("/distributions", headers=t[who], json={"delivery_id": delivery_id})
    assert r.status_code == expect, r.text
    return r.json()


def signature(client, headers, purpose="release_signature") -> str:
    r = _upload(client, headers, purpose, image_bytes("PNG"), "signature.png")
    assert r.status_code == 201, r.text
    return r.json()["file_id"]


def photo(client, headers) -> str:
    return signature(client, headers, "release_photo")


def release(client, t, dist_id, hid, items=None, who="brgy", **kw):
    """A release; a photo of the receiver is added when the rule needs one
    (someone else receives, or goods given again) unless the test passes
    photo_file_id itself (None: send without)."""
    if "photo_file_id" not in kw and (kw.get("override_reason") or kw.get("receiver_type") == "Other"):
        kw["photo_file_id"] = photo(client, t[who])
    if kw.get("photo_file_id", "x") is None:
        kw.pop("photo_file_id")
    if kw.get("verify_now"):
        kw = {**CHECKS, **kw}
    body = {"household_id": hid, "receiver_type": "Head",
            "signature_file_id": signature(client, t[who]), **kw}
    if items is not None:
        body["items"] = [{"item_id": i, "quantity": q} for i, q in items]
    return client.post(f"/distributions/{dist_id}/releases", headers=t[who], json=body)


def balances(client, t, dist_id, who="brgy") -> dict:
    r = client.get(f"/distributions/{dist_id}", headers=t[who])
    assert r.status_code == 200, r.text
    return {s["item_id"]: s["balance"] for s in r.json()["stock"]}
