"""Module 10 safeguards: once a day, family messages, stronger checks

beneficiary_households   + id_number_hash, no_id_reason, duplicate_reason,
                           senior / pwd / pregnant_lactating / child_under5
                           counts, client_ref (walk-in retries), anonymized_at;
                           the contact check also allows an anonymised record
beneficiary_releases     + release_day (Philippine date; backfilled), client_ref
                           (retries), proof_deleted_at; signature may be NULL
                           only after the retention clean-up; once per family
                           per DAY (uq_beneficiary_releases_daily) instead of
                           once per delivery (uq_beneficiary_releases_once).
                           Older same-day repeats from different deliveries
                           are marked "given again" first so the index fits.
distributions            + large_family_from, hold_until
distribution_pack_items  + large_quantity
beneficiary_complaints   + release_id
beneficiary_messages     text messages to the family (outbox)
rate_limit_hits          rate limits kept in the database

Revision ID: d5f7a9c1e3b6
Revises: c3d5e7f9a1b4
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "d5f7a9c1e3b6"
down_revision: Union[str, Sequence[str], None] = "c3d5e7f9a1b4"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

TS = sa.TIMESTAMP(timezone=True)
CARE = ("senior_count", "pwd_count", "pregnant_lactating_count", "child_under5_count")
CARE_CHECK = (
    "senior_count >= 0 AND pwd_count >= 0 AND pregnant_lactating_count >= 0"
    " AND child_under5_count >= 0 AND senior_count <= member_count"
    " AND pwd_count <= member_count AND pregnant_lactating_count <= member_count"
    " AND child_under5_count <= member_count"
)


def upgrade() -> None:
    # ------------------------------------------------------------ households
    op.add_column("beneficiary_households", sa.Column("id_number_hash", sa.String(128), nullable=True))
    op.add_column("beneficiary_households", sa.Column("no_id_reason", sa.Text(), nullable=True))
    op.add_column("beneficiary_households", sa.Column("duplicate_reason", sa.String(120), nullable=True))
    for col in CARE:
        op.add_column("beneficiary_households",
                      sa.Column(col, sa.Integer(), nullable=False, server_default="0"))
    op.add_column("beneficiary_households", sa.Column("client_ref", sa.String(36), nullable=True))
    op.add_column("beneficiary_households", sa.Column("anonymized_at", TS, nullable=True))
    op.create_check_constraint("chk_beneficiary_households_care", "beneficiary_households", CARE_CHECK)
    op.create_unique_constraint("uq_beneficiary_households_client_ref", "beneficiary_households",
                                ["client_ref"])
    op.drop_constraint("chk_beneficiary_households_contact", "beneficiary_households", type_="check")
    op.create_check_constraint(
        "chk_beneficiary_households_contact", "beneficiary_households",
        "phone IS NOT NULL OR lookup_pin_hash IS NOT NULL OR anonymized_at IS NOT NULL")
    # Existing flags get a reason (they all came from the same-name check).
    op.execute("UPDATE beneficiary_households SET duplicate_reason = 'Same name' "
               "WHERE possible_duplicate_of_id IS NOT NULL")

    # -------------------------------------------------------------- releases
    op.add_column("beneficiary_releases", sa.Column("release_day", sa.Date(), nullable=True))
    op.execute("UPDATE beneficiary_releases "
               "SET release_day = (released_at AT TIME ZONE 'Asia/Manila')::date")
    # Default today's Philippine date, so a server still on the older code
    # (which does not send release_day) keeps recording releases.
    op.alter_column("beneficiary_releases", "release_day", nullable=False,
                    server_default=sa.text("((now() AT TIME ZONE 'Asia/Manila'))::date"))
    op.add_column("beneficiary_releases", sa.Column("client_ref", sa.String(36), nullable=True))
    op.add_column("beneficiary_releases", sa.Column("proof_deleted_at", TS, nullable=True))
    op.create_unique_constraint("uq_beneficiary_releases_client_ref", "beneficiary_releases",
                                ["client_ref"])
    op.alter_column("beneficiary_releases", "signature_file_id", nullable=True)
    op.create_check_constraint("chk_beneficiary_releases_signature", "beneficiary_releases",
                               "signature_file_id IS NOT NULL OR proof_deleted_at IS NOT NULL")
    # A family that got goods twice the same day from two deliveries (allowed
    # before): the later ones become "given again", so the daily rule fits.
    op.execute("""
        UPDATE beneficiary_releases r
           SET is_override = true,
               override_reason = 'Given the same day from another delivery (before the once-a-day rule)'
         WHERE r.voided_at IS NULL AND r.is_override = false
           AND EXISTS (SELECT 1 FROM beneficiary_releases e
                        WHERE e.household_id = r.household_id AND e.release_day = r.release_day
                          AND e.voided_at IS NULL AND e.is_override = false
                          AND e.release_id < r.release_id)
    """)
    op.drop_index("uq_beneficiary_releases_once", table_name="beneficiary_releases")
    op.create_index("uq_beneficiary_releases_daily", "beneficiary_releases",
                    ["household_id", "release_day"], unique=True,
                    postgresql_where=sa.text("voided_at IS NULL AND is_override = false"))

    # --------------------------------------------------------- distributions
    op.add_column("distributions", sa.Column("large_family_from", sa.Integer(), nullable=True))
    op.add_column("distributions", sa.Column("hold_until", TS, nullable=True))
    op.create_check_constraint(
        "chk_distributions_large_family", "distributions",
        "large_family_from IS NULL OR (large_family_from >= 2 AND large_family_from <= 50)")
    op.add_column("distribution_pack_items", sa.Column("large_quantity", sa.Integer(), nullable=True))
    op.create_check_constraint("chk_distribution_pack_items_large", "distribution_pack_items",
                               "large_quantity IS NULL OR large_quantity > 0")

    # ------------------------------------------------------------ complaints
    op.add_column("beneficiary_complaints", sa.Column(
        "release_id", sa.Integer(),
        sa.ForeignKey("beneficiary_releases.release_id", ondelete="SET NULL",
                      name="fk_beneficiary_complaints_release_id"),
        nullable=True))

    # -------------------------------------------------------------- messages
    op.create_table(
        "beneficiary_messages",
        sa.Column("message_id", sa.Integer(), primary_key=True),
        sa.Column("household_id", sa.Integer(),
                  sa.ForeignKey("beneficiary_households.household_id", ondelete="CASCADE",
                                name="fk_beneficiary_messages_household_id"), nullable=False),
        sa.Column("kind", sa.String(30), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("status", sa.String(10), nullable=False, server_default="Pending"),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("last_error", sa.String(200), nullable=True),
        sa.Column("created_at", TS, nullable=False, server_default=sa.func.now()),
        sa.Column("sent_at", TS, nullable=True),
        sa.CheckConstraint("status IN ('Pending', 'Sent', 'Failed', 'Skipped')",
                           name="chk_beneficiary_messages_status"),
    )
    op.create_index("ix_beneficiary_messages_status", "beneficiary_messages", ["status"])
    op.create_index("ix_beneficiary_messages_household_id", "beneficiary_messages", ["household_id"])

    # ----------------------------------------------------------- rate limits
    op.create_table(
        "rate_limit_hits",
        sa.Column("hit_id", sa.Integer(), primary_key=True),
        sa.Column("key", sa.String(120), nullable=False),
        sa.Column("at", TS, nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_rate_limit_hits_key_at", "rate_limit_hits", ["key", "at"])


def downgrade() -> None:
    op.drop_index("ix_rate_limit_hits_key_at", table_name="rate_limit_hits")
    op.drop_table("rate_limit_hits")
    op.drop_index("ix_beneficiary_messages_household_id", table_name="beneficiary_messages")
    op.drop_index("ix_beneficiary_messages_status", table_name="beneficiary_messages")
    op.drop_table("beneficiary_messages")
    op.drop_constraint("fk_beneficiary_complaints_release_id", "beneficiary_complaints", type_="foreignkey")
    op.drop_column("beneficiary_complaints", "release_id")
    op.drop_constraint("chk_distribution_pack_items_large", "distribution_pack_items", type_="check")
    op.drop_column("distribution_pack_items", "large_quantity")
    op.drop_constraint("chk_distributions_large_family", "distributions", type_="check")
    op.drop_column("distributions", "hold_until")
    op.drop_column("distributions", "large_family_from")

    op.drop_index("uq_beneficiary_releases_daily", table_name="beneficiary_releases")
    # Back to once per delivery: a family that got goods from one delivery on
    # two days (allowed by the daily rule) keeps the first; the later ones
    # become "given again" so the old index fits.
    op.execute("""
        UPDATE beneficiary_releases r
           SET is_override = true,
               override_reason = 'Given again from the same delivery (daily rule, before downgrade)'
         WHERE r.voided_at IS NULL AND r.is_override = false
           AND EXISTS (SELECT 1 FROM beneficiary_releases e
                        WHERE e.household_id = r.household_id AND e.distribution_id = r.distribution_id
                          AND e.voided_at IS NULL AND e.is_override = false
                          AND e.release_id < r.release_id)
    """)
    op.create_index("uq_beneficiary_releases_once", "beneficiary_releases",
                    ["distribution_id", "household_id"], unique=True,
                    postgresql_where=sa.text("voided_at IS NULL AND is_override = false"))
    op.drop_constraint("chk_beneficiary_releases_signature", "beneficiary_releases", type_="check")
    # Signatures deleted by the record retention clean-up cannot come back:
    # keep the column nullable in that case.
    missing = op.get_bind().exec_driver_sql(
        "SELECT count(*) FROM beneficiary_releases WHERE signature_file_id IS NULL").scalar()
    if not missing:
        op.alter_column("beneficiary_releases", "signature_file_id", nullable=False)
    op.drop_constraint("uq_beneficiary_releases_client_ref", "beneficiary_releases", type_="unique")
    for col in ("proof_deleted_at", "client_ref", "release_day"):
        op.drop_column("beneficiary_releases", col)

    op.drop_constraint("chk_beneficiary_households_contact", "beneficiary_households", type_="check")
    op.create_check_constraint("chk_beneficiary_households_contact", "beneficiary_households",
                               "phone IS NOT NULL OR lookup_pin_hash IS NOT NULL")
    op.drop_constraint("uq_beneficiary_households_client_ref", "beneficiary_households", type_="unique")
    op.drop_constraint("chk_beneficiary_households_care", "beneficiary_households", type_="check")
    for col in ("anonymized_at", "client_ref", *CARE, "duplicate_reason", "no_id_reason", "id_number_hash"):
        op.drop_column("beneficiary_households", col)
