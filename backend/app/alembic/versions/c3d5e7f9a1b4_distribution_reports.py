"""Module 10 phase 3: distribution reports, leftover returns, complaints

Additive only:
  distributions            + remarks, proof photo, leftover choice, submitted /
                             reviewed by and when, review note
  beneficiary_households   + registered_distribution_id (walk-ins per distribution)
  distribution_returns     leftover sent back to CSWS: Pending until CSWS Main
                           Office confirms it (one Pending per distribution)
  distribution_return_items  expected (the balance) and counted quantities
  beneficiary_complaints   "Report a problem" from the public status page

Revision ID: c3d5e7f9a1b4
Revises: b2c4d6e8f0a3
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "c3d5e7f9a1b4"
down_revision: Union[str, Sequence[str], None] = "b2c4d6e8f0a3"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

TS = sa.TIMESTAMP(timezone=True)


def _user_fk(column: str, name: str) -> sa.Column:
    return sa.Column(column, sa.Integer(),
                     sa.ForeignKey("users.user_id", ondelete="SET NULL", name=name), nullable=True)


def upgrade() -> None:
    op.add_column("distributions", sa.Column("remarks", sa.Text(), nullable=True))
    op.add_column("distributions", sa.Column(
        "proof_photo_file_id", sa.String(36),
        sa.ForeignKey("uploads.file_id", ondelete="RESTRICT", name="fk_distributions_proof_photo"),
        nullable=True))
    op.add_column("distributions", sa.Column("leftover_action", sa.String(30), nullable=True))
    op.add_column("distributions", sa.Column("submitted_at", TS, nullable=True))
    op.add_column("distributions", _user_fk("submitted_by_user_id", "fk_distributions_submitted_by"))
    op.add_column("distributions", sa.Column("reviewed_at", TS, nullable=True))
    op.add_column("distributions", _user_fk("reviewed_by_user_id", "fk_distributions_reviewed_by"))
    op.add_column("distributions", sa.Column("review_note", sa.Text(), nullable=True))
    op.create_check_constraint(
        "chk_distributions_leftover_action", "distributions",
        "leftover_action IS NULL OR leftover_action IN ('Held for next round', 'Return to CSWS')")

    op.add_column("beneficiary_households", sa.Column(
        "registered_distribution_id", sa.Integer(),
        sa.ForeignKey("distributions.distribution_id", ondelete="SET NULL",
                      name="fk_beneficiary_households_registered_distribution"),
        nullable=True))

    op.create_table(
        "distribution_returns",
        sa.Column("return_id", sa.Integer(), primary_key=True),
        sa.Column("distribution_id", sa.Integer(),
                  sa.ForeignKey("distributions.distribution_id", ondelete="RESTRICT",
                                name="fk_distribution_returns_distribution_id"), nullable=False),
        sa.Column("report_id", sa.Integer(),
                  sa.ForeignKey("disaster_reports.report_id", ondelete="RESTRICT",
                                name="fk_distribution_returns_report_id"), nullable=False),
        sa.Column("status", sa.String(20), nullable=False, server_default="Pending"),
        sa.Column("created_at", TS, nullable=False, server_default=sa.func.now()),
        _user_fk("created_by_user_id", "fk_distribution_returns_created_by"),
        sa.Column("confirmed_at", TS, nullable=True),
        _user_fk("confirmed_by_user_id", "fk_distribution_returns_confirmed_by"),
        sa.Column("cancelled_at", TS, nullable=True),
        sa.CheckConstraint("status IN ('Pending', 'Confirmed', 'Cancelled')",
                           name="chk_distribution_returns_status"),
    )
    op.create_index("uq_distribution_returns_pending", "distribution_returns", ["distribution_id"],
                    unique=True, postgresql_where=sa.text("status = 'Pending'"))
    op.create_index("ix_distribution_returns_status", "distribution_returns", ["status"])

    op.create_table(
        "distribution_return_items",
        sa.Column("return_item_id", sa.Integer(), primary_key=True),
        sa.Column("return_id", sa.Integer(),
                  sa.ForeignKey("distribution_returns.return_id", ondelete="CASCADE",
                                name="fk_distribution_return_items_return_id"), nullable=False),
        sa.Column("item_id", sa.Integer(),
                  sa.ForeignKey("items.item_id", ondelete="RESTRICT",
                                name="fk_distribution_return_items_item_id"), nullable=False),
        sa.Column("expected_quantity", sa.Integer(), nullable=False),
        sa.Column("counted_quantity", sa.Integer(), nullable=True),
        sa.Column("discrepancy_reason", sa.Text(), nullable=True),
        sa.UniqueConstraint("return_id", "item_id", name="uq_distribution_return_items_item"),
        sa.CheckConstraint("expected_quantity > 0", name="chk_distribution_return_items_expected"),
        sa.CheckConstraint("counted_quantity IS NULL OR counted_quantity >= 0",
                           name="chk_distribution_return_items_counted"),
        sa.CheckConstraint("counted_quantity IS NULL OR counted_quantity = expected_quantity"
                           " OR discrepancy_reason IS NOT NULL",
                           name="chk_distribution_return_items_reason"),
    )

    op.create_table(
        "beneficiary_complaints",
        sa.Column("complaint_id", sa.Integer(), primary_key=True),
        sa.Column("household_id", sa.Integer(),
                  sa.ForeignKey("beneficiary_households.household_id", ondelete="RESTRICT",
                                name="fk_beneficiary_complaints_household_id"), nullable=False),
        sa.Column("complaint_type", sa.String(30), nullable=False),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("status", sa.String(20), nullable=False, server_default="Open"),
        sa.Column("resolution_note", sa.Text(), nullable=True),
        sa.Column("resolved_at", TS, nullable=True),
        _user_fk("resolved_by_user_id", "fk_beneficiary_complaints_resolved_by"),
        sa.Column("created_at", TS, nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint(
            "complaint_type IN ('Not received', 'Wrong quantity', 'Claimed by someone else', 'Other')",
            name="chk_beneficiary_complaints_type"),
        sa.CheckConstraint("status IN ('Open', 'Resolved')", name="chk_beneficiary_complaints_status"),
        sa.CheckConstraint("status <> 'Resolved' OR resolution_note IS NOT NULL",
                           name="chk_beneficiary_complaints_resolution"),
    )
    op.create_index("ix_beneficiary_complaints_status", "beneficiary_complaints", ["status"])
    op.create_index("ix_beneficiary_complaints_household_id", "beneficiary_complaints", ["household_id"])


def downgrade() -> None:
    op.drop_index("ix_beneficiary_complaints_household_id", table_name="beneficiary_complaints")
    op.drop_index("ix_beneficiary_complaints_status", table_name="beneficiary_complaints")
    op.drop_table("beneficiary_complaints")
    op.drop_table("distribution_return_items")
    op.drop_index("ix_distribution_returns_status", table_name="distribution_returns")
    op.drop_index("uq_distribution_returns_pending", table_name="distribution_returns")
    op.drop_table("distribution_returns")
    op.drop_constraint("fk_beneficiary_households_registered_distribution", "beneficiary_households",
                       type_="foreignkey")
    op.drop_column("beneficiary_households", "registered_distribution_id")
    op.drop_constraint("chk_distributions_leftover_action", "distributions", type_="check")
    for col in ("review_note", "reviewed_by_user_id", "reviewed_at", "submitted_by_user_id",
                "submitted_at", "leftover_action", "proof_photo_file_id", "remarks"):
        op.drop_column("distributions", col)
