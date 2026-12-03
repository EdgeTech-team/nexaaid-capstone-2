"""Request bodies for Module 10 (beneficiary distribution).

Field cleaners come from core/shared/validators.py and the phone rule from
core/shared (clean_ph_mobile: 09XXXXXXXXX, 11 digits; +63 is turned into 09),
so a family's name and number follow the same
rules as a donor's."""
from typing import List, Literal, Optional

from pydantic import BaseModel, Field, field_validator, model_validator

from core.shared.validators import clean_person_name, clean_ph_mobile, clean_text

HouseholdStatus = Literal["Pending", "Verified", "Rejected"]
MAX_CLAIMANTS = 10
MAX_MEMBERS = 50          # also chk_beneficiary_households_member_count

# A claimant's relationship to the family head: the app's dropdown shows
# exactly these (family_common.dart familyRelationships).
RELATIONSHIPS = (
    "Wife", "Husband", "Son", "Daughter", "Father", "Mother", "Brother", "Sister",
    "Grandfather", "Grandmother", "Grandson", "Granddaughter",
    "Son-in-law", "Daughter-in-law", "Uncle", "Aunt", "Nephew", "Niece", "Cousin",
    "Other relative",
)
_RELATIONSHIP_BY_KEY = {r.lower(): r for r in RELATIONSHIPS}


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
        r = _RELATIONSHIP_BY_KEY.get(clean_text(v, "Relationship", 2, 50).lower())
        if r is None:
            raise ValueError("Choose the relationship from the list.")
        return r


CARE_FIELDS = ("senior_count", "pwd_count", "pregnant_lactating_count", "child_under5_count")
_CLIENT_REF = r"^[A-Za-z0-9-]{8,36}$"


class _FamilyFacts(BaseModel):
    """What both the public form and a walk-in tell about the family."""
    member_count: int = Field(ge=1, le=MAX_MEMBERS)
    # Who needs extra care (DSWD DAFAC): served first at the distribution.
    senior_count: int = Field(default=0, ge=0, le=MAX_MEMBERS)
    pwd_count: int = Field(default=0, ge=0, le=MAX_MEMBERS)
    pregnant_lactating_count: int = Field(default=0, ge=0, le=MAX_MEMBERS)
    child_under5_count: int = Field(default=0, ge=0, le=MAX_MEMBERS)
    # Optional ID card number: only its HMAC is kept (duplicate check).
    id_number: Optional[str] = Field(default=None, max_length=40)

    @field_validator("id_number")
    @classmethod
    def _id_number(cls, v):
        if v is None or not v.strip():
            return None
        if len("".join(ch for ch in v if ch.isalnum())) < 4:
            raise ValueError("Type the ID number as printed on the card, or leave it empty.")
        return v.strip()

    @model_validator(mode="after")
    def _care_within_family(self):
        for f in CARE_FIELDS:
            if getattr(self, f) > self.member_count:
                raise ValueError("The number of seniors, PWDs, pregnant or nursing mothers and "
                                 "young children cannot be more than the people in the family.")
        return self


class VerifyChecksIn(BaseModel):
    """The rep confirms both before a family is verified."""
    identity_checked: bool = False      # saw a valid ID, or a barangay official knows them
    lives_in_area: bool = False         # lives in this barangay and was affected


class RegistrationIn(_FamilyFacts):
    """POST /public/beneficiaries (landing page, no account)."""
    first_name: str
    family_name: str
    barangay_id: int
    sitio_id: Optional[int] = None
    report_id: int
    phone: str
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
        return clean_ph_mobile(v)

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
class WalkInIn(_FamilyFacts, VerifyChecksIn):
    """POST /distributions/{id}/walk-in: a family not registered yet, entered
    by the rep at the distribution. The report and barangay come from the
    distribution. Phone optional (a lookup PIN is made without one).

    A photo of their ID, or the reason there is none (e.g. lost in the
    flood); and the rep's two verification checks, since a walk-in is
    verified on the spot. CSWS sees every walk-in in the report review."""
    first_name: str
    family_name: str
    sitio_id: Optional[int] = None
    phone: Optional[str] = None
    id_photo: Optional[UploadRefIn] = None
    no_id_reason: Optional[str] = None
    claimants: List[ClaimantIn] = Field(default_factory=list, max_length=MAX_CLAIMANTS)
    consent: bool
    client_ref: Optional[str] = Field(default=None, pattern=_CLIENT_REF)

    @field_validator("no_id_reason")
    @classmethod
    def _no_id(cls, v):
        return None if v is None or not v.strip() else clean_text(v, "Reason for no ID", 3, 200)

    @model_validator(mode="after")
    def _id_or_reason(self):
        if self.id_photo is None and self.no_id_reason is None:
            raise ValueError("Take a photo of their ID, or write why they have none.")
        return self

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
        return clean_ph_mobile(v)


class PhoneIn(BaseModel):
    phone: str

    @field_validator("phone")
    @classmethod
    def _phone(cls, v):
        return clean_ph_mobile(v)


class StartIn(BaseModel):
    delivery_id: int


class ItemQty(BaseModel):
    item_id: int
    quantity: int = Field(ge=1)


def _unique_items(items):
    if items is not None and len({i.item_id for i in items}) != len(items):
        raise ValueError("List each item once.")
    return items


class PackItemIn(ItemQty):
    # For big families (PackIn.large_family_from); left out = the same.
    large_quantity: Optional[int] = Field(default=None, ge=1)


class PackIn(BaseModel):
    items: List[PackItemIn] = Field(min_length=1, max_length=50)
    # Families of this many people or more get large_quantity. None: off.
    large_family_from: Optional[int] = Field(default=None, ge=2, le=MAX_MEMBERS)

    @field_validator("items")
    @classmethod
    def _unique(cls, v):
        return _unique_items(v)

    @model_validator(mode="after")
    def _large(self):
        if self.large_family_from is None and any(i.large_quantity for i in self.items):
            raise ValueError("Say from how many people a family gets the bigger pack.")
        return self


class ReleaseIn(VerifyChecksIn):
    """POST /distributions/{id}/releases. items: the family pack when left
    out (the bigger pack for a big family). identity_checked/lives_in_area:
    needed with verify_now. client_ref: the app's id for this release; a
    retry with the same one returns the release already saved."""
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
    client_ref: Optional[str] = Field(default=None, pattern=_CLIENT_REF)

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
        return None if v is None else clean_text(v, "Reason for giving again", 3, 300)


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
    # Which release it is about (RL-2026-000512), when the family picks one.
    release_no: Optional[str] = Field(default=None, max_length=20)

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
