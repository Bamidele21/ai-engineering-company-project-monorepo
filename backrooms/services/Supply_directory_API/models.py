from datetime import datetime, timezone
from typing import Literal
from uuid import uuid4

from pydantic import BaseModel, EmailStr, Field, model_validator


SupplierCategory = Literal[
	"job_boards",
	"ats_software",
	"assessment_tools",
	"training_platforms",
	"payroll_and_hr_software",
	"video_interview",
	"background_check",
	"office_and_facilities",
	"it_and_software_licenses",
]
SupplierCountry = Literal["Spain", "USA"]
SupplierCurrency = Literal["EUR", "USD"]
SupplierStatus = Literal["active", "suspended"]
UserRole = Literal["admin", "manager", "user"]


class SupplierBase(BaseModel):
	name: str
	country: SupplierCountry
	categories: list[SupplierCategory] = Field(min_length=1)
	monthly_rate: float = Field(gt=0)
	currency: SupplierCurrency
	status: SupplierStatus
	contract_renewal_date: str | None = Field(
		default=None, pattern=r"^\d{4}-\d{2}-\d{2}$"
	)
	contact_email: EmailStr | None = None
	notes: str | None = None

	@model_validator(mode="after")
	def validate_currency_matches_country(self) -> "SupplierBase":
		expected_currency = "EUR" if self.country == "Spain" else "USD"
		if self.currency != expected_currency:
			raise ValueError(
				f"Suppliers in {self.country} must use {expected_currency}"
			)
		return self


class SupplierCreate(SupplierBase):
	"""Write schema for ``POST /suppliers``.

	``updated_at`` is system-generated and therefore not accepted from clients.
	"""


class Supplier(SupplierBase):
	updated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class SupplierRecord(Supplier):
	"""Full supplier projection for detail and write responses."""

	id: int


class SupplierListItem(BaseModel):
	"""Slim supplier projection for ``GET /suppliers``.

	Omits ``notes`` and ``updated_at`` because the directory table never renders
	them.
	"""

	id: int
	name: str
	country: SupplierCountry
	categories: list[SupplierCategory]
	monthly_rate: float
	currency: SupplierCurrency
	status: SupplierStatus
	contract_renewal_date: str | None = None
	contact_email: EmailStr | None = None


class User(BaseModel):
	email: EmailStr
	hashed_password: str
	is_active: bool = True
	role: UserRole = "user"
	# Part 3 approval access. A user may be assigned to one or more departments;
	# Marcos Ibáñez additionally carries the arbiter flag.
	department_ids: list[str] = Field(default_factory=list)
	is_arbiter: bool = False
	uuid: str = Field(default_factory=lambda: str(uuid4()))
	created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class UserCreate(BaseModel):
	email: EmailStr
	password: str = Field(min_length=8)
	name: str = ""
	phone: str | None = None
	address: str | None = None
	# Staff registration is invite-only. The value is checked against
	# REGISTRATION_INVITE_CODE and is never stored or echoed.
	invite_code: str | None = Field(default=None, max_length=128)


class UserUpdate(BaseModel):
	email: EmailStr | None = None
	password: str | None = Field(default=None, min_length=8)
	role: UserRole | None = None
	is_active: bool | None = None


class UserRegistrationResponse(BaseModel):
	"""Response for ``POST /users``.

	Returns only the new identifier: register must not echo the email, and the
	client immediately calls ``POST /auth/login`` to obtain a token.
	"""

	id: int


class UserListItem(BaseModel):
	"""Slim user projection for ``GET /users`` (no email or internal UUID)."""

	id: int
	role: UserRole
	is_active: bool


class UserDetail(BaseModel):
	"""Admin/owner user projection for ``GET``/``PUT /users/{id}``."""

	id: int
	email: EmailStr
	role: UserRole
	is_active: bool
	department_ids: list[str] = Field(default_factory=list)
	is_arbiter: bool = False
	created_at: datetime


class UserApprovalAccessRead(BaseModel):
	"""Admin projection for the Part 3 approver assignment screen."""

	id: int
	email: EmailStr
	role: UserRole
	is_active: bool
	department_ids: list[str] = Field(default_factory=list)
	is_arbiter: bool = False


class UserApprovalAccessUpdate(BaseModel):
	department_ids: list[str] = Field(default_factory=list)
	is_arbiter: bool = False


class AuthenticatedUser(User):
	id: int


class Profile(BaseModel):
	user_id: int
	name: str = ""
	phone: str | None = None
	address: str | None = None


class ProfileUpdate(BaseModel):
	name: str = ""
	phone: str | None = None
	address: str | None = None


class ProfileResponse(BaseModel):
	"""Profile projection. The owning ``user_id`` FK stays internal."""

	id: int
	name: str = ""
	phone: str | None = None
	address: str | None = None


class CurrentUserWithProfile(BaseModel):
	"""``GET /auth/me`` projection. Returns the caller's own email only."""

	id: int
	email: EmailStr
	role: UserRole
	department_ids: list[str] = Field(default_factory=list)
	is_arbiter: bool = False
	profile: ProfileResponse


class LoginRequest(BaseModel):
	email: EmailStr
	password: str


class TokenResponse(BaseModel):
	access_token: str
	token_type: str = "bearer"
	expires_in: int


class ForgotPasswordRequest(BaseModel):
	email: EmailStr


class ResetPasswordRequest(BaseModel):
	token: str
	new_password: str = Field(min_length=8)


class ChangePasswordRequest(BaseModel):
	current_password: str
	new_password: str = Field(min_length=8)


class MessageResponse(BaseModel):
	detail: str


class HealthResponse(BaseModel):
	status: str
	service: str


class PasswordResetToken(BaseModel):
	jti: str
	user_id: int
	issued_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
	expires_at: datetime
	used: bool = False
