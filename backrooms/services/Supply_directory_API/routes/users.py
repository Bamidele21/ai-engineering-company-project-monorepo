import os
import secrets

from fastapi import APIRouter, Depends, HTTPException, status

from services.Supply_directory_API.auth.dependencies import get_current_user
from services.Supply_directory_API.auth.services import (
	create_user,
	delete_user,
	get_user_by_id,
	update_user,
)
from services.Supply_directory_API.database import get_db, get_users_table
from services.Supply_directory_API.models import (
	AuthenticatedUser,
	MessageResponse,
	UserApprovalAccessRead,
	UserApprovalAccessUpdate,
	UserCreate,
	UserDetail,
	UserListItem,
	UserRegistrationResponse,
	UserUpdate,
)


router = APIRouter(prefix="/users", tags=["users"])

# Kept local so the standalone Supply Directory service does not import the
# repo-root pipeline package (it is deployed independently).
APPROVAL_DEPARTMENT_IDS = ("seleccion", "capacitacion", "soporte")

REGISTRATION_INVITE_CODE_ENV = "REGISTRATION_INVITE_CODE"
REGISTRATION_DISABLED_MESSAGE = (
    "Public registration is disabled. Ask a Nexova administrator for an invite."
)
INVALID_INVITE_MESSAGE = "The registration invite code is not valid."


def _require_registration_invite(payload: UserCreate) -> None:
    """Fail closed: no invite code configured means no public registration.

    Self-service signup used to grant a working account to anyone who could
    reach the API. The invite code is an out-of-band staff secret, compared in
    constant time and never persisted.
    """

    configured = (os.getenv(REGISTRATION_INVITE_CODE_ENV) or "").strip()
    if not configured:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=REGISTRATION_DISABLED_MESSAGE,
        )

    supplied = (payload.invite_code or "").strip()
    if not supplied or not secrets.compare_digest(
        supplied.encode("utf-8"), configured.encode("utf-8")
    ):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=INVALID_INVITE_MESSAGE,
        )


def _user_detail(user_id: int, user) -> UserDetail:
	# ``uuid`` is internal and ``hashed_password`` must never leave the API.
	return UserDetail(
		id=user_id, **user.model_dump(exclude={"hashed_password", "uuid"})
	)


def _require_owner_or_admin(current_user: AuthenticatedUser, user_id: int) -> None:
	if current_user.id != user_id and current_user.role != "admin":
		raise HTTPException(status_code=403, detail="Insufficient permissions")


@router.post("", response_model=UserRegistrationResponse, status_code=201)
def register(payload: UserCreate):
	_require_registration_invite(payload)
	try:
		with get_db() as db:
			user_id = create_user(db, payload)
	except ValueError as exc:
		raise HTTPException(status_code=409, detail=str(exc)) from exc
	# Registration does not echo the email or credentials; the client logs in next.
	return UserRegistrationResponse(id=user_id)


@router.get("", response_model=list[UserListItem])
def list_users(current_user: AuthenticatedUser = Depends(get_current_user)):
	with get_db() as db:
		return [
			UserListItem(
				id=document.doc_id,
				role=document.get("role", "user"),
				is_active=document.get("is_active", True),
			)
			for document in get_users_table(db).all()
		]


@router.get("/approval-access", response_model=list[UserApprovalAccessRead])
def list_approval_access(
	current_user: AuthenticatedUser = Depends(get_current_user),
):
	"""Admin-only list of users with their department/arbiter assignments."""

	_require_admin(current_user)
	with get_db() as db:
		return [
			_approval_access_read(document.doc_id, document)
			for document in get_users_table(db).all()
		]


@router.get("/{user_id}", response_model=UserDetail)
def get_user(user_id: int, current_user: AuthenticatedUser = Depends(get_current_user)):
	_require_owner_or_admin(current_user, user_id)
	user = _get_user_or_404(user_id)
	return _user_detail(user_id, user)


@router.put("/{user_id}", response_model=UserDetail)
def update_user_record(
	user_id: int,
	payload: UserUpdate,
	current_user: AuthenticatedUser = Depends(get_current_user),
):
	_require_owner_or_admin(current_user, user_id)
	if payload.role is not None and current_user.role != "admin":
		raise HTTPException(status_code=403, detail="Only admins can update roles")
	try:
		with get_db() as db:
			user = update_user(db, user_id, payload)
	except ValueError as exc:
		raise HTTPException(status_code=409, detail=str(exc)) from exc
	if user is None:
		raise HTTPException(status_code=404, detail="User not found")
	return _user_detail(user_id, user)


@router.delete("/{user_id}", response_model=MessageResponse)
def remove_user(user_id: int, current_user: AuthenticatedUser = Depends(get_current_user)):
	_require_owner_or_admin(current_user, user_id)
	with get_db() as db:
		if not delete_user(db, user_id):
			raise HTTPException(status_code=404, detail="User not found")
	return MessageResponse(detail="User deleted")


def _require_admin(current_user: AuthenticatedUser) -> None:
	if current_user.role != "admin":
		raise HTTPException(status_code=403, detail="Only admins can manage approval access")


def _approval_access_read(user_id: int, user) -> UserApprovalAccessRead:
	data = dict(user)
	return UserApprovalAccessRead(
		id=user_id,
		email=data.get("email"),
		role=data.get("role", "user"),
		is_active=bool(data.get("is_active", True)),
		department_ids=list(data.get("department_ids") or []),
		is_arbiter=bool(data.get("is_arbiter", False)),
	)


def _normalized_departments(values: list[str]) -> list[str]:
	normalized: list[str] = []
	for value in values:
		department_id = str(value or "").strip().lower()
		if not department_id:
			continue
		if department_id not in APPROVAL_DEPARTMENT_IDS:
			raise HTTPException(
				status_code=400,
				detail=f"Unknown department: {department_id}",
			)
		if department_id not in normalized:
			normalized.append(department_id)
	return normalized


@router.put(
	"/{user_id}/approval-access",
	response_model=UserApprovalAccessRead,
)
def update_approval_access(
	user_id: int,
	payload: UserApprovalAccessUpdate,
	current_user: AuthenticatedUser = Depends(get_current_user),
):
	"""Admin-only assignment of department approvals and the arbiter flag."""

	_require_admin(current_user)
	departments = _normalized_departments(payload.department_ids)
	with get_db() as db:
		table = get_users_table(db)
		document = table.get(doc_id=user_id)
		if document is None:
			raise HTTPException(status_code=404, detail="User not found")
		table.update(
			{
				"department_ids": departments,
				"is_arbiter": bool(payload.is_arbiter),
			},
			doc_ids=[user_id],
		)
		updated = table.get(doc_id=user_id)
	return _approval_access_read(user_id, updated)


def _get_user_or_404(user_id: int):
	with get_db() as db:
		user = get_user_by_id(db, user_id)
	if user is None:
		raise HTTPException(status_code=404, detail="User not found")
	return user
