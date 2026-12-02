"""Module 10 phase 2: distributions, family packs, releases to families

Additive only. Four new tables:

  distributions               one per Confirmed delivery (unique delivery_id)
  distribution_pack_items     the default family pack
  beneficiary_releases        goods handed to one household; never deleted,
                              a void keeps who / when / why
  beneficiary_release_items   what each release gave

uq_beneficiary_releases_once is a PARTIAL unique index: one release per
household per distribution among releases that are neither voided nor
overrides. The stock rule itself (released <= received) is enforced by the
API under a row lock on the distribution (core/m10_beneficiary_distribution/distributions.py).

Revision ID: b2c4d6e8f0a3
Revises: a1b3c5d7e9f2
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "b2c4d6e8f0a3"
down_revision: Union[str, Sequence[str], None] = "a1b3c5d7e9f2"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

TS = sa.TIMESTAMP(timezone=True)


def upgrade() -> None:
    op.create_table(
        "distributions",
        sa.Column("distribution_id", sa.Integer(), primary_key=True),
        sa.Column("delivery_id", sa.Integer(),
                  sa.ForeignKey("deliveries.delivery_id", ondelete="RESTRICT",
                                name="fk_distributions_delivery_id"), nullable=False),
        sa.Column("report_id", sa.Integer(),
                  sa.ForeignKey("disaster_reports.report_id", ondelete="RESTRICT",
                                name="fk_distributions_report_id"), nullable=False),
        sa.Column("barangay_id", sa.Integer(),
                  sa.ForeignKey("barangays.barangay_id", ondelete="RESTRICT",
                                name="fk_distributions_barangay_id"), nullable=False),
        sa.Column("status", sa.String(30), nullable=False, server_default="Ongoing"),
        sa.Column("started_by_user_id", sa.Integer(),
                  sa.ForeignKey("users.user_id", ondelete="SET NULL",
                                name="fk_distributions_started_by"), nullable=True),
        sa.Column("started_at", TS, nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("delivery_id", name="uq_distributions_delivery_id"),
        sa.CheckConstraint("status IN ('Ongoing', 'Submitted', 'Accepted', 'Needs clarification')",
                           name="chk_distributions_status"),
    )
    op.create_index("ix_distributions_report_id", "distributions", ["report_id"])
    op.create_index("ix_distributions_barangay_id", "distributions", ["barangay_id"])

    op.create_table(
        "distribution_pack_items",
        sa.Column("pack_item_id", sa.Integer(), primary_key=True),
        sa.Column("distribution_id", sa.Integer(),
                  sa.ForeignKey("distributions.distribution_id", ondelete="CASCADE",
                                name="fk_distribution_pack_items_distribution_id"), nullable=False),
        sa.Column("item_id", sa.Integer(),
                  sa.ForeignKey("items.item_id", ondelete="RESTRICT",
                                name="fk_distribution_pack_items_item_id"), nullable=False),
        sa.Column("quantity", sa.Integer(), nullable=False),
        sa.UniqueConstraint("distribution_id", "item_id", name="uq_distribution_pack_items_item"),
        sa.CheckConstraint("quantity > 0", name="chk_distribution_pack_items_quantity"),
    )

    op.create_table(
        "beneficiary_releases",
        sa.Column("release_id", sa.Integer(), primary_key=True),
        sa.Column("distribution_id", sa.Integer(),
                  sa.ForeignKey("distributions.distribution_id", ondelete="RESTRICT",
                                name="fk_beneficiary_releases_distribution_id"), nullable=False),
        sa.Column("household_id", sa.Integer(),
                  sa.ForeignKey("beneficiary_households.household_id", ondelete="RESTRICT",
                                name="fk_beneficiary_releases_household_id"), nullable=False),
        sa.Column("receiver_type", sa.String(10), nullable=False),
        sa.Column("claimant_id", sa.Integer(),
                  sa.ForeignKey("beneficiary_claimants.claimant_id", ondelete="SET NULL",
                                name="fk_beneficiary_releases_claimant_id"), nullable=True),
        sa.Column("receiver_name", sa.String(100), nullable=False),
        sa.Column("receiver_relationship", sa.String(50), nullable=True),
        sa.Column("signature_file_id", sa.String(36),
                  sa.ForeignKey("uploads.file_id", ondelete="RESTRICT",
                                name="fk_beneficiary_releases_signature"), nullable=False),
        sa.Column("photo_file_id", sa.String(36),
                  sa.ForeignKey("uploads.file_id", ondelete="RESTRICT",
                                name="fk_beneficiary_releases_photo"), nullable=True),
        sa.Column("is_override", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("override_reason", sa.Text(), nullable=True),
        sa.Column("released_by_user_id", sa.Integer(),
                  sa.ForeignKey("users.user_id", ondelete="RESTRICT",
                                name="fk_beneficiary_releases_released_by"), nullable=False),
        sa.Column("released_at", TS, nullable=False, server_default=sa.func.now()),
        sa.Column("voided_at", TS, nullable=True),
        sa.Column("voided_by_user_id", sa.Integer(),
                  sa.ForeignKey("users.user_id", ondelete="SET NULL",
                                name="fk_beneficiary_releases_voided_by"), nullable=True),
        sa.Column("void_reason", sa.Text(), nullable=True),
        sa.CheckConstraint("receiver_type IN ('Head', 'Claimant', 'Other')",
                           name="chk_beneficiary_releases_receiver_type"),
        sa.CheckConstraint("receiver_type <> 'Claimant' OR claimant_id IS NOT NULL",
                           name="chk_beneficiary_releases_claimant"),
        sa.CheckConstraint("receiver_type <> 'Other' OR receiver_relationship IS NOT NULL",
                           name="chk_beneficiary_releases_relationship"),
        sa.CheckConstraint("is_override = false OR override_reason IS NOT NULL",
                           name="chk_beneficiary_releases_override_reason"),
        sa.CheckConstraint("voided_at IS NULL OR void_reason IS NOT NULL",
                           name="chk_beneficiary_releases_void_reason"),
    )
    op.create_index("uq_beneficiary_releases_once", "beneficiary_releases",
                    ["distribution_id", "household_id"], unique=True,
                    postgresql_where=sa.text("voided_at IS NULL AND is_override = false"))
    op.create_index("ix_beneficiary_releases_household_id", "beneficiary_releases", ["household_id"])

    op.create_table(
        "beneficiary_release_items",
        sa.Column("release_item_id", sa.Integer(), primary_key=True),
        sa.Column("release_id", sa.Integer(),
                  sa.ForeignKey("beneficiary_releases.release_id", ondelete="CASCADE",
                                name="fk_beneficiary_release_items_release_id"), nullable=False),
        sa.Column("item_id", sa.Integer(),
                  sa.ForeignKey("items.item_id", ondelete="RESTRICT",
                                name="fk_beneficiary_release_items_item_id"), nullable=False),
        sa.Column("quantity", sa.Integer(), nullable=False),
        sa.UniqueConstraint("release_id", "item_id", name="uq_beneficiary_release_items_item"),
        sa.CheckConstraint("quantity > 0", name="chk_beneficiary_release_items_quantity"),
    )


def downgrade() -> None:
    op.drop_table("beneficiary_release_items")
    op.drop_index("ix_beneficiary_releases_household_id", table_name="beneficiary_releases")
    op.drop_index("uq_beneficiary_releases_once", table_name="beneficiary_releases")
    op.drop_table("beneficiary_releases")
    op.drop_table("distribution_pack_items")
    op.drop_index("ix_distributions_barangay_id", table_name="distributions")
    op.drop_index("ix_distributions_report_id", table_name="distributions")
    op.drop_table("distributions")
