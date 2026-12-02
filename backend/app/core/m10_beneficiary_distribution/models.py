"""Module 10 (defense revision, Dec 2026): beneficiary distribution.

The panel asked for transparency down to the families who receive the goods.
Phase 1 tables (migration a1b3c5d7e9f2):

beneficiary_households      one family per disaster report. The family head
                            has no account: a reference number (BEN-2026-000231,
                            worked out from the id) plus the phone number, or a
                            6-digit lookup PIN for a walk-in without a phone,
                            identifies them (like guest donors in m4).
beneficiary_claimants       other household members allowed to claim.
beneficiary_report_closures CSWS Main Office closes a report's beneficiary
                            list: no new registrations, and the ID-photo
                            retention clock starts. Owned by m10 so the m2
                            table disaster_reports is not changed.

Every constraint and index is named here and in the migration, so
tests/shared/test_models_match_migrations.py sees no difference.
"""
from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Column,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    TIMESTAMP,
    UniqueConstraint,
    false,
    func,
)
from sqlalchemy.orm import relationship

from core.shared.database import Base
from core.shared.upload_model import Upload  # noqa: F401  (id_photo_file_id -> uploads.file_id)

HOUSEHOLD_STATUSES = ("Pending", "Verified", "Rejected")


class BeneficiaryHousehold(Base):
    __tablename__ = "beneficiary_households"
    __table_args__ = (
        # One registration per phone number per report. NULL phones (walk-ins
        # without a phone) never collide: Postgres and SQLite both treat
        # NULLs as distinct in a UNIQUE constraint.
        UniqueConstraint("report_id", "phone", name="uq_beneficiary_households_report_phone"),
        CheckConstraint(
            "status IN ('Pending', 'Verified', 'Rejected')",
            name="chk_beneficiary_households_status",
        ),
        CheckConstraint("member_count >= 1 AND member_count <= 50",
                        name="chk_beneficiary_households_members"),
        # The family can always look up its status: by phone, or by PIN.
        CheckConstraint("phone IS NOT NULL OR lookup_pin_hash IS NOT NULL",
                        name="chk_beneficiary_households_contact"),
        CheckConstraint("status <> 'Rejected' OR rejection_reason IS NOT NULL",
                        name="chk_beneficiary_households_reject_reason"),
        # The name duplicate check: same head name in the same report.
        Index("ix_beneficiary_households_name", "report_id", "family_name_norm", "first_name_norm"),
        Index("ix_beneficiary_households_barangay", "barangay_id", "status"),
    )

    household_id = Column(Integer, primary_key=True)
    report_id = Column(
        Integer,
        ForeignKey("disaster_reports.report_id", ondelete="RESTRICT",
                   name="fk_beneficiary_households_report_id"),
        nullable=False,
    )
    barangay_id = Column(
        Integer,
        ForeignKey("barangays.barangay_id", ondelete="RESTRICT",
                   name="fk_beneficiary_households_barangay_id"),
        nullable=False,
    )
    sitio_id = Column(
        Integer,
        ForeignKey("sitios.sitio_id", ondelete="SET NULL", name="fk_beneficiary_households_sitio_id"),
        nullable=True,
    )
    first_name = Column(String(50), nullable=False)
    family_name = Column(String(50), nullable=False)
    # Trimmed, single-spaced, lower case: what the duplicate check compares.
    first_name_norm = Column(String(50), nullable=False)
    family_name_norm = Column(String(50), nullable=False)
    phone = Column(String(15), nullable=True)            # 09XXXXXXXXX; NULL only for walk-ins
    # Walk-ins without a phone: HMAC of the 6-digit lookup PIN (as m8's
    # handover code). The PIN itself is shown once to the rep.
    lookup_pin_hash = Column(String(128), nullable=True)
    member_count = Column(Integer, nullable=False)
    id_photo_file_id = Column(
        String(36),
        ForeignKey("uploads.file_id", ondelete="SET NULL", name="fk_beneficiary_households_id_photo"),
        nullable=True,
    )
    # Set when the retention clean-up deleted the ID photo (RA 10173).
    id_photo_deleted_at = Column(TIMESTAMP(timezone=True), nullable=True)
    consent_at = Column(TIMESTAMP(timezone=True), nullable=False)

    status = Column(String(20), nullable=False, server_default="Pending")
    rejection_reason = Column(Text, nullable=True)
    # Merge: this household was rejected as a duplicate of that one.
    duplicate_of_household_id = Column(
        Integer,
        ForeignKey("beneficiary_households.household_id", ondelete="SET NULL",
                   name="fk_beneficiary_households_duplicate_of"),
        nullable=True,
    )
    # Flag "possible duplicate": same head name, barangay and sitio in the
    # same report. Must be resolved (merge or "not a duplicate") first.
    possible_duplicate_of_id = Column(
        Integer,
        ForeignKey("beneficiary_households.household_id", ondelete="SET NULL",
                   name="fk_beneficiary_households_possible_duplicate_of"),
        nullable=True,
    )
    registered_at_distribution = Column(Boolean, nullable=False, default=False, server_default=false())
    registered_by_user_id = Column(
        Integer,
        ForeignKey("users.user_id", ondelete="SET NULL", name="fk_beneficiary_households_registered_by"),
        nullable=True,
    )
    verified_at = Column(TIMESTAMP(timezone=True), nullable=True)
    verified_by_user_id = Column(
        Integer,
        ForeignKey("users.user_id", ondelete="SET NULL", name="fk_beneficiary_households_verified_by"),
        nullable=True,
    )
    rejected_at = Column(TIMESTAMP(timezone=True), nullable=True)
    rejected_by_user_id = Column(
        Integer,
        ForeignKey("users.user_id", ondelete="SET NULL", name="fk_beneficiary_households_rejected_by"),
        nullable=True,
    )
    created_at = Column(TIMESTAMP(timezone=True), nullable=False, server_default=func.now())
    updated_at = Column(TIMESTAMP(timezone=True), nullable=False, server_default=func.now(),
                        onupdate=func.now())

    claimants = relationship(
        "BeneficiaryClaimant", back_populates="household", cascade="all, delete-orphan",
        order_by="BeneficiaryClaimant.claimant_id",
    )
    report = relationship("DisasterReport")
    barangay = relationship("Barangay")
    sitio = relationship("Sitio")

    @property
    def reference_no(self):
        """BEN-2026-000231: year registered, household_id as 6 digits.
        Worked out, never stored (like Receipt.reference_no)."""
        if self.household_id is None or self.created_at is None:
            return None
        return f"BEN-{self.created_at.year}-{self.household_id:06d}"

    @property
    def flagged(self) -> bool:
        return self.possible_duplicate_of_id is not None and self.status != "Rejected"


class BeneficiaryClaimant(Base):
    """Another household member the family allows to claim the goods."""
    __tablename__ = "beneficiary_claimants"

    claimant_id = Column(Integer, primary_key=True)
    household_id = Column(
        Integer,
        ForeignKey("beneficiary_households.household_id", ondelete="CASCADE",
                   name="fk_beneficiary_claimants_household_id"),
        nullable=False, index=True,
    )
    full_name = Column(String(100), nullable=False)
    relationship_to_head = Column("relationship", String(50), nullable=False)
    created_at = Column(TIMESTAMP(timezone=True), nullable=False, server_default=func.now())

    household = relationship("BeneficiaryHousehold", back_populates="claimants")


class BeneficiaryReportClosure(Base):
    """CSWS Main Office closed (or reopened) a report's beneficiary list.

    Closed = closed_at is set: public registration stops, and ID photos of
    the report's households are deleted BENEFICIARY_ID_RETENTION_DAYS after
    closed_at. Reopening clears closed_at (the clock stops) and keeps who
    reopened it; ID photos already deleted stay deleted. The audit log keeps
    every close and reopen."""
    __tablename__ = "beneficiary_report_closures"

    report_id = Column(
        Integer,
        ForeignKey("disaster_reports.report_id", ondelete="CASCADE",
                   name="fk_beneficiary_report_closures_report_id"),
        primary_key=True,
    )
    closed_at = Column(TIMESTAMP(timezone=True), nullable=True)
    closed_by_user_id = Column(
        Integer,
        ForeignKey("users.user_id", ondelete="SET NULL", name="fk_beneficiary_report_closures_closed_by"),
        nullable=True,
    )
    reopened_at = Column(TIMESTAMP(timezone=True), nullable=True)
    reopened_by_user_id = Column(
        Integer,
        ForeignKey("users.user_id", ondelete="SET NULL",
                   name="fk_beneficiary_report_closures_reopened_by"),
        nullable=True,
    )
