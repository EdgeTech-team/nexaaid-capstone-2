"""Request bodies for Module 10 (beneficiary distribution).

Field cleaners come from core/shared/validators.py and the phone rule from
m4 (normalize_ph_mobile), so a family's name and number follow the same
rules as a donor's."""
from typing import List, Literal, Optional

from pydantic import BaseModel, Field, field_validator

from core.m4_donation_management.physical_donation_schema import normalize_ph_mobile
from core.shared.validators import clean_person_name, clean_text

HouseholdStatus = Literal["Pending", "Verified", "Rejected"]
MAX_CLAIMANTS = 10


class UploadRefIn(BaseModel):
    """A file from POST /uploads: its file_id, and the claim_token the
    upload answered with when it was made without logging in."""
    file_id: str = Field(min_length=1, max_length=36)
    claim_token: Optional[str] = Field(default=None, max_length=200)


class ClaimantIn(BaseModel):
    full_name: str
    relationship: str

    @field_validator("full_name")
    @classmethod
    def _name(cls, v):
        return clean_person_name(v, "Claimant name", 2, 100)

    @field_validator("relationship")
    @classmethod
    def _relationship(cls, v):
        return clean_text(v, "Relationship", 2, 50)


class RegistrationIn(BaseModel):
    """POST /public/beneficiaries (landing page, no account)."""
    first_name: str
    family_name: str
    barangay_id: int
    sitio_id: Optional[int] = None
    report_id: int
    phone: str
    member_count: int = Field(ge=1, le=50)
    id_photo: UploadRefIn
    claimants: List[ClaimantIn] = Field(default_factory=list, max_length=MAX_CLAIMANTS)
    consent: bool
    website: Optional[str] = None          # hidden bot trap: people never fill it in

    @field_validator("first_name")
    @classmethod
    def _first(cls, v):
        return clean_person_name(v, "First name")

    @field_validator("family_name")
    @classmethod
    def _family(cls, v):
        return clean_person_name(v, "Family name")

    @field_validator("phone")
    @classmethod
    def _phone(cls, v):
        return normalize_ph_mobile(v)

    @field_validator("consent")
    @classmethod
    def _consent(cls, v):
        if v is not True:
            raise ValueError("Please read the Data Privacy notice and agree to it to register.")
        return v


class ReasonIn(BaseModel):
    reason: str

    @field_validator("reason")
    @classmethod
    def _reason(cls, v):
        return clean_text(v, "Reason", 3, 300)


class MergeIn(BaseModel):
    keep_household_id: int
