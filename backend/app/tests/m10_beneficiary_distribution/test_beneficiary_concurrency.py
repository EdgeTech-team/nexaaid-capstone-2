"""Module 10 on a real Postgres: two reps at the same moment.

SQLite (every other test) has no row locks, so the protection that matters
most, "never release more than the barangay counted", is only really tested
here: SELECT ... FOR UPDATE on the distribution, then the household, and the
once-a-day unique index.

Runs only when TEST_POSTGRES_URL points at a throwaway local Postgres (CI
starts one); skipped otherwise. Never Neon.
"""
import os
import secrets
import threading

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.engine import make_url

from main import app
from tests.beneficiary_helpers import (
    balances, make_delivery, make_report, signature, start, verified,
)
from tests.m1_user_management.test_role_flows import api_on

TEST_URL = os.getenv("TEST_POSTGRES_URL")
pytestmark = pytest.mark.skipif(not TEST_URL, reason="Set TEST_POSTGRES_URL to a throwaway local Postgres")


@pytest.fixture()
def api_pg():
    if "neon.tech" in TEST_URL.lower():
        pytest.fail("TEST_POSTGRES_URL points at Neon. Use a throwaway local Postgres.")
    server = create_engine(TEST_URL, isolation_level="AUTOCOMMIT")
    name = f"nexaaid_locktest_{secrets.token_hex(4)}"
    with server.connect() as conn:
        conn.exec_driver_sql(f'CREATE DATABASE "{name}"')
    engine = create_engine(make_url(TEST_URL).set(database=name), pool_size=10)
    try:
        yield from api_on(engine, drop=False)
    finally:
        engine.dispose()
        with server.connect() as conn:
            conn.exec_driver_sql(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')
        server.dispose()


def _at_once(*bodies_and_paths, headers):
    """POST each (path, body) from its own thread at the same moment."""
    gate = threading.Barrier(len(bodies_and_paths))
    codes = [None] * len(bodies_and_paths)

    def run(i, path, body):
        client = TestClient(app)
        gate.wait()
        codes[i] = client.post(path, headers=headers, json=body).status_code

    threads = [threading.Thread(target=run, args=(i, p, b)) for i, (p, b) in enumerate(bodies_and_paths)]
    for th in threads:
        th.start()
    for th in threads:
        th.join(timeout=60)
    return sorted(codes)


def test_two_reps_cannot_both_hand_out_the_last_sack(api_pg):
    client, t = api_pg
    rid = make_report()
    dist = start(client, t, make_delivery(rid, lines=((1, 1, 1),)))["distribution_id"]
    a = verified(client, t, rid, first_name="Ana", family_name="Reyes")
    b = verified(client, t, rid, first_name="Ben", family_name="Uy")
    path = f"/distributions/{dist}/releases"
    body = lambda hid: {"household_id": hid, "receiver_type": "Head",  # noqa: E731
                        "items": [{"item_id": 1, "quantity": 1}],
                        "signature_file_id": signature(client, t["brgy"])}
    codes = _at_once((path, body(a)), (path, body(b)), headers=t["brgy"])
    assert codes == [201, 409]
    assert balances(client, t, dist) == {1: 0}


def test_one_family_twice_at_the_same_moment_is_saved_once(api_pg):
    client, t = api_pg
    rid = make_report()
    d1 = start(client, t, make_delivery(rid, lines=((1, 10, 10),)))["distribution_id"]
    d2 = start(client, t, make_delivery(rid, lines=((1, 10, 10),)))["distribution_id"]
    hid = verified(client, t, rid)
    body = lambda: {"household_id": hid, "receiver_type": "Head",  # noqa: E731
                    "items": [{"item_id": 1, "quantity": 1}],
                    "signature_file_id": signature(client, t["brgy"])}
    codes = _at_once((f"/distributions/{d1}/releases", body()),
                     (f"/distributions/{d2}/releases", body()), headers=t["brgy"])
    assert codes == [201, 409]
