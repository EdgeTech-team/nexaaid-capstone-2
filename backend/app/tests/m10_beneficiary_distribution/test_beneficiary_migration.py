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

M10_TABLES = {"beneficiary_households", "beneficiary_claimants", "beneficiary_report_closures"}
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
