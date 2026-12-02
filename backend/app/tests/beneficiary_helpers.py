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
