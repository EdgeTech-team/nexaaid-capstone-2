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
    Date,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    TIMESTAMP,
    UniqueConstraint,
    false,
    func,
    text,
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
        # The family can always look up its status: by phone, or by PIN
        # (until the record is anonymised after the retention period).
        CheckConstraint("phone IS NOT NULL OR lookup_pin_hash IS NOT NULL OR anonymized_at IS NOT NULL",
                        name="chk_beneficiary_households_contact"),
        # Who needs extra care: counts within the family (DSWD DAFAC).
        CheckConstraint(
            "senior_count >= 0 AND pwd_count >= 0 AND pregnant_lactating_count >= 0"
            " AND child_under5_count >= 0 AND senior_count <= member_count"
            " AND pwd_count <= member_count AND pregnant_lactating_count <= member_count"
            " AND child_under5_count <= member_count",
            name="chk_beneficiary_households_care"),
        # A walk-in sent twice on a bad connection is saved once.
        UniqueConstraint("client_ref", name="uq_beneficiary_households_client_ref"),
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
    # The ID card number, never stored: HMAC (like the lookup PIN), only to
    # find the same ID registered twice in one disaster event.
    id_number_hash = Column(String(128), nullable=True)
    # A walk-in with no ID photo: why (e.g. "ID lost in the flood").
    no_id_reason = Column(Text, nullable=True)
    senior_count = Column(Integer, nullable=False, default=0, server_default="0")
    pwd_count = Column(Integer, nullable=False, default=0, server_default="0")
    pregnant_lactating_count = Column(Integer, nullable=False, default=0, server_default="0")
    child_under5_count = Column(Integer, nullable=False, default=0, server_default="0")
    # The app's id for a walk-in request (retries are saved once).
    client_ref = Column(String(36), nullable=True)
    # Names, phone and PIN removed after the record retention period.
    anonymized_at = Column(TIMESTAMP(timezone=True), nullable=True)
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
    # Why it was flagged: "Same name", "Similar name", "Same ID number" ...
    duplicate_reason = Column(String(120), nullable=True)
    registered_at_distribution = Column(Boolean, nullable=False, default=False, server_default=false())
    registered_by_user_id = Column(
        Integer,
        ForeignKey("users.user_id", ondelete="SET NULL", name="fk_beneficiary_households_registered_by"),
        nullable=True,
    )
    # Phase 3: the distribution a walk-in was registered at (the report counts them).
    registered_distribution_id = Column(
        Integer,
        ForeignKey("distributions.distribution_id", ondelete="SET NULL",
                   name="fk_beneficiary_households_registered_distribution"),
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

    @property
    def needs_extra_care(self) -> bool:
        """Served first: a senior, PWD, pregnant or lactating mother, or a
        child under 5 in the family."""
        return bool((self.senior_count or 0) + (self.pwd_count or 0)
                    + (self.pregnant_lactating_count or 0) + (self.child_under5_count or 0))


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


# ---------------------------------------------------------------------------
# Phase 2 (migration b2c4d6e8f0a3): distributions and releases
# ---------------------------------------------------------------------------
DISTRIBUTION_STATUSES = ("Ongoing", "Submitted", "Accepted", "Needs clarification")


class Distribution(Base):
    """The barangay hands the goods of ONE Confirmed delivery to families.
    Stock = what the barangay counted on the receipt (receipt_items.
    received_quantity per item; the sent quantity for receipts saved before
    counting started). Ongoing -> Submitted -> Accepted / Needs
    clarification (-> Submitted again); the report fields come in phase 3."""
    __tablename__ = "distributions"
    __table_args__ = (
        UniqueConstraint("delivery_id", name="uq_distributions_delivery_id"),
        CheckConstraint(
            "status IN ('Ongoing', 'Submitted', 'Accepted', 'Needs clarification')",
            name="chk_distributions_status",
        ),
        Index("ix_distributions_report_id", "report_id"),
        Index("ix_distributions_barangay_id", "barangay_id"),
        CheckConstraint(
            "leftover_action IS NULL OR leftover_action IN ('Held for next round', 'Return to CSWS')",
            name="chk_distributions_leftover_action",
        ),
        CheckConstraint("large_family_from IS NULL OR (large_family_from >= 2 AND large_family_from <= 50)",
                        name="chk_distributions_large_family"),
    )

    distribution_id = Column(Integer, primary_key=True)
    delivery_id = Column(
        Integer,
        ForeignKey("deliveries.delivery_id", ondelete="RESTRICT", name="fk_distributions_delivery_id"),
        nullable=False,
    )
    report_id = Column(
        Integer,
        ForeignKey("disaster_reports.report_id", ondelete="RESTRICT", name="fk_distributions_report_id"),
        nullable=False,
    )
    barangay_id = Column(
        Integer,
        ForeignKey("barangays.barangay_id", ondelete="RESTRICT", name="fk_distributions_barangay_id"),
        nullable=False,
    )
    status = Column(String(30), nullable=False, server_default="Ongoing")
    started_by_user_id = Column(
        Integer,
        ForeignKey("users.user_id", ondelete="SET NULL", name="fk_distributions_started_by"),
        nullable=True,
    )
    started_at = Column(TIMESTAMP(timezone=True), nullable=False, server_default=func.now())

    # Phase 3 (migration c3d5e7f9a1b4): the distribution report.
    remarks = Column(Text, nullable=True)
    proof_photo_file_id = Column(
        String(36),
        ForeignKey("uploads.file_id", ondelete="RESTRICT", name="fk_distributions_proof_photo"),
        nullable=True,
    )
    # What happens to stock left over: NULL when nothing is left.
    leftover_action = Column(String(30), nullable=True)
    submitted_at = Column(TIMESTAMP(timezone=True), nullable=True)
    submitted_by_user_id = Column(
        Integer,
        ForeignKey("users.user_id", ondelete="SET NULL", name="fk_distributions_submitted_by"),
        nullable=True,
    )
    reviewed_at = Column(TIMESTAMP(timezone=True), nullable=True)
    reviewed_by_user_id = Column(
        Integer,
        ForeignKey("users.user_id", ondelete="SET NULL", name="fk_distributions_reviewed_by"),
        nullable=True,
    )
    review_note = Column(Text, nullable=True)
    # Families with at least this many members get the bigger pack
    # (DistributionPackItem.large_quantity). NULL: one pack for everyone.
    large_family_from = Column(Integer, nullable=True)
    # Leftovers "Held for next round" must be handed out (resume) or sent
    # back by then; set when CSWS accepts the report.
    hold_until = Column(TIMESTAMP(timezone=True), nullable=True)

    pack_items = relationship(
        "DistributionPackItem", back_populates="distribution", cascade="all, delete-orphan",
        order_by="DistributionPackItem.item_id",
    )
    delivery = relationship("Delivery")


class DistributionPackItem(Base):
    """The default family pack: what each family gets unless the rep edits
    the release."""
    __tablename__ = "distribution_pack_items"
    __table_args__ = (
        UniqueConstraint("distribution_id", "item_id", name="uq_distribution_pack_items_item"),
        CheckConstraint("quantity > 0", name="chk_distribution_pack_items_quantity"),
        CheckConstraint("large_quantity IS NULL OR large_quantity > 0",
                        name="chk_distribution_pack_items_large"),
    )

    pack_item_id = Column(Integer, primary_key=True)
    distribution_id = Column(
        Integer,
        ForeignKey("distributions.distribution_id", ondelete="CASCADE",
                   name="fk_distribution_pack_items_distribution_id"),
        nullable=False,
    )
    item_id = Column(
        Integer,
        ForeignKey("items.item_id", ondelete="RESTRICT", name="fk_distribution_pack_items_item_id"),
        nullable=False,
    )
    quantity = Column(Integer, nullable=False)
    # For families of Distribution.large_family_from or more (NULL: same).
    large_quantity = Column(Integer, nullable=True)

    distribution = relationship("Distribution", back_populates="pack_items")


class BeneficiaryRelease(Base):
    """Goods handed to one household from one distribution.

    Once per household per day (Philippine calendar day, every delivery
    counted): the partial unique index uq_beneficiary_releases_daily covers
    releases that are neither cancelled (voided) nor "given again"
    (is_override), so a second release that day needs the rep's reason, and
    a cancelled release frees the household again. Rows are never deleted; a
    cancellation keeps who, when and why. RL-2026-000512 is worked out from
    the id."""
    __tablename__ = "beneficiary_releases"
    __table_args__ = (
        Index(
            "uq_beneficiary_releases_daily", "household_id", "release_day", unique=True,
            postgresql_where=text("voided_at IS NULL AND is_override = false"),
            sqlite_where=text("voided_at IS NULL AND is_override = 0"),
        ),
        UniqueConstraint("client_ref", name="uq_beneficiary_releases_client_ref"),
        CheckConstraint("signature_file_id IS NOT NULL OR proof_deleted_at IS NOT NULL",
                        name="chk_beneficiary_releases_signature"),
        Index("ix_beneficiary_releases_household_id", "household_id"),
        CheckConstraint("receiver_type IN ('Head', 'Claimant', 'Other')",
                        name="chk_beneficiary_releases_receiver_type"),
        CheckConstraint("receiver_type <> 'Claimant' OR claimant_id IS NOT NULL",
                        name="chk_beneficiary_releases_claimant"),
        CheckConstraint("receiver_type <> 'Other' OR receiver_relationship IS NOT NULL",
                        name="chk_beneficiary_releases_relationship"),
        CheckConstraint("is_override = false OR override_reason IS NOT NULL",
                        name="chk_beneficiary_releases_override_reason"),
        CheckConstraint("voided_at IS NULL OR void_reason IS NOT NULL",
                        name="chk_beneficiary_releases_void_reason"),
    )

    release_id = Column(Integer, primary_key=True)
    distribution_id = Column(
        Integer,
        ForeignKey("distributions.distribution_id", ondelete="RESTRICT",
                   name="fk_beneficiary_releases_distribution_id"),
        nullable=False,
    )
    household_id = Column(
        Integer,
        ForeignKey("beneficiary_households.household_id", ondelete="RESTRICT",
                   name="fk_beneficiary_releases_household_id"),
        nullable=False,
    )
    receiver_type = Column(String(10), nullable=False)
    claimant_id = Column(
        Integer,
        ForeignKey("beneficiary_claimants.claimant_id", ondelete="SET NULL",
                   name="fk_beneficiary_releases_claimant_id"),
        nullable=True,
    )
    # Copied at release time, so the record never changes later.
    receiver_name = Column(String(100), nullable=False)
    receiver_relationship = Column(String(50), nullable=True)
    # NULL only after the record retention period deleted it (proof_deleted_at).
    signature_file_id = Column(
        String(36),
        ForeignKey("uploads.file_id", ondelete="RESTRICT", name="fk_beneficiary_releases_signature"),
        nullable=True,
    )
    photo_file_id = Column(
        String(36),
        ForeignKey("uploads.file_id", ondelete="RESTRICT", name="fk_beneficiary_releases_photo"),
        nullable=True,
    )
    is_override = Column(Boolean, nullable=False, default=False, server_default=false())
    override_reason = Column(Text, nullable=True)
    released_by_user_id = Column(
        Integer,
        ForeignKey("users.user_id", ondelete="RESTRICT", name="fk_beneficiary_releases_released_by"),
        nullable=False,
    )
    released_at = Column(TIMESTAMP(timezone=True), nullable=False, server_default=func.now())
    # The Philippine calendar day of released_at: the once-a-day rule.
    # Always set by the app. The database also defaults it to today's
    # Philippine date (migration d5f7a9c1e3b6) for servers on older code.
    release_day = Column(Date, nullable=False)
    # The app's id for this release request: a retry on a bad connection
    # gets the same release back instead of a second one.
    client_ref = Column(String(36), nullable=True)
    # Signature and photo deleted after the record retention period.
    proof_deleted_at = Column(TIMESTAMP(timezone=True), nullable=True)
    voided_at = Column(TIMESTAMP(timezone=True), nullable=True)
    voided_by_user_id = Column(
        Integer,
        ForeignKey("users.user_id", ondelete="SET NULL", name="fk_beneficiary_releases_voided_by"),
        nullable=True,
    )
    void_reason = Column(Text, nullable=True)

    items = relationship(
        "BeneficiaryReleaseItem", back_populates="release", cascade="all, delete-orphan",
        order_by="BeneficiaryReleaseItem.item_id",
    )
    household = relationship("BeneficiaryHousehold")
    distribution = relationship("Distribution")

    @property
    def release_no(self):
        """RL-2026-000512: year released, release_id as 6 digits."""
        if self.release_id is None or self.released_at is None:
            return None
        return f"RL-{self.released_at.year}-{self.release_id:06d}"


class BeneficiaryReleaseItem(Base):
    __tablename__ = "beneficiary_release_items"
    __table_args__ = (
        UniqueConstraint("release_id", "item_id", name="uq_beneficiary_release_items_item"),
        CheckConstraint("quantity > 0", name="chk_beneficiary_release_items_quantity"),
    )

    release_item_id = Column(Integer, primary_key=True)
    release_id = Column(
        Integer,
        ForeignKey("beneficiary_releases.release_id", ondelete="CASCADE",
                   name="fk_beneficiary_release_items_release_id"),
        nullable=False,
    )
    item_id = Column(
        Integer,
        ForeignKey("items.item_id", ondelete="RESTRICT", name="fk_beneficiary_release_items_item_id"),
        nullable=False,
    )
    quantity = Column(Integer, nullable=False)

    release = relationship("BeneficiaryRelease", back_populates="items")


# ---------------------------------------------------------------------------
# Phase 3 (migration c3d5e7f9a1b4): leftover returns and complaints
# ---------------------------------------------------------------------------
class DistributionReturn(Base):
    """Leftover stock the barangay sends back to CSWS ("Return to CSWS").

    Pending when the distribution is submitted; CSWS Main Office confirms it
    with what it counted, and only then are the goods added back to the
    report's inventory (m5 add_to_stock, under its row lock). Cancelled when
    the rep changes the leftover choice before the report is accepted. At
    most one Pending return per distribution (partial unique index)."""
    __tablename__ = "distribution_returns"
    __table_args__ = (
        CheckConstraint("status IN ('Pending', 'Confirmed', 'Cancelled')",
                        name="chk_distribution_returns_status"),
        Index("uq_distribution_returns_pending", "distribution_id", unique=True,
              postgresql_where=text("status = 'Pending'"),
              sqlite_where=text("status = 'Pending'")),
        Index("ix_distribution_returns_status", "status"),
    )

    return_id = Column(Integer, primary_key=True)
    distribution_id = Column(
        Integer,
        ForeignKey("distributions.distribution_id", ondelete="RESTRICT",
                   name="fk_distribution_returns_distribution_id"),
        nullable=False,
    )
    report_id = Column(
        Integer,
        ForeignKey("disaster_reports.report_id", ondelete="RESTRICT",
                   name="fk_distribution_returns_report_id"),
        nullable=False,
    )
    status = Column(String(20), nullable=False, server_default="Pending")
    created_at = Column(TIMESTAMP(timezone=True), nullable=False, server_default=func.now())
    created_by_user_id = Column(
        Integer,
        ForeignKey("users.user_id", ondelete="SET NULL", name="fk_distribution_returns_created_by"),
        nullable=True,
    )
    confirmed_at = Column(TIMESTAMP(timezone=True), nullable=True)
    confirmed_by_user_id = Column(
        Integer,
        ForeignKey("users.user_id", ondelete="SET NULL", name="fk_distribution_returns_confirmed_by"),
        nullable=True,
    )
    cancelled_at = Column(TIMESTAMP(timezone=True), nullable=True)

    items = relationship("DistributionReturnItem", back_populates="ret", cascade="all, delete-orphan",
                         order_by="DistributionReturnItem.item_id")
    distribution = relationship("Distribution")


class DistributionReturnItem(Base):
    __tablename__ = "distribution_return_items"
    __table_args__ = (
        UniqueConstraint("return_id", "item_id", name="uq_distribution_return_items_item"),
        CheckConstraint("expected_quantity > 0", name="chk_distribution_return_items_expected"),
        CheckConstraint("counted_quantity IS NULL OR counted_quantity >= 0",
                        name="chk_distribution_return_items_counted"),
        CheckConstraint("counted_quantity IS NULL OR counted_quantity = expected_quantity"
                        " OR discrepancy_reason IS NOT NULL",
                        name="chk_distribution_return_items_reason"),
    )

    return_item_id = Column(Integer, primary_key=True)
    return_id = Column(
        Integer,
        ForeignKey("distribution_returns.return_id", ondelete="CASCADE",
                   name="fk_distribution_return_items_return_id"),
        nullable=False,
    )
    item_id = Column(
        Integer,
        ForeignKey("items.item_id", ondelete="RESTRICT", name="fk_distribution_return_items_item_id"),
        nullable=False,
    )
    expected_quantity = Column(Integer, nullable=False)     # the balance when submitted
    counted_quantity = Column(Integer, nullable=True)       # what CSWS counted on arrival
    discrepancy_reason = Column(Text, nullable=True)

    ret = relationship("DistributionReturn", back_populates="items")


COMPLAINT_TYPES = ("Not received", "Wrong quantity", "Claimed by someone else", "Other")


class BeneficiaryComplaint(Base):
    """"Report a problem" from the public status page. Goes to CSWS Main
    Office only, never to the barangay."""
    __tablename__ = "beneficiary_complaints"
    __table_args__ = (
        CheckConstraint(
            "complaint_type IN ('Not received', 'Wrong quantity', 'Claimed by someone else', 'Other')",
            name="chk_beneficiary_complaints_type",
        ),
        CheckConstraint("status IN ('Open', 'Resolved')", name="chk_beneficiary_complaints_status"),
        CheckConstraint("status <> 'Resolved' OR resolution_note IS NOT NULL",
                        name="chk_beneficiary_complaints_resolution"),
        Index("ix_beneficiary_complaints_status", "status"),
        Index("ix_beneficiary_complaints_household_id", "household_id"),
    )

    complaint_id = Column(Integer, primary_key=True)
    household_id = Column(
        Integer,
        ForeignKey("beneficiary_households.household_id", ondelete="RESTRICT",
                   name="fk_beneficiary_complaints_household_id"),
        nullable=False,
    )
    complaint_type = Column(String(30), nullable=False)
    note = Column(Text, nullable=True)
    # The release the family is complaining about, when they picked one.
    release_id = Column(
        Integer,
        ForeignKey("beneficiary_releases.release_id", ondelete="SET NULL",
                   name="fk_beneficiary_complaints_release_id"),
        nullable=True,
    )
    status = Column(String(20), nullable=False, server_default="Open")
    resolution_note = Column(Text, nullable=True)
    resolved_at = Column(TIMESTAMP(timezone=True), nullable=True)
    resolved_by_user_id = Column(
        Integer,
        ForeignKey("users.user_id", ondelete="SET NULL", name="fk_beneficiary_complaints_resolved_by"),
        nullable=True,
    )
    created_at = Column(TIMESTAMP(timezone=True), nullable=False, server_default=func.now())

    household = relationship("BeneficiaryHousehold")

    @property
    def reference_no(self):
        if self.complaint_id is None or self.created_at is None:
            return None
        return f"CP-{self.created_at.year}-{self.complaint_id:06d}"


# ---------------------------------------------------------------------------
# Safeguards (migration d5f7a9c1e3b6): messages to the family's phone
# ---------------------------------------------------------------------------
MESSAGE_STATUSES = ("Pending", "Sent", "Failed", "Skipped")


class BeneficiaryMessage(Base):
    """A text message to the family's registered phone: registered,
    verified, not accepted, goods received, a release cancelled, an answer
    to their complaint. The phone is read from the household when sending
    (never copied here). Skipped when there is no phone or SMS is not set
    up; Failed ones are retried by the retention job (3 tries)."""
    __tablename__ = "beneficiary_messages"
    __table_args__ = (
        CheckConstraint("status IN ('Pending', 'Sent', 'Failed', 'Skipped')",
                        name="chk_beneficiary_messages_status"),
        Index("ix_beneficiary_messages_status", "status"),
        Index("ix_beneficiary_messages_household_id", "household_id"),
    )

    message_id = Column(Integer, primary_key=True)
    household_id = Column(
        Integer,
        ForeignKey("beneficiary_households.household_id", ondelete="CASCADE",
                   name="fk_beneficiary_messages_household_id"),
        nullable=False,
    )
    kind = Column(String(30), nullable=False)
    body = Column(Text, nullable=False)
    status = Column(String(10), nullable=False, server_default="Pending")
    attempts = Column(Integer, nullable=False, default=0, server_default="0")
    last_error = Column(String(200), nullable=True)
    created_at = Column(TIMESTAMP(timezone=True), nullable=False, server_default=func.now())
    sent_at = Column(TIMESTAMP(timezone=True), nullable=True)
