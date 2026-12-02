"""Module 10 phase 1: beneficiary households, claimants, report closures

Defense revision (Dec 2026): transparency down to the families. Three new
tables, nothing existing is changed (additive only):

  beneficiary_households       one family per disaster report (no account;
                               reference number + phone, or a lookup PIN
                               for walk-ins without a phone)
  beneficiary_claimants        other members allowed to claim
  beneficiary_report_closures  CSWS Main Office closed / reopened a report's
                               beneficiary list (m10-owned, so
                               disaster_reports is not touched)

Every constraint and index is named, as in core/m10_beneficiary_distribution/models.py.

Revision ID: a1b3c5d7e9f2
Revises: d8a2c4e6f0b3
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "a1b3c5d7e9f2"
down_revision: Union[str, Sequence[str], None] = "d8a2c4e6f0b3"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

TS = sa.TIMESTAMP(timezone=True)


def _user_fk(column: str, name: str) -> sa.Column:
    return sa.Column(column, sa.Integer(),
                     sa.ForeignKey("users.user_id", ondelete="SET NULL", name=name), nullable=True)


def upgrade() -> None:
    op.create_table(
        "beneficiary_households",
        sa.Column("household_id", sa.Integer(), primary_key=True),
        sa.Column("report_id", sa.Integer(),
                  sa.ForeignKey("disaster_reports.report_id", ondelete="RESTRICT",
                                name="fk_beneficiary_households_report_id"), nullable=False),
        sa.Column("barangay_id", sa.Integer(),
                  sa.ForeignKey("barangays.barangay_id", ondelete="RESTRICT",
                                name="fk_beneficiary_households_barangay_id"), nullable=False),
        sa.Column("sitio_id", sa.Integer(),
                  sa.ForeignKey("sitios.sitio_id", ondelete="SET NULL",
                                name="fk_beneficiary_households_sitio_id"), nullable=True),
        sa.Column("first_name", sa.String(50), nullable=False),
        sa.Column("family_name", sa.String(50), nullable=False),
        sa.Column("first_name_norm", sa.String(50), nullable=False),
        sa.Column("family_name_norm", sa.String(50), nullable=False),
        sa.Column("phone", sa.String(15), nullable=True),
        sa.Column("lookup_pin_hash", sa.String(128), nullable=True),
        sa.Column("member_count", sa.Integer(), nullable=False),
        sa.Column("id_photo_file_id", sa.String(36),
                  sa.ForeignKey("uploads.file_id", ondelete="SET NULL",
                                name="fk_beneficiary_households_id_photo"), nullable=True),
        sa.Column("id_photo_deleted_at", TS, nullable=True),
        sa.Column("consent_at", TS, nullable=False),
        sa.Column("status", sa.String(20), nullable=False, server_default="Pending"),
        sa.Column("rejection_reason", sa.Text(), nullable=True),
        sa.Column("duplicate_of_household_id", sa.Integer(),
                  sa.ForeignKey("beneficiary_households.household_id", ondelete="SET NULL",
                                name="fk_beneficiary_households_duplicate_of"), nullable=True),
        sa.Column("possible_duplicate_of_id", sa.Integer(),
                  sa.ForeignKey("beneficiary_households.household_id", ondelete="SET NULL",
                                name="fk_beneficiary_households_possible_duplicate_of"), nullable=True),
        sa.Column("registered_at_distribution", sa.Boolean(), nullable=False,
                  server_default=sa.false()),
        _user_fk("registered_by_user_id", "fk_beneficiary_households_registered_by"),
        sa.Column("verified_at", TS, nullable=True),
        _user_fk("verified_by_user_id", "fk_beneficiary_households_verified_by"),
        sa.Column("rejected_at", TS, nullable=True),
        _user_fk("rejected_by_user_id", "fk_beneficiary_households_rejected_by"),
        sa.Column("created_at", TS, nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", TS, nullable=False, server_default=sa.func.now()),
        # NULL phones (walk-ins without one) never collide in a UNIQUE constraint.
        sa.UniqueConstraint("report_id", "phone", name="uq_beneficiary_households_report_phone"),
        sa.CheckConstraint("status IN ('Pending', 'Verified', 'Rejected')",
                           name="chk_beneficiary_households_status"),
        sa.CheckConstraint("member_count >= 1 AND member_count <= 50",
                           name="chk_beneficiary_households_members"),
        sa.CheckConstraint("phone IS NOT NULL OR lookup_pin_hash IS NOT NULL",
                           name="chk_beneficiary_households_contact"),
        sa.CheckConstraint("status <> 'Rejected' OR rejection_reason IS NOT NULL",
                           name="chk_beneficiary_households_reject_reason"),
    )
    op.create_index("ix_beneficiary_households_name", "beneficiary_households",
                    ["report_id", "family_name_norm", "first_name_norm"])
    op.create_index("ix_beneficiary_households_barangay", "beneficiary_households",
                    ["barangay_id", "status"])

    op.create_table(
        "beneficiary_claimants",
        sa.Column("claimant_id", sa.Integer(), primary_key=True),
        sa.Column("household_id", sa.Integer(),
                  sa.ForeignKey("beneficiary_households.household_id", ondelete="CASCADE",
                                name="fk_beneficiary_claimants_household_id"), nullable=False),
        sa.Column("full_name", sa.String(100), nullable=False),
        sa.Column("relationship", sa.String(50), nullable=False),
        sa.Column("created_at", TS, nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_beneficiary_claimants_household_id", "beneficiary_claimants", ["household_id"])

    op.create_table(
        "beneficiary_report_closures",
        sa.Column("report_id", sa.Integer(),
                  sa.ForeignKey("disaster_reports.report_id", ondelete="CASCADE",
                                name="fk_beneficiary_report_closures_report_id"), primary_key=True),
        sa.Column("closed_at", TS, nullable=True),
        _user_fk("closed_by_user_id", "fk_beneficiary_report_closures_closed_by"),
        sa.Column("reopened_at", TS, nullable=True),
        _user_fk("reopened_by_user_id", "fk_beneficiary_report_closures_reopened_by"),
    )


def downgrade() -> None:
    op.drop_table("beneficiary_report_closures")
    op.drop_index("ix_beneficiary_claimants_household_id", table_name="beneficiary_claimants")
    op.drop_table("beneficiary_claimants")
    op.drop_index("ix_beneficiary_households_barangay", table_name="beneficiary_households")
    op.drop_index("ix_beneficiary_households_name", table_name="beneficiary_households")
    op.drop_table("beneficiary_households")
