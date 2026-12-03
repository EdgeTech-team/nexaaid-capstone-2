"""Module 10 migrations on a real (throwaway, local) Postgres: upgrade,
downgrade and upgrade again, and the NULL-phone rule of the unique
constraint. Skipped unless TEST_POSTGRES_URL is set, like
tests/shared/test_models_match_migrations.py (whose fixture it reuses)."""
from alembic import command
from alembic.config import Config
from sqlalchemy import inspect, text

from tests.shared.test_models_match_migrations import (  # noqa: F401  (fixture + skip rule)
    APP_DIR, migrated_engine, pytestmark,
)

M10_TABLES = {"beneficiary_households", "beneficiary_claimants", "beneficiary_report_closures",
              "distributions", "distribution_pack_items", "beneficiary_releases",
              "beneficiary_release_items", "distribution_returns", "distribution_return_items",
              "beneficiary_complaints", "beneficiary_messages", "rate_limit_hits"}
BEFORE_M10 = "d8a2c4e6f0b3"


def _cfg():
    cfg = Config()
    cfg.set_main_option("script_location", str(APP_DIR / "alembic"))
    return cfg


def _tables(engine):
    return set(inspect(engine).get_table_names())


def test_downgrade_removes_and_upgrade_restores_the_tables(migrated_engine):
    assert M10_TABLES <= _tables(migrated_engine)
    command.downgrade(_cfg(), BEFORE_M10)
    migrated_engine.dispose()
    assert not (M10_TABLES & _tables(migrated_engine))
    command.upgrade(_cfg(), "head")
    migrated_engine.dispose()
    assert M10_TABLES <= _tables(migrated_engine)


def test_two_walk_ins_without_a_phone_share_a_report(migrated_engine):
    with migrated_engine.begin() as conn:
        conn.execute(text("INSERT INTO cities (city_id, city_name) VALUES (901, 'C')"))
        conn.execute(text("INSERT INTO barangays (barangay_id, barangay_name, city_id) VALUES (901, 'B', 901)"))
        conn.execute(text("INSERT INTO disaster_types (disaster_type_id, type_name) VALUES (901, 'Flood X')"))
        conn.execute(text("INSERT INTO roles (role_id, role_name) VALUES (901, 'R')"))
        uid = conn.execute(text(
            "INSERT INTO users (first_name, last_name, contact_number, email, password_hash, role_id) "
            "VALUES ('a', 'b', '0917', 'm10@test.local', 'x', 901) RETURNING user_id")).scalar()
        rid = conn.execute(text(
            "INSERT INTO disaster_reports (user_id, disaster_type_id, barangay_id, source, status) "
            "VALUES (:u, 901, 901, 'Web', 'Validated') RETURNING report_id"), {"u": uid}).scalar()
        insert = text(
            "INSERT INTO beneficiary_households (report_id, barangay_id, first_name, family_name, "
            "first_name_norm, family_name_norm, phone, lookup_pin_hash, member_count, consent_at) "
            "VALUES (:r, 901, 'A', 'B', 'a', 'b', :phone, :pin, 3, now())")
        conn.execute(insert, {"r": rid, "phone": None, "pin": "h1"})
        conn.execute(insert, {"r": rid, "phone": None, "pin": "h2"})
        conn.execute(insert, {"r": rid, "phone": "09170000001", "pin": None})
    import pytest
    from sqlalchemy.exc import IntegrityError
    with pytest.raises(IntegrityError):
        with migrated_engine.begin() as conn:
            conn.execute(insert, {"r": rid, "phone": "09170000001", "pin": None})
    with pytest.raises(IntegrityError):           # neither a phone nor a PIN
        with migrated_engine.begin() as conn:
            conn.execute(insert, {"r": rid, "phone": None, "pin": None})


# --------------------------------------------------------------------------
# The stock rule under concurrency: two reps, the last sacks, the same moment
# --------------------------------------------------------------------------
def _seed(engine):
    """A Confirmed delivery of 10 kg rice to Barangay B, its distribution,
    two verified households and two signatures of the rep."""
    import hashlib
    import uuid
    from datetime import datetime, timezone

    from sqlalchemy.orm import sessionmaker

    from core.m1_user_management.role_model import Role
    from core.m1_user_management.user_rbac_model import User
    from core.m2_disaster_reporting.report_model import Barangay, DisasterReport, DisasterType
    from core.m8_delivery_tracking.delivery_model import Delivery, DeliveryItem, Receipt, ReceiptItem
    from core.m10_beneficiary_distribution.models import BeneficiaryHousehold, Distribution
    from core.reference_data.city_model import City
    from core.reference_data.item_model import Item
    from core.shared.upload_model import Upload, UploadBlob
    from tests.receipt_helpers import image_bytes

    db = sessionmaker(bind=engine)()
    now = datetime.now(timezone.utc)
    db.add_all([Role(role_id=950, role_name="Barangay Receiving Representative"),
                City(city_id=950, city_name="C"), DisasterType(disaster_type_id=950, type_name="Flood Z"),
                Item(item_id=950, item_name="Rice Z", category="Food", unit_of_measure="kg")])
    db.flush()
    db.add(Barangay(barangay_id=950, barangay_name="B", city_id=950))
    db.flush()
    rep = User(first_name="Rep", last_name="Z", contact_number="0917", email="rep.z@test.local",
               password_hash="x", role_id=950, assigned_barangay_id=950, is_active=True)
    db.add(rep)
    db.flush()
    report = DisasterReport(user_id=rep.user_id, disaster_type_id=950, barangay_id=950,
                            source="Web", status="Validated")
    db.add(report)
    db.flush()
    delivery = Delivery(report_id=report.report_id, destination_barangay_id=950,
                        handled_by_user_id=rep.user_id, status="Confirmed", delivery_date=now)
    delivery.items = [DeliveryItem(item_id=950, quantity=10)]
    db.add(delivery)
    db.flush()
    receipt = Receipt(delivery_id=delivery.delivery_id, received_by_user_id=rep.user_id)
    db.add(receipt)
    db.flush()
    db.add(ReceiptItem(receipt_id=receipt.receipt_id, delivery_item_id=delivery.items[0].delivery_item_id,
                       expected_quantity=10, received_quantity=10))
    dist = Distribution(delivery_id=delivery.delivery_id, report_id=report.report_id,
                        barangay_id=950, status="Ongoing")
    db.add(dist)
    homes = [BeneficiaryHousehold(report_id=report.report_id, barangay_id=950, first_name=n,
                                  family_name="Z", first_name_norm=n.lower(), family_name_norm="z",
                                  phone=f"0917000000{i}", member_count=3, consent_at=now,
                                  status="Verified") for i, n in enumerate(("Ana", "Ben"))]
    db.add_all(homes)
    sigs = []
    for _ in range(2):
        data = image_bytes("PNG")
        fid = str(uuid.uuid4())
        up = Upload(file_id=fid, purpose="release_signature", visibility="private",
                    content_type="image/png", size_bytes=len(data),
                    sha256=hashlib.sha256(data).hexdigest(), storage_key=f"private/{fid}.png",
                    owner_user_id=rep.user_id)
        db.add(up)
        db.flush()
        db.add(UploadBlob(upload_id=up.upload_id, data=data))
        sigs.append(fid)
    db.commit()
    out = (rep.user_id, dist.distribution_id, [h.household_id for h in homes], sigs)
    db.close()
    return out


def test_two_reps_cannot_release_more_than_was_received(migrated_engine):
    import threading
    import time

    import pytest
    from fastapi import HTTPException
    from sqlalchemy.orm import sessionmaker

    from core.m1_user_management.user_rbac_model import User
    from core.m10_beneficiary_distribution import distributions as dist
    from core.m10_beneficiary_distribution.models import BeneficiaryReleaseItem
    from core.m10_beneficiary_distribution.schemas import ReleaseIn

    rep_id, dist_id, (ana, ben), (sig_a, sig_b) = _seed(migrated_engine)
    Session = sessionmaker(bind=migrated_engine)

    def body(hid, sig):
        return ReleaseIn(household_id=hid, items=[{"item_id": 950, "quantity": 7}],
                         signature_file_id=sig)

    # Rep A releases 7 kg and has not committed yet: it holds the lock.
    a = Session()
    dist.record_release(a, a.get(User, rep_id), dist_id, body(ana, sig_a))

    outcome = {}

    def rep_b():
        b = Session()
        try:
            dist.record_release(b, b.get(User, rep_id), dist_id, body(ben, sig_b))
            b.commit()
            outcome["b"] = "released"
        except HTTPException as e:
            b.rollback()
            outcome["b"] = (e.status_code, e.detail)
        finally:
            b.close()

    t = threading.Thread(target=rep_b)
    t.start()
    time.sleep(0.5)
    assert t.is_alive(), "rep B did not wait for rep A's lock"
    a.commit()
    a.close()
    t.join(timeout=10)

    assert outcome["b"] == (409, "Only 3 kg of Rice Z left in this delivery.")
    check = Session()
    try:
        total = sum(q for (q,) in check.query(BeneficiaryReleaseItem.quantity))
        assert total == 7
    finally:
        check.close()
