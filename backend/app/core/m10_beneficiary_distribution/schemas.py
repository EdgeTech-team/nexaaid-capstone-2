"""Request bodies for Module 10 (beneficiary distribution).

Field cleaners come from core/shared/validators.py and the phone rule from
m4 (normalize_ph_mobile), so a family's name and number follow the same
rules as a donor's."""
from typing import List, Literal, Optional

from pydantic import BaseModel, Field, field_validator, model_validator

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


# ---------------------------------------------------------------- phase 2
class WalkInIn(BaseModel):
    """POST /distributions/{id}/walk-in: a family not registered yet, entered
    by the rep at the distribution. The report and barangay come from the
    distribution. Phone optional (a lookup PIN is made without one)."""
    first_name: str
    family_name: str
    sitio_id: Optional[int] = None
    phone: Optional[str] = None
    member_count: int = Field(ge=1, le=50)
    id_photo: Optional[UploadRefIn] = None
    claimants: List[ClaimantIn] = Field(default_factory=list, max_length=MAX_CLAIMANTS)
    consent: bool

    @field_validator("first_name")
    @classmethod
    def _first(cls, v):
        return clean_person_name(v, "First name")

    @field_validator("family_name")
    @classmethod
    def _family(cls, v):
        return clean_person_name(v, "Family name")

    @field_validator("consent")
    @classmethod
    def _consent(cls, v):
        if v is not True:
            raise ValueError("The family must agree to the Data Privacy notice to be registered.")
        return v

    @field_validator("phone")
    @classmethod
    def _phone(cls, v):
        if v is None or not v.strip():
            return None
        return normalize_ph_mobile(v)


class PhoneIn(BaseModel):
    phone: str

    @field_validator("phone")
    @classmethod
    def _phone(cls, v):
        return normalize_ph_mobile(v)


class StartIn(BaseModel):
    delivery_id: int


class ItemQty(BaseModel):
    item_id: int
    quantity: int = Field(ge=1)


def _unique_items(items):
    if items is not None and len({i.item_id for i in items}) != len(items):
        raise ValueError("List each item once.")
    return items


class PackIn(BaseModel):
    items: List[ItemQty] = Field(min_length=1, max_length=50)

    @field_validator("items")
    @classmethod
    def _unique(cls, v):
        return _unique_items(v)


class ReleaseIn(BaseModel):
    """POST /distributions/{id}/releases. items: the family pack when left out."""
    household_id: int
    receiver_type: Literal["Head", "Claimant", "Other"] = "Head"
    claimant_id: Optional[int] = None
    receiver_name: Optional[str] = None
    receiver_relationship: Optional[str] = None
    items: Optional[List[ItemQty]] = Field(default=None, max_length=50)
    signature_file_id: str = Field(min_length=1, max_length=36)
    photo_file_id: Optional[str] = Field(default=None, max_length=36)
    override_reason: Optional[str] = None
    verify_now: bool = False

    @field_validator("items")
    @classmethod
    def _items(cls, v):
        if v is not None and not v:
            raise ValueError("Release at least one item.")
        return _unique_items(v)

    @field_validator("receiver_name")
    @classmethod
    def _receiver(cls, v):
        return None if v is None or not v.strip() else clean_person_name(v, "Receiver name", 2, 100)

    @field_validator("receiver_relationship")
    @classmethod
    def _relationship(cls, v):
        return None if v is None or not v.strip() else clean_text(v, "Relationship", 2, 50)

    @field_validator("override_reason")
    @classmethod
    def _override(cls, v):
        return None if v is None else clean_text(v, "Override reason", 3, 300)


# ---------------------------------------------------------------- phase 3
LeftoverAction = Literal["Held for next round", "Return to CSWS"]


class SubmitIn(BaseModel):
    """POST /distributions/{id}/submit (also after Needs clarification)."""
    remarks: Optional[str] = Field(default=None, max_length=1000)
    proof_photo_file_id: Optional[str] = Field(default=None, max_length=36)
    leftover_action: Optional[LeftoverAction] = None

    @field_validator("remarks")
    @classmethod
    def _remarks(cls, v):
        return None if v is None or not v.strip() else clean_text(v, "Remarks", 2, 1000)


class ReviewIn(BaseModel):
    decision: Literal["Accepted", "Needs clarification"]
    note: Optional[str] = None

    @field_validator("note")
    @classmethod
    def _note(cls, v):
        return None if v is None or not v.strip() else clean_text(v, "Note", 3, 500)


class ReturnCountIn(BaseModel):
    item_id: int
    counted_quantity: int = Field(ge=0)
    reason: Optional[str] = None

    @field_validator("reason")
    @classmethod
    def _reason(cls, v):
        return None if v is None or not v.strip() else clean_text(v, "Reason", 3, 300)


class ConfirmReturnIn(BaseModel):
    items: List[ReturnCountIn] = Field(min_length=1, max_length=50)

    @field_validator("items")
    @classmethod
    def _unique(cls, v):
        return _unique_items(v)


class FamilyProofIn(BaseModel):
    """Reference number plus the phone number OR the lookup PIN. The phone is
    checked in the route (an invalid one is just a failed try, never a 422
    that would tell the format apart from a wrong number)."""
    reference_no: str = Field(min_length=1, max_length=40)
    phone: Optional[str] = Field(default=None, max_length=30)
    pin: Optional[str] = Field(default=None, max_length=10)

    @field_validator("pin")
    @classmethod
    def _pin(cls, v):
        return None if v is None or not v.strip() else v.strip()

    @field_validator("phone")
    @classmethod
    def _phone_blank(cls, v):
        return None if v is None or not v.strip() else v

    @model_validator(mode="after")
    def _one_proof(self):
        if (self.phone is None) == (self.pin is None):
            raise ValueError("Give your phone number or your PIN (one of them).")
        return self


class ComplaintIn(FamilyProofIn):
    complaint_type: Literal["Not received", "Wrong quantity", "Claimed by someone else", "Other"]
    note: Optional[str] = Field(default=None, max_length=500)

    @field_validator("note")
    @classmethod
    def _note(cls, v):
        return None if v is None or not v.strip() else clean_text(v, "Note", 3, 500)

    @model_validator(mode="after")
    def _other_needs_note(self):
        if self.complaint_type == "Other" and not self.note:
            raise ValueError("Tell us what happened.")
        return self


class ResolveIn(BaseModel):
    resolution_note: str

    @field_validator("resolution_note")
    @classmethod
    def _note(cls, v):
        return clean_text(v, "Resolution note", 3, 500)
